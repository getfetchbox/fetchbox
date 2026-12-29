from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from fetchbox.core.errors import FieldError, ProblemError
from fetchbox.core.errors import problem_responses as pr
from fetchbox.core.idempotency import IdempotencyKey, idempotent
from fetchbox.core.state import State
from fetchbox.modules.auth.deps import CurrentPrincipal, require
from fetchbox.modules.releases.decision import Decision
from fetchbox.modules.releases.grabs import GrabsService
from fetchbox.modules.releases.models import Grab
from fetchbox.modules.releases.offered import offered
from fetchbox.modules.releases.rules import preview
from fetchbox.modules.releases.service import ReleasesService
from fetchbox.modules.system.config import RulesConfig
from fetchbox.modules.trending.router import FoundItem, merge_same, trending_item

router = APIRouter(prefix="/releases", tags=["releases"])
_read = [Depends(require("releases:read"))]


def _svc(request: Request) -> ReleasesService:
    svc: ReleasesService = request.app.state.releases
    return svc


class ReleaseOut(Decision):
    release_id: str = Field(description="Refer to this release when grabbing it (1 hour)")


class IndexerFailureOut(BaseModel):
    indexer_id: str
    indexer_name: str
    error: str


class InteractiveOut(BaseModel):
    wanted_item_id: str | None = Field(description="The movie or episode searched")
    title_id: str = ""
    season: int | None = Field(default=None, description="Set for a season search")
    indexers_searched: int
    releases: list[ReleaseOut] = Field(description="Best first; rejected ones last, with reasons")
    picks: list[str] = Field(description="release_ids an automatic search would grab")
    failures: list[IndexerFailureOut]


@router.get("", response_model=InteractiveOut, dependencies=_read, responses=pr(404, 409, 422))
async def interactive_search(
    request: Request,
    p: CurrentPrincipal,
    wanted_item_id: str | None = Query(None, min_length=1, description="A movie or an episode"),
    title_id: str | None = Query(
        None,
        min_length=1,
        description="With season: a season search; alone, the whole title (a series' "
        "every season, complete-series packs too)",
    ),
    season: int | None = Query(None, ge=0),
    version_id: str | None = Query(
        None, min_length=1, description="With title_id: an extra version's (else the main one)"
    ),
) -> InteractiveOut:
    """Search every enabled indexer now and return every result, scored and ranked: for
    one movie or episode (`wanted_item_id`), or a whole season (`title_id` + `season`,
    which also finds season packs; grabbing one covers every episode it contains)."""
    svc = _svc(request)
    if wanted_item_id:
        res = await svc.interactive(wanted_item_id, actor=p.actor())
    elif title_id and season is not None:
        res = await svc.interactive_season(title_id, season, actor=p.actor(), version_id=version_id)
    elif title_id:
        res = await svc.interactive_title(title_id, actor=p.actor(), version_id=version_id)
    else:
        raise ProblemError(
            422,
            "Validation Failed",
            "give wanted_item_id, or title_id and season",
            slug="validation",
            errors=[FieldError(field="query.wanted_item_id", message="required")],
        )
    by_decision = {
        id(d): rid for d, rid in zip(res.outcome.decisions, res.release_ids, strict=True)
    }
    releases = [
        ReleaseOut(**d.model_dump(), release_id=rid)
        for d, rid in zip(res.outcome.decisions, res.release_ids, strict=True)
    ]
    return InteractiveOut(
        wanted_item_id=res.wanted_item_id,
        title_id=res.title_id,
        season=res.season,
        indexers_searched=res.indexers,
        releases=releases,
        picks=[by_decision[id(d)] for d in res.outcome.picks],
        failures=[
            IndexerFailureOut(indexer_id=f.source_id, indexer_name=f.source_name, error=f.error)
            for f in res.outcome.failures
        ],
    )


def _interactive_out(res: Any) -> InteractiveOut:
    by_decision = {
        id(d): rid for d, rid in zip(res.outcome.decisions, res.release_ids, strict=True)
    }
    return InteractiveOut(
        wanted_item_id=res.wanted_item_id,
        title_id=res.title_id,
        season=res.season,
        indexers_searched=res.indexers,
        releases=[
            ReleaseOut(**d.model_dump(), release_id=rid)
            for d, rid in zip(res.outcome.decisions, res.release_ids, strict=True)
        ],
        picks=[by_decision[id(d)] for d in res.outcome.picks],
        failures=[],
    )


@router.post(
    "/upload", response_model=InteractiveOut, dependencies=[Depends(require("releases:write"))],
    responses=pr(404, 409, 422),  # (413 for a too large file: its name differs by Python version)
)  # fmt: skip
async def upload_torrent(
    request: Request,
    p: CurrentPrincipal,
    torrent: UploadFile | None = File(None, description="A .torrent file"),  # noqa: B008
    magnet: str | None = Form(None, description="Or a magnet link"),
    wanted_item_id: str | None = Form(None, description="A movie or an episode"),
    title_id: str | None = Form(None, description="With season: a season; alone, the whole title"),
    season: int | None = Form(None, ge=0),
    version_id: str | None = Form(None, description="With title_id: an extra version's"),
) -> InteractiveOut:
    """Upload torrent: judge a .torrent file or a magnet link you give for a movie, an
    episode, a season or a whole show, as Choose a release judges what the indexers found.
    Grab its release_id as usual (POST /grabs; allow_rejected for one with reasons)."""
    from fetchbox.modules.releases.torrents import MAX_TORRENT

    data = await torrent.read(MAX_TORRENT + 1) if torrent is not None else None
    if data is not None and len(data) > MAX_TORRENT:
        raise ProblemError(
            413, "Too Large", "that file is too big to be a .torrent", slug="too-large"
        )
    if not data and not (magnet and magnet.strip()):
        raise ProblemError(422, "Validation Failed", "give a .torrent file or a magnet link",
                           slug="validation")  # fmt: skip
    res = await _svc(request).upload(
        torrent=data or None, magnet=magnet, actor=p.actor(), wanted_item_id=wanted_item_id,
        title_id=title_id, season=season, version_id=version_id,
    )  # fmt: skip
    return _interactive_out(res)


# ---- what the indexers have, by any text (to download as it is) ---------------------------


class FailureOut(BaseModel):
    indexer: str
    error: str


class FoundOut(BaseModel):
    indexers_searched: int
    failures: list[FailureOut]
    folder: str | None = Field(description="Where Other downloads go (None: the client's own)")
    items: list[FoundItem] = Field(
        description="As Trending's items, busiest first, each with its releases (best first): "
        "one with a title (summary, artist, hit) is added as usual; one without, unidentified, "
        "is downloaded as it is"
    )


@router.get("/find", response_model=FoundOut, dependencies=_read)
async def find_releases(
    request: Request,
    q: str = Query(min_length=2, max_length=200, description="Any text"),
    kind: str = Query("movie", max_length=40, description="movie, series, music, a plugin kind"),
) -> FoundOut:
    """Search every enabled indexer for any text: what they have, as titles. A title
    Fetchbox recognises is added as usual; one it doesn't can be downloaded as it is."""
    trending = request.app.state.trending
    cats = next((c for k, _, c in trending.kinds() if k == kind), ())
    svc = _svc(request)
    n, found, failures = await svc.find_text(q.strip(), kind, tuple(cats))
    owned: dict[str, dict[str, str]] = {}
    items = []
    for g, members, m, gk in await trending.identify(kind, found):
        if gk not in owned:
            owned[gk] = await trending.owned(gk)
        item = trending_item(g, m or {}, owned[gk], unidentified=not m, kind=gk)
        items.append(
            FoundItem(**item.model_dump(), offered=[offered(svc, c, kind) for c in members])
        )
    for gk in {i.kind for i in items if i.unidentified}:
        maybe = await trending.guesses(
            gk, [i.key for i in items if i.unidentified and i.kind == gk]
        )
        for i in items:
            if i.kind == gk:
                i.guesses = maybe.get(i.key, [])
    return FoundOut(
        indexers_searched=n,
        failures=[FailureOut(indexer=f.source_name, error=f.error) for f in failures],
        folder=await request.app.state.downloads.other_folder(),
        items=merge_same(items),
    )


# ---- grabs --------------------------------------------------------------------------------

grabs_router = APIRouter(tags=["releases"])
_write = [Depends(require("releases:write"))]


class GrabIn(BaseModel):
    release_id: str = Field(description="From GET /releases")
    wanted_item_ids: list[str] | None = Field(
        default=None, description="Defaults to the item the search was for"
    )
    reason: Literal["manual", "rss", "search", "upgrade"] = "manual"
    allow_rejected: bool = Field(default=False, description="Grab even though it was rejected")
    songs: list[str] | None = Field(
        default=None, max_length=500,
        description="An album's: just these songs taken from it (their MusicBrainz "
        "recordings; Choose a release on a song). Empty: the songs wanted",
    )  # fmt: skip


class GrabOut(BaseModel):
    id: str
    release_title: str
    info_hash: str | None
    indexer_id: str | None
    reason: str
    score: int | None
    actor: str
    wanted_item_ids: list[str]
    release: dict[str, Any] = Field(description="Snapshot of the decision at grab time")
    created_at: datetime


def _grab_out(g: Grab, items: list[str]) -> GrabOut:
    return GrabOut(
        id=g.id,
        release_title=g.release_title,
        info_hash=g.info_hash,
        indexer_id=g.indexer_id,
        reason=g.reason,
        score=g.score,
        actor=g.actor,
        wanted_item_ids=items,
        release=g.release,
        created_at=g.created_at,
    )


def _grabs(request: Request) -> GrabsService:
    svc: GrabsService = request.app.state.grabs
    return svc


@grabs_router.post(
    "/grabs",
    response_model=GrabOut,
    status_code=201,
    dependencies=_write,
    responses={
        200: {"description": "Already grabbed: the existing grab"},
        **pr(404, 409, 410, 422),
    },
)
async def create_grab(
    body: GrabIn,
    request: Request,
    state: State,
    p: CurrentPrincipal,
    idempotency_key: IdempotencyKey = None,
) -> Response:
    """Grab a release from a recent interactive search. Moves the items to `grabbed`."""

    async def run() -> Response:
        grab, created = await _svc(request).grab(
            body.release_id,
            wanted_item_ids=body.wanted_item_ids,
            reason=body.reason,
            allow_rejected=body.allow_rejected,
            actor=p.actor(),
            songs=body.songs,
        )
        _, items = await _grabs(request).get(grab.id)
        out = _grab_out(grab, items).model_dump(mode="json")
        return JSONResponse(
            out,
            status_code=201 if created else 200,
            headers={"Location": f"/api/v1/grabs/{grab.id}"},
        )

    return await idempotent(state.db, request, actor_id=p.id, key=idempotency_key, run=run)


@grabs_router.get("/grabs", response_model=list[GrabOut], dependencies=_read)
async def list_grabs(request: Request, wanted_item_id: str = Query(min_length=1)) -> list[GrabOut]:
    """Grabs for one wanted item, newest first."""
    return [_grab_out(g, i) for g, i in await _grabs(request).for_wanted(wanted_item_id)]


@grabs_router.get("/grabs/{grab_id}", response_model=GrabOut, dependencies=_read, responses=pr(404))
async def get_grab(grab_id: str, request: Request) -> GrabOut:
    return _grab_out(*await _grabs(request).get(grab_id))


# ---- blocklist ----------------------------------------------------------------------------


class BlockIn(BaseModel):
    release_id: str | None = Field(default=None, description="Block a release from a search")
    title_id: str | None = None
    info_hash: str | None = Field(default=None, pattern="^[0-9a-fA-F]{40}$")
    guid: str | None = Field(default=None, max_length=2000)
    release_title: str | None = Field(default=None, max_length=1000)
    reason: str | None = Field(default=None, max_length=500)


class BlockOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title_id: str | None
    info_hash: str | None
    guid: str | None
    release_title: str | None
    indexer_id: str | None
    reason: str | None
    created_at: datetime


@grabs_router.get("/blocklist", response_model=list[BlockOut], dependencies=_read)
async def list_blocklist(request: Request, title_id: str | None = None) -> list[BlockOut]:
    return [BlockOut.model_validate(b) for b in await _grabs(request).blocklist(title_id)]


@grabs_router.post(
    "/blocklist",
    response_model=BlockOut,
    status_code=201,
    dependencies=_write,
    responses={200: {"description": "Already blocklisted"}, **pr(410, 422)},
)
async def add_blocklist(body: BlockIn, request: Request, p: CurrentPrincipal) -> Response:
    """Never grab this release again (for its title, or everywhere without a title)."""
    fields = body.model_dump(exclude={"release_id"})
    if body.release_id:
        hit = _svc(request).cached(body.release_id)
        if hit is None:
            raise ProblemError(410, "Gone", "release is unknown or expired", slug="release-expired")
        c = hit.decision.candidate
        wanted = await request.app.state.media.get_wanted(hit.wanted_item_id)
        fields.update(
            title_id=body.title_id or wanted.title_id,
            info_hash=body.info_hash or c.info_hash,
            guid=body.guid or c.guid,
            release_title=body.release_title or c.title,
        )
        indexer_id = c.source_id or None
    else:
        indexer_id = None
    entry, created = await _grabs(request).block(**fields, indexer_id=indexer_id, actor=p.actor())
    return JSONResponse(
        BlockOut.model_validate(entry).model_dump(mode="json"), status_code=201 if created else 200
    )


@grabs_router.delete(
    "/blocklist/{entry_id}", status_code=204, dependencies=_write, responses=pr(404)
)
async def delete_blocklist(entry_id: str, request: Request, p: CurrentPrincipal) -> Response:
    await _grabs(request).unblock(entry_id, actor=p.actor())
    return Response(status_code=204)


# ---- Download rules ------------------------------------------------------------------------

rules_router = APIRouter(prefix="/download-rules", tags=["releases"])


class RulesPreviewIn(BaseModel):
    kind: str = Field(
        min_length=2, max_length=10, description="movie, series, music, or a plugin's"
    )
    rules: RulesConfig | None = Field(
        default=None, description="Rules to try (unsaved); empty: the saved ones"
    )
    titles: list[str] | None = Field(
        default=None, max_length=200, description="Release names to try; empty: recent ones"
    )


class RulesPreviewRow(BaseModel):
    title: str
    rejected: str | None = Field(description="Why the rules would never take it")
    bonus: int = Field(description="What Prefer words and patterns add to its rank")
    matched: list[str]


@rules_router.post("/preview", response_model=list[RulesPreviewRow], dependencies=_read)
async def preview_rules(body: RulesPreviewIn, request: Request) -> list[RulesPreviewRow]:
    """What some Download rules (saved, or a draft) make of release names: recent ones of
    that media type, or the ones given."""
    svc = _svc(request)
    rules = body.rules or request.app.state.config.current.rules
    titles = body.titles if body.titles is not None else await svc.recent_names(body.kind)
    return [RulesPreviewRow(**r) for r in preview(rules, body.kind, titles)]


# ---- upgrades waiting to be confirmed (Settings > Searching > Look for upgrades: Ask first)

upgrades_router = APIRouter(prefix="/upgrades", tags=["releases"])


class UpgradeOfferOut(BaseModel):
    id: str
    title_id: str
    title_name: str
    kind: str
    items: list[str] = Field(description="The wanted items it's for")
    label: str | None = Field(
        description="What of the title: S01E03, S01E01-E10, an album, an item (None: a movie)"
    )
    have: str | None = Field(description="The quality of the file there now")
    quality: str = Field(description="The better copy's")
    release_title: str
    size: int | None
    indexer: str
    found_at: datetime
    busy: bool = Field(description="Being downloaded right now: confirm once it's done")


class OfferIds(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)


class ConfirmedOut(BaseModel):
    grabbed: list[str] = Field(description="The grabs made")
    failed: list[str] = Field(description="Those that couldn't be, and why")


class DismissedOut(BaseModel):
    dismissed: int


@upgrades_router.get("", response_model=list[UpgradeOfferOut], dependencies=_read)
async def list_upgrade_offers(request: Request, state: State) -> list[UpgradeOfferOut]:
    """Better copies found while Look for upgrades is Ask first, waiting for somebody to
    confirm them (newest first)."""
    from sqlalchemy import select

    from fetchbox.modules.library.models import MediaFile, MediaFileItem
    from fetchbox.modules.media.models import (
        Album,
        Episode,
        PluginItem,
        Season,
        Title,
        WantedItem,
    )
    from fetchbox.modules.releases.grabs import BUSY

    offers = await _grabs(request).offers()
    if not offers:
        return []
    ids = {i for o in offers for i in o.items}
    async with state.db.sessionmaker() as s:
        rows = (
            await s.execute(
                select(WantedItem, Season.number, Episode.number, Album.name, PluginItem)
                .outerjoin(Episode, Episode.id == WantedItem.episode_id)
                .outerjoin(Season, Season.id == Episode.season_id)
                .outerjoin(Album, Album.id == WantedItem.album_id)
                .outerjoin(PluginItem, PluginItem.id == WantedItem.plugin_item_id)
                .where(WantedItem.id.in_(ids))
            )
        ).all()
        titles = {
            t.id: t
            for t in (
                await s.execute(select(Title).where(Title.id.in_({o.title_id for o in offers})))
            ).scalars()
        }
        quality = {
            wid: str((q or {}).get("name") or "")
            for wid, q in (
                await s.execute(
                    select(MediaFileItem.wanted_item_id, MediaFile.quality)
                    .join(MediaFile, MediaFile.id == MediaFileItem.media_file_id)
                    .where(MediaFileItem.wanted_item_id.in_(ids))
                )
            ).all()
        }
    item = {w.id: (w, sn, en, album, pi) for w, sn, en, album, pi in rows}
    out: list[UpgradeOfferOut] = []
    for o in offers:
        t = titles.get(o.title_id)
        if t is None:
            continue
        mine = [item[i] for i in o.items if i in item]
        out.append(
            UpgradeOfferOut(
                id=o.id, title_id=o.title_id, title_name=t.name, kind=t.kind, items=o.items,
                label=_offer_label(mine), have=next((quality[i] for i in o.items
                                                     if quality.get(i)), None),
                quality=o.quality, release_title=o.release_title, size=o.size,
                indexer=str((o.release.get("candidate") or {}).get("source_name") or ""),
                found_at=o.found_at, busy=any(w.state in BUSY for w, *_ in mine),
            )
        )  # fmt: skip
    return out


def _offer_label(mine: list[tuple[Any, Any, Any, Any, Any]]) -> str | None:
    eps = sorted((sn, en) for _w, sn, en, _a, _p in mine if sn is not None and en is not None)
    if eps:
        (s0, e0), (s1, e1) = eps[0], eps[-1]
        if len(eps) == 1:
            return f"S{s0:02d}E{e0:02d}"
        end = f"E{e1:02d}" if s0 == s1 else f"S{s1:02d}E{e1:02d}"
        return f"S{s0:02d}E{e0:02d}-{end}"
    albums = [a for _w, _s, _e, a, _p in mine if a]
    if albums:
        return ", ".join(albums)
    items = [p for *_rest, p in mine if p is not None]
    if items:
        p = items[0]
        num = f"#{p.number:g}" if p.number is not None else ""
        return " ".join(x for x in (num, p.name or "") if x) or None
    return None


@upgrades_router.post("/confirm", response_model=ConfirmedOut, dependencies=_write,
                      responses=pr(422))  # fmt: skip
async def confirm_upgrade_offers(
    body: OfferIds, request: Request, p: CurrentPrincipal
) -> ConfirmedOut:
    """Download these better copies (each its own grab)."""
    r = await _grabs(request).confirm_offers(body.ids, actor=p.actor())
    return ConfirmedOut(**r)


@upgrades_router.post("/dismiss", response_model=DismissedOut, dependencies=_write,
                      responses=pr(422))  # fmt: skip
async def dismiss_upgrade_offers(
    body: OfferIds, request: Request, p: CurrentPrincipal
) -> DismissedOut:
    """Not these: they go, and the same release isn't offered for them again."""
    return DismissedOut(dismissed=await _grabs(request).dismiss_offers(body.ids, actor=p.actor()))
