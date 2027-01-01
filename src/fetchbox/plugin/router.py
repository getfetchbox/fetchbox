"""/plugins: the installed plugins, turning them on and off, their settings, actions,
installing and removing."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from pydantic import BaseModel, Field

from fetchbox.core import kinds
from fetchbox.core.errors import FieldError, NotFoundError, ProblemError
from fetchbox.core.errors import problem_responses as pr
from fetchbox.modules.auth.deps import CurrentPrincipal, require
from fetchbox.modules.library.router import RenameFailureOut, RenameIn, RenameOut, RenameStepOut
from fetchbox.modules.media.adding import BACKGROUND, NAME, QUEUED_RESPONSE, queued
from fetchbox.modules.media.keeping import TitleKeepIn
from fetchbox.modules.releases.router import InteractiveOut
from fetchbox.plugin.manager import PluginError, PluginManager
from fetchbox.plugin.titles import PluginTitles

router = APIRouter(prefix="/plugins", tags=["plugins"])
_read = [Depends(require("plugins:read"))]
_write = [Depends(require("plugins:write"))]
MAX_WHEEL = 50 * 1024 * 1024


class PermissionOut(BaseModel):
    id: str
    words: str


class ContributionOut(BaseModel):
    id: str
    name: str
    kind: str = Field(description="media_kind, addon or provider")


class SettingsOut(BaseModel):
    id: str = Field(description="The contribution the settings are for")
    name: str
    kind: str
    json_schema: dict[str, Any] | None = Field(
        alias="schema", description="The settings form, as JSON Schema"
    )
    values: dict[str, Any] = Field(description="Stored values; Secrets as •••••••• when set")
    missing: list[str] = Field(description="Settings still needed before it can run")
    has_test: bool

    model_config = {"populate_by_name": True}


class ActionOut(BaseModel):
    addon: str
    method: str
    label: str
    on: str = Field(description="title, group, item, or library (the plugin's card)")
    kinds: list[str] | None = Field(
        None, description="The media kinds its titles must be (the add-on's applies_to); null: any"
    )
    needs_file: bool = Field(
        False, description="Only where there's a downloaded file (disabled elsewhere)"
    )


class ChoiceOut(BaseModel):
    id: str
    cells: dict[str, Any]
    tags: list[str] = []
    group: str = ""
    mark: str = Field("", description="Shown beside it (Downloaded)")


class ChoicesOut(BaseModel):
    columns: list[str]
    items: list[ChoiceOut]
    filters: list[str] = Field([], description="Tags offered as filters")
    groups: list[str] = Field([], description="The rows' groups, a filter of their own")
    intro: str = ""
    note: str = Field("", description="A count or summary (2 downloaded)")
    confirm: str = "Download"
    empty: str = "Nothing found"


class ChooseIn(BaseModel):
    item: str = Field(description="The title, group or item it's for")
    ids: list[str] = Field(default=[], max_length=200, description="The rows ticked")


class PluginUpdateOut(BaseModel):
    version: str
    url: str = Field(description="Its wheel, in the latest release")


class RefusalOut(BaseModel):
    at: datetime
    what: str = Field(description="What the plugin tried that its permissions don't allow")


class IsolationOut(BaseModel):
    confined: bool = Field(description="Its process is shut in by the system (Linux, Docker)")
    how: str = Field(description="How: 'Landlock ABI 6 (with network), seccomp'")
    why_not: str = Field(description="Why it isn't (another system, an old kernel)")
    restarts: int = Field(description="Times its process was started again")
    last_end: str | None = Field(description="Why its process last stopped by itself")
    refused: int = Field(description="Calls refused since it started")
    refusals: list[RefusalOut] = Field(description="The latest refused calls")


class PluginOut(BaseModel):
    id: str
    name: str
    description: str
    version: str | None
    homepage: str | None
    api: int | None
    api_supported: bool
    permissions: list[PermissionOut]
    contributes: list[ContributionOut]
    source: str
    approved: bool
    enabled: bool
    running: bool
    paused_until: datetime | None = Field(
        None, description="Failing repeatedly: its jobs wait until then"
    )
    last_error: str | None = Field(None, description="Its last failed job's error")
    error: str | None
    settings: list[SettingsOut]
    actions: list[ActionOut]
    choosers: list[ActionOut] = Field(
        [], description="Buttons that open a list to choose from (its dialog)"
    )
    update: PluginUpdateOut | None = Field(
        None,
        description="A newer version in Fetchbox's latest release (the plugins Fetchbox "
        "releases carry: Subtitles, Comics); null: up to date, or not one of those",
    )
    hosts: list[str] = Field([], description="The only hosts it may reach (Uses the network)")
    isolation: IsolationOut | None = Field(
        None, description="Running: its own process, how it's kept apart, what it was refused"
    )


class AssistantToolOut(BaseModel):
    plugin: str
    plugin_name: str
    addon: str
    name: str
    tool: str = Field(description="The name an assistant knows it by: <plugin>_<name>")
    description: str
    harmless: bool = Field(description="It only looks or adds: no need to ask first")
    input_schema: dict[str, Any]


class ToolIn(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)


class ToolOut(BaseModel):
    result: Any


class PluginLogOut(BaseModel):
    lines: list[str] = Field(description="The last lines its process wrote, oldest first")


class PluginPatch(BaseModel):
    enabled: bool = Field(description="On (approves it) or off")


class SettingsIn(BaseModel):
    values: dict[str, Any]


class TestOut(BaseModel):
    ok: bool
    message: str


class ActionIn(BaseModel):
    item: str | None = Field(None, description="The title, group or item it's run for")


class PluginJobOut(BaseModel):
    job_id: str | None


def _mgr(request: Request) -> PluginManager:
    m: PluginManager = request.app.state.plugins
    return m


def _out(m: PluginManager, pid: str, files: list[dict[str, Any]] | None = None) -> PluginOut:
    if pid not in m.records and pid not in m.found:
        raise NotFoundError("plugin", pid)
    return PluginOut.model_validate({**m.describe(pid), "update": _update(m, pid, files or [])})


def _update(m: PluginManager, pid: str, files: list[dict[str, Any]]) -> dict[str, str] | None:
    """A newer wheel of this plugin among the latest release's files, if there is one."""
    from fetchbox.modules.system.updates import newer

    found = m.found.get(pid)
    if found is None or not found.dist or not found.version:
        return None
    prefix = found.dist.replace("-", "_").lower() + "-"
    best: dict[str, str] | None = None
    for f in files:
        name = str(f.get("name") or "")
        if not (name.lower().startswith(prefix) and name.endswith(".whl")):
            continue
        version = name[len(prefix) :].split("-", 1)[0]
        if newer(version, found.version) and (best is None or newer(version, best["version"])):
            best = {"version": version, "url": str(f["url"])}
    return best


async def _release_files(request: Request) -> list[dict[str, Any]]:
    """The latest Fetchbox release's files (the update check's, cached; none when it's off
    or can't be reached)."""
    try:
        cfg = request.app.state.config.current
        info = await request.app.state.updates.check(enabled=cfg.updates.check)
        return list(info.downloads or [])
    except Exception:
        return []


def _problem(exc: PluginError) -> ProblemError:
    return ProblemError(409, "Conflict", str(exc), slug="conflict")


class PanelOut(BaseModel):
    plugin: str
    addon: str
    method: str
    title: str
    status: str
    table: list[dict[str, Any]]
    actions: list[str] = Field(description="Labels of the add-on's actions to offer")
    error: str | None = Field(description="Why the panel couldn't be drawn")
    done: bool = Field(
        default=False,
        description="Nothing left to do for this title: the add-on's buttons aren't offered",
    )


class MediaKindOut(BaseModel):
    id: str
    name: str
    plural: str
    levels: list[str]
    plugin: str
    qualities: list[str] = Field(default=[], description="Its formats, best first")
    sized: bool = Field(
        default=False, description="The plugin declares file sizes for some of its formats"
    )
    sizes: dict[str, list[float | None]] = Field(
        default={},
        description="What the plugin declares: a format's [smallest, largest] size of one "
        "item, MB (largest null: no limit); Download rules may set the type's own",
    )


class HitOut(BaseModel):
    ref: str
    name: str
    year: int | None
    overview: str
    poster_url: str | None
    title_id: str | None = Field(None, description="Already in the library: its title")
    byline: str = Field("", description="Who made it (API 1.5): an author, a series' creators")
    facts: list[str] = Field([], description='Short facts about it (API 1.5): "Image", "72 issues"')
    rating: float | None = Field(None, description="Out of 10 (API 1.11)")


class PluginTitleIn(BaseModel):
    ref: str = Field(description="The kind's id for it, from search")
    monitor: Literal["all", "future", "none"] = "all"
    keep: TitleKeepIn | None = Field(
        default=None, description="How long it's kept: for good (empty), or for some days"
    )
    folder: str | None = Field(
        default=None, max_length=4000,
        description="Its own library folder. Empty, or the kind's: the one set in Settings "
        "(and it follows that). Another path becomes a new library folder for the kind",
    )  # fmt: skip
    title_folder: str | None = Field(
        default=None, max_length=500,
        description="Its own folder already in the library folder (the Library's Not in "
        "Fetchbox): used, and the files there that its plugin reads as its items count as in "
        "the library",
    )  # fmt: skip


class PluginTitleOut(BaseModel):
    id: str


class PluginItemOut(BaseModel):
    id: str = Field(description="The wanted item")
    ref: str
    number: float | None
    name: str | None
    released: date | None
    state: str
    monitored: bool
    quality: str | None = Field(None, description="Its file's quality, when it has one")
    overview: str | None = Field(None, description="What it's about, from its kind (API 1.5)")
    poster_url: str | None = Field(None, description="Its cover, from its kind (API 1.5)")


class TitleQualities(BaseModel):
    available: list[str] = Field(description="The kind's qualities, best first")
    qualities: list[str] = Field(description="The ones this title accepts, best first")
    cutoff: str = Field(description="Good enough: no upgrade is looked for past it")


class TitleQualitiesIn(BaseModel):
    qualities: list[str] = Field(min_length=1)
    cutoff: str


def _titles(request: Request) -> PluginTitles:
    t: PluginTitles = request.app.state.plugin_titles
    return t


class TranslationsOut(BaseModel):
    language: str
    rules: list[tuple[str, str]] = Field(
        description="[English, translated] pairs from running plugins; {name} is a value"
    )


@router.get("/translations", response_model=TranslationsOut, dependencies=_read)
async def plugin_translations(
    request: Request, language: str = Query("en", max_length=16)
) -> TranslationsOut:
    """Running plugins' words in ``language`` (their ``translations``), for the web page
    to show their settings, buttons and messages in it."""
    rules: list[tuple[str, str]] = []
    host = getattr(request.app.state, "plugin_host", None) or _mgr(request).host
    for got in host.loaded.values():
        words = (getattr(got.plugin, "translations", None) or {}).get(language) or {}
        rules += [(str(en), str(tr)) for en, tr in words.items() if en and tr]
    return TranslationsOut(language=language, rules=rules)


@router.get("/kinds", response_model=list[MediaKindOut], dependencies=_read)
async def media_kinds(request: Request) -> list[MediaKindOut]:
    """The media kinds running plugins add (none without one): Add page buttons, Library tabs."""
    out = []
    for kid, mk, got in _titles(request).running():
        d = kinds.get(kid)
        out.append(MediaKindOut(id=kid, name=d.label, plural=d.plural, levels=list(d.levels),
                           plugin=got.ctx.plugin_id,
                           qualities=list(mk.qualities.names),
                           sized=bool(declared := getattr(mk.qualities, "sizes", {})),
                           sizes={q: list(v) for q, v in declared.items()}))  # fmt: skip
    return out


@router.get(
    "/kinds/{kind}/search",
    response_model=list[HitOut],
    dependencies=_read,
    responses=pr(404, 502, 504),
)
async def search_kind(
    kind: str, request: Request, q: str = Query(..., min_length=1)
) -> list[HitOut]:
    t = _titles(request)
    hits = await t.search(kind, q)
    out = []
    for h in hits:
        mine = await t._existing(kind, h.ref)
        out.append(HitOut(ref=h.ref, name=h.name, year=h.year, overview=h.overview,
                          poster_url=h.poster_url, title_id=mine.id if mine else None,
                          byline=getattr(h, "byline", "") or "",
                          facts=list(getattr(h, "facts", None) or []),
                          rating=getattr(h, "rating", None)))  # fmt: skip
    return out


class RelatedHitOut(HitOut):
    this: bool = Field(False, description="The title asked about (its place in the series)")


@router.get(
    "/kinds/{kind}/related", response_model=list[RelatedHitOut], dependencies=_read,
    responses=pr(404),
)  # fmt: skip
async def kind_related(
    kind: str, request: Request, ref: str = Query(..., min_length=1)
) -> list[RelatedHitOut]:
    """A title's series (its sequels and prequels in order, and spin-offs; the kind's
    related(), plugin API 1.10), the title among them; what's in the library marked."""
    t = _titles(request)
    out = []
    for h in await t.related(kind, ref):
        mine = await t._existing(kind, h.ref)
        out.append(RelatedHitOut(ref=h.ref, name=h.name, year=h.year, overview=h.overview,
                                 poster_url=h.poster_url, title_id=mine.id if mine else None,
                                 byline=getattr(h, "byline", "") or "",
                                 facts=list(getattr(h, "facts", None) or []),
                                 rating=getattr(h, "rating", None), this=h.ref == ref))  # fmt: skip
    return out


@router.get(
    "/titles/{title_id}/related", response_model=list[RelatedHitOut], dependencies=_read,
    responses=pr(404),
)  # fmt: skip
async def title_related(title_id: str, request: Request) -> list[RelatedHitOut]:
    """A library title's series (as /kinds/{kind}/related, for the title's own ref)."""
    got = await _titles(request).ref_of(title_id)
    if got is None:
        raise ProblemError(404, "Not Found", "No such plugin title")
    return await kind_related(got[0], request, ref=got[1])


class SlideOut(BaseModel):
    url: str
    label: str = Field("", description='Which it is ("#61", "2004 edition")')


@router.get(
    "/kinds/{kind}/pictures", response_model=list[SlideOut], dependencies=_read,
    responses=pr(404),
)  # fmt: skip
async def kind_pictures(kind: str, request: Request, ref: str = Query(..., min_length=1)) -> Any:
    """A search result's pictures beyond its poster (other covers, its items' covers), for
    the Add dialog's slides; none when its plugin can't say (the poster alone)."""
    return await _titles(request).pictures(kind, ref)


@router.post(
    "/kinds/{kind}/titles", response_model=PluginTitleOut, status_code=201,
    dependencies=[Depends(require("media:write"))],
    responses={**pr(404, 409, 502, 504), **QUEUED_RESPONSE},
)  # fmt: skip
async def add_title(
    kind: str, body: PluginTitleIn, request: Request, who: CurrentPrincipal,
    background: bool = BACKGROUND, name: str | None = NAME,
) -> Any:  # fmt: skip
    if background:  # checked now, its source asked in the background (as every kind's)
        args: dict[str, Any] = {"kind_id": kind, "ref": body.ref, "monitor": body.monitor}
        if body.keep is not None:
            args["keep"] = body.keep.model_dump()
        if body.folder and body.folder.strip():
            args["destination_id"] = await _own_folder(request, kind, body.folder, who)
        if body.title_folder and body.title_folder.strip():
            args["title_folder"] = body.title_folder.strip()
        if body.monitor not in ("all", "future", "none"):
            raise ProblemError(422, "Validation Failed", "monitor is one of all, future, none")
        return queued(await request.app.state.adds.queue(
            "plugin", args, name=name or body.ref, actor=who.actor(),
            user=str(who.id) if who.type == "user" else None))  # fmt: skip
    dest = await _own_folder(request, kind, body.folder, who) if body.folder else None
    own = (body.title_folder or "").strip() or None
    title = await _titles(request).add(kind, body.ref, monitor=body.monitor, actor=who.actor(),
                                       destination_id=dest, title_folder=own)  # fmt: skip
    if title.folder:  # (its folder already there: what's in it, counted)
        await request.app.state.existing.rescan(title.id, actor=who.actor())
    return PluginTitleOut(id=title.id)


@router.post(
    "/titles/{title_id}/refresh", response_model=PluginTitleOut,
    dependencies=[Depends(require("media:write"))],
    responses={**pr(404, 409, 502, 504), **QUEUED_RESPONSE},
)  # fmt: skip
async def refresh_title(
    title_id: str, request: Request, who: CurrentPrincipal, background: bool = BACKGROUND
) -> Any:
    if background:  # read again as a job (202), as every kind's refresh can be
        t = await request.app.state.media.get_title(title_id)
        return queued(await request.app.state.adds.queue(
            "plugin_refresh", {"title_id": title_id}, name=t.name, actor=who.actor(),
            user=str(who.id) if who.type == "user" else None))  # fmt: skip
    title = await _titles(request).refresh(title_id, actor=who.actor())
    return PluginTitleOut(id=title.id)


async def _own_folder(request: Request, kind: str, path: str | None, who: Any) -> str | None:
    """A title's own library folder, asked for when adding it (None: the kind's)."""
    _titles(request).kind(kind)
    if not path or not path.strip():
        return None
    default = await _titles(request).folder(kind)
    from fetchbox.modules.storage.service import _same_folder

    if await asyncio.to_thread(_same_folder, default.path, path.strip()):
        return None  # (the kind's own: it follows Settings)
    got: str | None = await request.app.state.storage.folder_for(
        kind, path, field="body.folder", actor=who.actor()
    )
    return got


class KindFolderOut(BaseModel):
    destination_id: str
    path: str
    status: str
    status_message: str | None = None


class KindNamingOut(BaseModel):
    kind: str
    folder: KindFolderOut = Field(description="The kind's library folder (its default)")
    pattern: str = Field(description="How its files are named: chosen, else its plugin's")
    default: str = Field(description="Its plugin's own naming")
    chosen: bool = Field(description="A naming was chosen (Settings > Library)")
    tokens: list[str] = Field(description="What a naming can use: {series}, {issue:03}…")
    samples: list[str] = Field(description="What it gives: some of its titles' files")


class KindNamingIn(BaseModel):
    pattern: str | None = Field(None, max_length=500, description="Null or empty: its plugin's")


async def _kind_naming(request: Request, kind: str, pattern: str | None) -> KindNamingOut:
    pipe = request.app.state.plugin_pipeline
    k, _got = _titles(request).kind(kind)
    dest = await _titles(request).folder(kind)
    chosen = await request.app.state.library.plugin_pattern(dest)
    shown = pattern if pattern is not None else (chosen or str(k.naming.pattern))
    return KindNamingOut(
        kind=kind, pattern=shown, default=str(k.naming.pattern), chosen=bool(chosen),
        tokens=sorted(k.naming.tokens), samples=await pipe.samples(kind, shown),
        folder=KindFolderOut(destination_id=dest.id, path=dest.path, status=dest.status,
                             status_message=dest.status_message),
    )  # fmt: skip


async def _checked(request: Request, kind: str, pattern: str) -> str:
    k, _got = _titles(request).kind(kind)
    try:
        got: str = await request.app.state.plugin_pipeline.check_pattern(k, pattern)
    except ValueError as exc:
        bad = [FieldError(field="body.pattern", message=str(exc))]
        raise ProblemError(422, "Validation Failed", str(exc), slug="validation",
                           errors=bad) from None  # fmt: skip
    return got


@router.get("/kinds/{kind}/naming", response_model=KindNamingOut, dependencies=_read,
            responses=pr(404))  # fmt: skip
async def get_kind_naming(kind: str, request: Request) -> KindNamingOut:
    """A plugin kind's library folder and how its files are named (its plugin's naming,
    unless another was chosen), with examples."""
    return await _kind_naming(request, kind, None)


@router.post("/kinds/{kind}/naming/preview", response_model=KindNamingOut, dependencies=_read,
             responses=pr(404, 422))  # fmt: skip
async def preview_kind_naming(kind: str, body: KindNamingIn, request: Request) -> KindNamingOut:
    """Examples for a naming, before saving it."""
    k, _got = _titles(request).kind(kind)
    pattern = await _checked(request, kind, body.pattern) if body.pattern else str(k.naming.pattern)
    return await _kind_naming(request, kind, pattern)


@router.put("/kinds/{kind}/naming", response_model=KindNamingOut,
            dependencies=[Depends(require("media:write"))], responses=pr(404, 422))  # fmt: skip
async def set_kind_naming(
    kind: str, body: KindNamingIn, request: Request, who: CurrentPrincipal
) -> KindNamingOut:
    """Name the kind's new files this way (empty: its plugin's own). Files already in the
    library keep their names until renamed."""
    k, _got = _titles(request).kind(kind)
    pattern = await _checked(request, kind, body.pattern) if body.pattern else None
    if pattern == str(k.naming.pattern):
        pattern = None  # (its plugin's own: follows the plugin's, as it changes)
    dest = await _titles(request).folder(kind)
    await request.app.state.library.set_plugin_pattern(dest, pattern, kind=kind, actor=who.actor())
    return await _kind_naming(request, kind, None)


@router.get("/kinds/{kind}/rename", response_model=list[RenameStepOut], dependencies=_read,
            responses=pr(404))  # fmt: skip
async def kind_rename_plan(kind: str, request: Request) -> list[RenameStepOut]:
    """The kind's files whose name differs from what its naming gives now: old and new."""
    _titles(request).kind(kind)
    return [RenameStepOut(**x) for x in await request.app.state.library.rename_plan(kind)]


@router.post("/kinds/{kind}/rename", response_model=RenameOut,
             dependencies=[Depends(require("library:write"))], responses=pr(404, 409))  # fmt: skip
async def kind_rename(
    kind: str, body: RenameIn, request: Request, who: CurrentPrincipal
) -> RenameOut:
    """Rename the kind's files to its naming now (on the same disk: nothing is copied). Only
    while Settings > Library allows renaming files already in the library."""
    _titles(request).kind(kind)
    if not request.app.state.config.current.storage.rename_existing:
        raise ProblemError(409, "Conflict", "renaming files already in the library is turned "
                           "off (Settings > Library: Rename files already in the library)",
                           slug="conflict")  # fmt: skip
    out = await request.app.state.library.rename(kind, body.file_ids, actor=who.actor())
    return RenameOut(renamed=[RenameStepOut(**x) for x in out["renamed"]],
                     failed=[RenameFailureOut(**x) for x in out["failed"]])  # fmt: skip


@router.get(
    "/titles/{title_id}/releases", response_model=InteractiveOut, dependencies=_read,
    responses=pr(404),
)  # fmt: skip
async def choose_release(
    title_id: str, request: Request, wanted_item_id: str = Query(..., min_length=1)
) -> InteractiveOut:
    """Choose a release, for one of a plugin kind's items (an issue, a book): every release
    the indexers have for it, judged as a search would: best first, those it wouldn't take
    last, with why. Grab one with POST /grabs (its release_id), as for a movie."""
    from fetchbox.modules.releases.router import IndexerFailureOut, ReleaseOut

    got, n, failures = await request.app.state.plugin_pipeline.choose(title_id, wanted_item_id)
    cache = request.app.state.releases.cache
    releases = [ReleaseOut(**d.model_dump(), release_id=cache.put(items, d)) for d, items in got]
    return InteractiveOut(
        wanted_item_id=wanted_item_id, title_id=title_id, indexers_searched=n,
        releases=releases, picks=[r.release_id for r in releases if r.accepted][:1],
        failures=[IndexerFailureOut(indexer_id="", indexer_name=name, error=err)
                  for name, err in failures],
    )  # fmt: skip


@router.get(
    "/titles/{title_id}/items",
    response_model=list[PluginItemOut],
    dependencies=[Depends(require("media:read"))],
)
async def title_items(title_id: str, request: Request) -> list[PluginItemOut]:
    return [PluginItemOut.model_validate(i) for i in await _titles(request).items(title_id)]


class MonitoredIn(BaseModel):
    monitored: bool = Field(description="Every item of the title wanted, or none")


class MonitoredOut(BaseModel):
    changed: int = Field(description="Items whose wanted flag changed")


@router.put(
    "/titles/{title_id}/monitored", response_model=MonitoredOut,
    dependencies=[Depends(require("media:write"))], responses=pr(404),
)  # fmt: skip
async def set_title_monitored(
    title_id: str, body: MonitoredIn, request: Request, who: CurrentPrincipal
) -> MonitoredOut:
    """All of a plugin kind's title's items wanted, or none (its issues' checkboxes at once),
    by the same rules as one item's."""
    from sqlalchemy import select

    from fetchbox.modules.media.models import WantedItem

    titles = request.app.state.plugin_titles
    await titles.media.get_title(title_id)  # 404 when there's no such title
    async with titles.db.sessionmaker() as s:
        rows = (
            await s.execute(
                select(WantedItem.id).where(
                    WantedItem.title_id == title_id, WantedItem.monitored.is_not(body.monitored)
                )
            )
        ).scalars()
        ids = list(rows)
    for wid in ids:
        await titles.media.update_wanted(
            wid, monitored=body.monitored, if_match=None, actor=who.actor()
        )
    return MonitoredOut(changed=len(ids))


class PluginSearchIn(BaseModel):
    item_ids: list[str] | None = Field(
        None, description="Wanted items to search for (missing or not); none: every missing one"
    )


class PluginSearchOut(BaseModel):
    searched: int = Field(description="Queries asked")
    results: int = Field(description="Releases the indexers gave")
    grabbed: int


@router.post(
    "/titles/{title_id}/search", response_model=PluginSearchOut,
    dependencies=[Depends(require("releases:write"))], responses=pr(404),
)  # fmt: skip
async def search_title(
    title_id: str, request: Request, who: CurrentPrincipal, body: PluginSearchIn | None = None
) -> PluginSearchOut:
    """Search now for a plugin kind's title's missing items (or the ones given), and grab
    the best releases."""
    pipeline = request.app.state.plugin_pipeline
    ids = body.item_ids if body else None
    return PluginSearchOut.model_validate(
        await pipeline.search(title_id, ids or None, actor=who.actor())
    )


async def _title_kind(request: Request, title_id: str) -> tuple[Any, Any]:
    title = await request.app.state.plugin_titles.media.get_title(title_id)
    kind, _got = _titles(request).kind(title.kind)
    return title, kind


@router.get(
    "/titles/{title_id}/qualities",
    response_model=TitleQualities,
    dependencies=[Depends(require("media:read"))],
    responses=pr(404),
)
async def title_qualities(title_id: str, request: Request) -> TitleQualities:
    title, kind = await _title_kind(request, title_id)
    chosen, cutoff = request.app.state.plugin_pipeline.qualities(title, kind)
    return TitleQualities(available=list(kind.qualities.names), qualities=chosen, cutoff=cutoff)


@router.put(
    "/titles/{title_id}/qualities",
    response_model=TitleQualities,
    dependencies=[Depends(require("media:write"))],
    responses=pr(404, 422),
)
async def set_title_qualities(
    title_id: str, body: TitleQualitiesIn, request: Request
) -> TitleQualities:
    """Which of the kind's qualities this title accepts (best first) and when it's good
    enough. A file below the cutoff is upgraded when a better release turns up."""
    title, kind = await _title_kind(request, title_id)
    names = list(kind.qualities.names)
    bad = [q for q in body.qualities if q not in names]
    if bad or body.cutoff not in body.qualities:
        raise ProblemError(
            422,
            "Validation Failed",
            slug="validation",
            errors=[
                FieldError(
                    field="body",
                    message=f"qualities are among {', '.join(names)}; the cutoff is one of them",
                )
            ],
        )
    ordered = [q for q in names if q in body.qualities]  # the kind's order: best first
    from fetchbox.modules.media.models import Title

    async with request.app.state.plugin_titles.db.sessionmaker() as s:
        row = await s.get(Title, title.id)
        row.meta = {**(row.meta or {}), "qualities": ordered, "cutoff": body.cutoff}
        await s.commit()
    return TitleQualities(available=names, qualities=ordered, cutoff=body.cutoff)


@router.get("/panels", response_model=list[PanelOut], dependencies=_read)
async def panels(
    request: Request,
    on: Literal["title", "group", "item"] = Query("title"),
    id: str = Query(..., description="The title's, group's or item's id"),
) -> list[PanelOut]:
    """The running add-ons' panels for a title page (none when no plugin has one)."""
    return [PanelOut.model_validate(p) for p in await _mgr(request).panels(on, id)]


class DirectoryPluginOut(BaseModel):
    id: str
    name: str
    description: str
    version: str = Field(description="The version this Fetchbox lists")
    homepage: str | None
    permissions: list[PermissionOut]
    hosts: list[str] = Field(description="The sites it reaches")
    kinds: list[str] = Field(description="What it adds to collect (Comics, Books)")
    applies_to: list[str] = Field(description="What it works on (movie, series), if it says")
    needs: list[str] = Field(description="What its settings ask for (an API key)")
    url: str = Field(description="Its wheel: POST /plugins/install-url with it installs it")
    installed: str | None = Field(description="The version installed here, if it is")


RELEASES = "https://github.com/getfetchbox/fetchbox/releases/latest/download/"


@router.get("/directory", response_model=list[DirectoryPluginOut], dependencies=_read)
async def plugin_directory(request: Request) -> list[DirectoryPluginOut]:
    """The plugins Fetchbox's releases carry, to install from Settings > Plugins: what each
    adds, its permissions and the sites it reaches, what it needs, and whether it's here
    (its version) already."""
    import json
    from importlib import resources

    from fetchbox.modules.system.updates import newer
    from fetchbox_plugin.manifest import PERMISSION_WORDS, Permission

    m = _mgr(request)
    rows = json.loads(
        resources.files("fetchbox.plugin").joinpath("directory.json").read_text("utf-8")
    )
    files = await _release_files(request)
    out = []
    for d in rows:
        prefix = d["wheel"].split("-")[0].lower() + "-"
        url, version = RELEASES + d["wheel"], d["version"]
        for f in files:  # (the latest release's own file, when it's newer than listed here)
            name = str(f.get("name") or "")
            if name.lower().startswith(prefix) and name.endswith(".whl") and f.get("url"):
                theirs = name.split("-")[1]
                if newer(theirs, version):
                    url, version = str(f["url"]), theirs
        found = m.found.get(d["id"])
        perms = [{"id": p, "words": PERMISSION_WORDS.get(Permission(p), p)}
                 for p in d["permissions"] if p in Permission.__members__.values()]  # fmt: skip
        rest = {k: v for k, v in d.items() if k not in ("wheel", "permissions", "version")}
        out.append(DirectoryPluginOut(**rest, version=version, permissions=perms, url=url,
                                      installed=found.version if found else None))  # fmt: skip
    return out


@router.get("/assistant-tools", response_model=list[AssistantToolOut], dependencies=_read)
async def assistant_tools(request: Request) -> list[AssistantToolOut]:
    """The tools running plugins offer AI assistants (Fetchbox's MCP server offers them)."""
    return [AssistantToolOut.model_validate(t) for t in _mgr(request).assistant_tools()]


@router.post(
    "/{plugin_id}/assistant-tools/{name}",
    response_model=ToolOut,
    dependencies=_write,
    responses=pr(404, 422, 502),
)
async def call_assistant_tool(plugin_id: str, name: str, body: ToolIn, request: Request) -> ToolOut:
    """Run a plugin's assistant tool with these inputs; what it answers."""
    m = _mgr(request)
    if not any(t["plugin"] == plugin_id and t["name"] == name for t in m.assistant_tools()):
        raise NotFoundError("assistant tool", f"{plugin_id}/{name}")
    try:
        result = await m.call_tool(plugin_id, name, body.inputs)
    except (TypeError, ValueError) as exc:
        raise ProblemError(422, "Validation Failed", str(exc), slug="validation") from None
    except LookupError as exc:
        raise NotFoundError("assistant tool", f"{plugin_id}/{name}") from exc
    except Exception as exc:  # the plugin's own failure
        raise ProblemError(502, "Bad Gateway", f"{type(exc).__name__}: {exc}",
                           slug="plugin") from None  # fmt: skip
    from fetchbox_plugin.wire import encode

    try:
        encode(result)
    except Exception:
        result = str(result)
    return ToolOut(result=_plain(result))


def _plain(v: Any) -> Any:
    """A tool's answer as JSON (dataclasses and models as their fields)."""
    import dataclasses

    if isinstance(v, BaseModel):
        return v.model_dump(mode="json")
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return {f.name: _plain(getattr(v, f.name)) for f in dataclasses.fields(v)}
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset)):
        return [_plain(x) for x in v]
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v if isinstance(v, (str, int, float, bool, type(None))) else str(v)


@router.get("/{plugin_id}/log", response_model=PluginLogOut, dependencies=_write,
            responses=pr(404))  # fmt: skip
async def plugin_log(plugin_id: str, request: Request) -> PluginLogOut:
    """The last lines its process wrote: its log, and anything it printed."""
    m = _mgr(request)
    _out(m, plugin_id)
    return PluginLogOut(lines=m.log_lines(plugin_id))


@router.get("", response_model=list[PluginOut], dependencies=_read)
async def list_plugins(request: Request) -> list[PluginOut]:
    m, files = _mgr(request), await _release_files(request)
    return [PluginOut.model_validate({**p, "update": _update(m, p["id"], files)}) for p in m.all()]


@router.get("/{plugin_id}", response_model=PluginOut, dependencies=_read, responses=pr(404))
async def get_plugin(plugin_id: str, request: Request) -> PluginOut:
    return _out(_mgr(request), plugin_id, await _release_files(request))


@router.patch("/{plugin_id}", response_model=PluginOut, dependencies=_write, responses=pr(404, 409))
async def set_plugin(plugin_id: str, body: PluginPatch, request: Request) -> PluginOut:
    m = _mgr(request)
    _out(m, plugin_id)
    try:
        await m.set_enabled(plugin_id, body.enabled)
    except PluginError as exc:
        raise _problem(exc) from None
    return _out(m, plugin_id)


@router.put(
    "/{plugin_id}/settings/{part}",
    response_model=PluginOut,
    dependencies=_write,
    responses=pr(404, 409, 422),
)
async def save_settings(plugin_id: str, part: str, body: SettingsIn, request: Request) -> PluginOut:
    m = _mgr(request)
    _out(m, plugin_id)
    try:
        problems = await m.save_settings(plugin_id, part, body.values)
    except PluginError as exc:
        raise _problem(exc) from None
    if problems:
        raise ProblemError(
            422,
            "Validation Failed",
            slug="validation",
            errors=[
                FieldError(field=f"body.values.{p.split(':')[0]}", message=p) for p in problems
            ],
        )
    return _out(m, plugin_id)


@router.post(
    "/{plugin_id}/settings/{part}/test",
    response_model=TestOut,
    dependencies=_write,
    responses=pr(404, 409),
)
async def test_settings(plugin_id: str, part: str, body: SettingsIn, request: Request) -> TestOut:
    m = _mgr(request)
    _out(m, plugin_id)
    try:
        ok, message = await m.test_settings(plugin_id, part, body.values)
    except PluginError as exc:
        raise _problem(exc) from None
    return TestOut(ok=ok, message=message)


@router.post(
    "/{plugin_id}/actions/{addon}/{method}",
    response_model=PluginJobOut,
    status_code=202,
    dependencies=_write,
    responses=pr(404, 409),
)
async def run_action(
    plugin_id: str, addon: str, method: str, body: ActionIn, request: Request
) -> PluginJobOut:
    m = _mgr(request)
    _out(m, plugin_id)
    try:
        job = await m.host.run_action(plugin_id, addon, method, body.item)
    except LookupError as exc:
        raise ProblemError(
            409, "Conflict", f"{exc} (is the plugin running?)", slug="conflict"
        ) from None
    return PluginJobOut(job_id=job)


@router.get(
    "/{plugin_id}/choosers/{addon}/{method}",
    response_model=ChoicesOut,
    dependencies=_read,
    responses=pr(404, 409, 502),
)
async def chooser_choices(
    plugin_id: str, addon: str, method: str, request: Request, item: str
) -> ChoicesOut:
    """A chooser's list for an item: what its dialog shows."""
    m = _mgr(request)
    _out(m, plugin_id)
    try:
        got = await m.host.choices(plugin_id, addon, method, item)
    except LookupError as exc:
        raise ProblemError(409, "Conflict", f"{exc} (is the plugin running?)",
                           slug="conflict") from None  # fmt: skip
    except TimeoutError:
        raise ProblemError(502, "Bad Gateway", "the plugin didn't answer in time",
                           slug="plugin-failed") from None  # fmt: skip
    except Exception as exc:  # the plugin's failure (a service down): said in the dialog
        raise ProblemError(502, "Bad Gateway", f"{type(exc).__name__}: {exc}",
                           slug="plugin-failed") from None  # fmt: skip
    items = [ChoiceOut(id=str(c.id), cells=dict(c.cells), tags=list(c.tags),
                       group=c.group, mark=c.mark) for c in got.items][:500]  # fmt: skip
    groups = list(dict.fromkeys(c.group for c in items if c.group))
    return ChoicesOut(columns=list(got.columns), items=items, filters=list(got.filters),
                      groups=groups, intro=got.intro, note=got.note, confirm=got.confirm,
                      empty=got.empty)  # fmt: skip


@router.post(
    "/{plugin_id}/choosers/{addon}/{method}",
    response_model=PluginJobOut,
    status_code=202,
    dependencies=_write,
    responses=pr(404, 409),
)
async def chooser_choose(
    plugin_id: str, addon: str, method: str, body: ChooseIn, request: Request
) -> PluginJobOut:
    """The ticked rows to the plugin, as a job (wait for it as for an action)."""
    m = _mgr(request)
    _out(m, plugin_id)
    try:
        job = await m.host.choose(plugin_id, addon, method, body.item, body.ids)
    except LookupError as exc:
        raise ProblemError(409, "Conflict", f"{exc} (is the plugin running?)",
                           slug="conflict") from None  # fmt: skip
    return PluginJobOut(job_id=job)


@router.post(
    "/install",
    response_model=PluginOut,
    status_code=201,
    dependencies=_write,
    responses=pr(409),  # (413 for a too large file: its name differs by Python version)
)
async def install(request: Request, file: UploadFile = File(...)) -> PluginOut:  # noqa: B008
    """Install a plugin from its wheel (.whl). It's approved and turned on; plugins run
    with Fetchbox's full access, so install only those from people you trust."""
    data = await file.read(MAX_WHEEL + 1)
    if len(data) > MAX_WHEEL:
        raise ProblemError(413, "Too Large", "a plugin wheel is at most 50 MB", slug="too-large")
    m = _mgr(request)
    try:
        pid = await m.install_wheel(data, file.filename or "plugin.whl")
    except PluginError as exc:
        raise _problem(exc) from None
    return _out(m, pid)


class InstallUrlIn(BaseModel):
    url: str = Field(description="The plugin's wheel (.whl) address")


@router.post(
    "/install-url", response_model=PluginOut, status_code=201, dependencies=_write,
    responses=pr(409),
)  # fmt: skip
async def install_url(body: InstallUrlIn, request: Request) -> PluginOut:
    """Install a plugin from its wheel's address (a release page's .whl link)."""
    m = _mgr(request)
    try:
        pid = await m.install_url(body.url)
    except PluginError as exc:
        raise _problem(exc) from None
    return _out(m, pid)


@router.post(
    "/{plugin_id}/update", response_model=PluginOut, dependencies=_write, responses=pr(404, 409)
)
async def update_plugin(plugin_id: str, request: Request) -> PluginOut:
    """Install the newer version from Fetchbox's latest release: it replaces this one,
    keeps its settings and stays on or off as it was."""
    m = _mgr(request)
    _out(m, plugin_id)
    found = _update(m, plugin_id, await _release_files(request))
    if found is None:
        raise ProblemError(409, "Conflict", "no newer version to install", slug="conflict")
    try:
        pid = await m.install_url(found["url"])
    except PluginError as exc:
        raise _problem(exc) from None
    return _out(m, pid)


@router.delete("/{plugin_id}", status_code=204, dependencies=_write, responses=pr(404))
async def remove(plugin_id: str, request: Request, keep_settings: bool = False) -> None:
    m = _mgr(request)
    _out(m, plugin_id)
    await m.remove(plugin_id, keep_settings=keep_settings)
