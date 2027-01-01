"""The download pipeline for plugins' media kinds: search, decide, grab, and import.

The kind answers what's specific to it (the queries to ask, what a release name says,
which file is which item, the naming); Fetchbox does the rest as for every title: the
indexers, the blocklist, grabs, the download clients, placing files, history and events.
Movies, TV and music keep their own pipeline; this one runs only for plugin kinds.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

import structlog
from sqlalchemy import select

from fetchbox.core.errors import NotFoundError
from fetchbox.core.events import Actor
from fetchbox.modules.library.naming import safe_component
from fetchbox.modules.library.service import ImportProblem
from fetchbox.modules.media.models import PluginItem, Title, WantedItem
from fetchbox.modules.releases.decision import Decision, title_key
from fetchbox.modules.releases.parser import parse_release
from fetchbox.modules.releases.refusals import Refused, record, round_up, summarize
from fetchbox.modules.releases.rules import compile_rules
from fetchbox.modules.system.config import RulesConfig
from fetchbox.plugin.proxy import RunningKind
from fetchbox.plugin.titles import LOOKUP_SECONDS, PluginTitles
from fetchbox.providers.indexers import ReleaseCandidate, SearchQuery
from fetchbox_plugin import File, Group, Item, TitleDetails

log = structlog.get_logger(__name__)

SEARCH_MISSING = "plugins.search_missing"  # the schedule (and job) that searches them all


@dataclass
class Pick:
    candidate: ReleaseCandidate
    quality: str
    rank: int  # the kind's quality order: 0 is the best
    items: list[str]  # the wanted items it covers
    off_ideal: float = 0  # how far its size per item is from the ideal (MB); 0: no ideal


class PluginPipeline:
    def __init__(self, titles: PluginTitles, *, sources: Any, grabs: Any, library: Any) -> None:
        # Settings > Download rules (set by the app): a type's formats and release names
        self.rules: Callable[[], RulesConfig] | None = None
        # Settings > Searching > Look for upgrades (set by the app; off: none)
        self.upgrades: Callable[[], str] | None = None  # off, ask, auto
        self.titles = titles
        self.sources = sources
        self.grabs = grabs
        self.library = library
        self.db = titles.db

    async def _rows(self, title_id: str) -> list[tuple[PluginItem, WantedItem]]:
        async with self.db.sessionmaker() as s:
            return [
                (p, w)
                for p, w in (
                    await s.execute(
                        select(PluginItem, WantedItem)
                        .join(WantedItem, WantedItem.plugin_item_id == PluginItem.id)
                        .where(PluginItem.title_id == title_id)
                    )
                ).all()
            ]

    def qualities(self, title: Title, kind: RunningKind) -> tuple[list[str], str]:
        """The title's accepted qualities (best first) and its cutoff: as chosen on its page,
        else the type's in Download rules, else every quality of the kind (the best enough)."""
        names = list(kind.qualities.names)
        defaults = self.rules().of(title.kind) if self.rules else None
        meta = title.meta or {}
        chosen = (
            [q for q in meta.get("qualities") or [] if q in names]
            or [q for q in (defaults.qualities if defaults else []) if q in names]
            or names
        )
        cutoff = str(meta.get("cutoff") or (defaults.cutoff if defaults else "") or "")
        return chosen, cutoff if cutoff in chosen else chosen[0]

    async def current(self, wanted_ids: list[str]) -> dict[str, str]:
        """The quality of each item's file, by wanted item."""
        from fetchbox.modules.library.models import MediaFile, MediaFileItem

        if not wanted_ids:
            return {}
        async with self.db.sessionmaker() as s:
            rows = (
                await s.execute(
                    select(MediaFileItem.wanted_item_id, MediaFile.quality)
                    .join(MediaFile, MediaFile.id == MediaFileItem.media_file_id)
                    .where(MediaFileItem.wanted_item_id.in_(wanted_ids))
                )
            ).all()
        return {w: str((q or {}).get("name") or "Unknown") for w, q in rows}

    @staticmethod
    def _details(title: Title, rows: list[tuple[PluginItem, WantedItem]]) -> TitleDetails:
        meta = title.meta or {}
        items = [Item(p.ref, p.number, p.name, p.released, p.group_ref) for p, _w in rows]
        groups = [Group(g["ref"], g.get("number"), g.get("name")) for g in meta.get("groups") or []]
        return TitleDetails(meta.get("ref") or title.id, title.name, title.year,
                            meta.get("overview") or "", meta.get("poster_url"), groups=groups,
                            items=items, extra=dict(meta.get("extra") or {}),
                            aliases=list(meta.get("aliases") or []))  # fmt: skip

    # ---- search, decide, grab --------------------------------------------------------------

    async def search(
        self, title_id: str, item_ids: list[str] | None = None, *, actor: Actor
    ) -> dict[str, Any]:
        """Search for a plugin kind's title's wanted items (all that are out and missing, or
        those given), and grab the best releases."""
        title = await self.titles.media.get_title(title_id)
        kind, _got = self.titles.kind(title.kind)
        rows, wanted, allowed, files = await self._wanted(title, kind, item_ids)
        if not wanted:
            return {"searched": 0, "results": 0, "grabbed": 0}
        details = self._details(title, rows)
        items = [Item(p.ref, p.number, p.name, p.released, p.group_ref) for p, _w in wanted]
        queries = await kind.queries(details, items)
        sources = await self.sources.release_sources()
        found: dict[str, ReleaseCandidate] = {}
        for q in queries:
            sq = SearchQuery(
                kind=title.kind, terms=(q.text,), categories=q.categories or kind.categories
            )
            for src in sources:
                try:
                    async with asyncio.timeout(LOOKUP_SECONDS):
                        for c in await src.search(sq):
                            found.setdefault(c.info_hash or c.guid or c.title, c)
                except Exception as exc:  # one indexer failing never stops the search
                    log.warning(
                        "plugin.search_indexer_failed",
                        indexer=getattr(src, "name", ""),
                        error=str(exc),
                    )
        refused: list[Refused] = []
        picks = await self.decide(
            title, kind, details, wanted, list(found.values()), allowed=allowed,
            current={w.id: _rank(files[w.id], allowed) for _p, w in wanted if w.id in files},
            refused=refused,
        )  # fmt: skip
        if not any(w.id in files for _p, w in wanted):  # missing: found but not taken?
            await record(self.db, self.grabs.bus, title.id, title.name,
                         summarize(title.name, refused, len(picks)))  # fmt: skip
        grabbed = await self._grab(picks, wanted, actor, asked=bool(item_ids))
        return {"searched": len(queries), "results": len(found), "grabbed": len(grabbed)}

    async def choose(
        self, title_id: str, wanted_item_id: str
    ) -> tuple[list[tuple[Decision, list[str]]], int, list[tuple[str, str]]]:
        """Choose a release, for one of a plugin kind's items: every release the indexers
        have for it, judged as a search would, best first, those it wouldn't take last with
        why. ((each release, the items it covers), indexers asked, (indexer, error))."""
        from fetchbox.modules.releases.decision import Rejection

        title = await self.titles.media.get_title(title_id)
        kind, _got = self.titles.kind(title.kind)
        rows = await self._rows(title.id)
        wanted = [(p, w) for p, w in rows if w.id == wanted_item_id]
        if not wanted:
            raise NotFoundError("item", wanted_item_id)
        allowed, _cutoff = self.qualities(title, kind)
        files = await self.current([w.id for _p, w in wanted if w.state == "acquired"])
        details = self._details(title, rows)
        p, _w = wanted[0]
        one = Item(p.ref, p.number, p.name, p.released, p.group_ref)
        queries = await kind.queries(details, [one])
        sources = await self.sources.release_sources()
        found: dict[str, ReleaseCandidate] = {}
        failures: list[tuple[str, str]] = []
        for q in queries:
            sq = SearchQuery(
                kind=title.kind, terms=(q.text,), categories=q.categories or kind.categories
            )
            for src in sources:
                try:
                    async with asyncio.timeout(LOOKUP_SECONDS):
                        for c in await src.search(sq):
                            found.setdefault(c.info_hash or c.guid or c.title, c)
                except Exception as exc:  # one indexer failing never stops the search
                    failures.append((str(getattr(src, "name", "")), str(exc)))
        skipped: list[tuple[ReleaseCandidate, str, str, str | None]] = []
        picks = await self.decide(
            title, kind, details, wanted, list(found.values()), allowed=allowed,
            current={w.id: _rank(files[w.id], allowed) for _p, w in wanted if w.id in files},
            skipped=skipped,
        )  # fmt: skip

        def decision(c: ReleaseCandidate, quality: str, why: list[Rejection]) -> Decision:
            return Decision(candidate=c, parsed=parse_release(c.title), quality=quality,
                            tier=None, format_score=0, matched_formats=[], cutoff_met=False,
                            rejections=why)  # fmt: skip

        out = [(decision(pk.candidate, pk.quality, []), list(pk.items)) for pk in picks]
        out += [
            (decision(c, quality or "Unknown", [Rejection(code=code, message=words)]),
             [wanted_item_id])
            for c, code, words, quality in skipped
        ]  # fmt: skip
        return out, len(sources), failures

    async def file_name(
        self, title: Title, kind: RunningKind, details: TitleDetails, item: Item, suffix: str
    ) -> str:
        """Where an item's file goes in its library folder: the kind's naming (its pattern
        filled in by its name_tokens), each part made safe, with the file's own suffix. A
        title with its own folder (one already there, used when it was added; another
        named): its files go in there, named as the naming names them."""
        rel = (await self.pattern(title, kind)).format(**await kind.name_tokens(details, item))
        parts = [safe_component(x) for x in PurePosixPath(rel).parts if x not in ("", ".", "..")]
        if title.folder and parts:
            own = [safe_component(x) for x in PurePosixPath(title.folder).parts
                   if x not in ("", ".", "..")]  # fmt: skip
            parts = [*own, parts[-1]]
        return "/".join(parts) + suffix.lower()

    async def pattern(self, title: Title, kind: RunningKind) -> str:
        """The title's file naming: its library folder's, chosen in Settings > Library, else
        its plugin's own."""
        return (await self.library.plugin_pattern(await self.destination(title))) or str(
            kind.naming.pattern
        )

    async def check_pattern(self, kind: RunningKind, pattern: str) -> str:
        """A file naming for the kind: only its tokens ({series}, {issue:03}…), and one it
        can fill in. Raises ValueError saying what's wrong."""
        import string

        pattern = pattern.strip()
        if not pattern:
            raise ValueError("a naming can't be empty")
        tokens = set(kind.naming.tokens)
        try:
            fields = [f for _lit, f, _spec, _conv in string.Formatter().parse(pattern) if f]
        except ValueError as exc:
            raise ValueError(f"not a naming: {exc}") from None
        unknown = sorted({f.split(".")[0].split("[")[0] for f in fields} - tokens)
        if unknown:
            raise ValueError(f"{', '.join('{' + u + '}' for u in unknown)}: not one of "
                             f"{', '.join('{' + t + '}' for t in sorted(tokens))}")  # fmt: skip
        details = TitleDetails("example", "Example", 2024)
        item = Item("1", 1.0, "Example", date(2024, 1, 1))
        try:
            pattern.format(**await kind.name_tokens(details, item))
        except Exception as exc:
            raise ValueError(f"can't be filled in: {exc}") from None
        return pattern

    async def samples(self, kind_id: str, pattern: str) -> list[str]:
        """What the naming gives: a few items of the kind's titles in the library (else an
        example)."""
        kind, _got = self.titles.kind(kind_id)
        async with self.db.sessionmaker() as s:
            titles = list(
                (await s.execute(select(Title).where(Title.kind == kind_id).limit(3))).scalars()
            )
        out: list[str] = []
        for t in titles:
            rows = await self._rows(t.id)
            details = self._details(t, rows)
            for p, _w in rows[:2]:
                item = Item(p.ref, p.number, p.name, p.released, p.group_ref)
                try:
                    rel = pattern.format(**await kind.name_tokens(details, item))
                except Exception:
                    continue
                out.append("/".join(safe_component(x) for x in PurePosixPath(rel).parts
                                    if x not in ("", ".", "..")) + _suffix(kind))  # fmt: skip
        if not out:
            item = Item("1", 1.0, "Example", date(2024, 1, 1))
            example = TitleDetails("example", "Example", 2024)
            rel = pattern.format(**await kind.name_tokens(example, item))
            out.append(
                "/".join(safe_component(x) for x in PurePosixPath(rel).parts) + _suffix(kind)
            )
        return out[:4]

    async def destination(self, title: Title) -> Any:
        """The title's library folder: its own, else its kind's."""
        if title.destination_id:
            return await self.titles.storage.destination(title.destination_id)
        return await self.titles.folder(title.kind)

    async def folder_of(self, title: Title) -> str | None:
        """The title's folder in its library folder, by its naming: the folder its first
        item's file goes in (None: its files go straight in the library folder)."""
        try:
            kind, _got = self.titles.kind(title.kind)
        except Exception:
            return None
        rows = await self._rows(title.id)
        if not rows:
            return None
        p, _w = rows[0]
        item = Item(p.ref, p.number, p.name, p.released, p.group_ref)
        rel = await self.file_name(title, kind, self._details(title, rows), item, "")
        return rel.rsplit("/", 1)[0] if "/" in rel else None

    async def name_for(self, title: Title, items: list[WantedItem], suffix: str) -> str | None:
        """Where a file already in the library goes by the naming now (Rename): its first
        item's name."""
        kind, _got = self.titles.kind(title.kind)
        rows = await self._rows(title.id)
        mine = {w.id for w in items}
        found = [p for p, w in rows if w.id in mine]
        if not found:
            return None
        p = found[0]
        item = Item(p.ref, p.number, p.name, p.released, p.group_ref)
        return await self.file_name(title, kind, self._details(title, rows), item, suffix)

    async def rescan(self, title: Title, dest: Any) -> dict[str, Any]:
        """Files already in a plugin kind's title's folder that Fetchbox doesn't know: those
        its plugin reads as its items count as in the library, where they are (nothing is
        moved, renamed or searched for). {adopted, unplaced, folder}."""
        from fetchbox.modules.library.models import MediaFile

        kind, _got = self.titles.kind(title.kind)
        rows = await self._rows(title.id)
        details = self._details(title, rows)
        root = Path(dest.path)
        sub = title.folder or await self.folder_of(title)
        folder = root / sub if sub else root
        out: dict[str, Any] = {"adopted": 0, "by_plex": 0, "unplaced": [], "folder": str(folder)}
        if not rows or not await asyncio.to_thread(folder.is_dir):
            return out
        types = {t.lower() for t in kind.file_types}

        def files_in() -> list[str]:
            found = []
            for dirpath, dirnames, names in os.walk(folder):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for n in names:
                    if PurePosixPath(n).suffix.lower() in types:
                        found.append(Path(dirpath, n).relative_to(root).as_posix())
            return sorted(found)

        files = await asyncio.to_thread(files_in)
        async with self.db.sessionmaker() as s:
            known = set(
                (
                    await s.execute(
                        select(MediaFile.relative_path).where(
                            MediaFile.destination_id == dest.id,
                            MediaFile.relative_path.in_(files),
                        )
                    )
                ).scalars()
            )
        want_keys = {k for k in map(title_key, [details.name, *details.aliases]) if k}
        by_number = {p.number: w for p, w in rows if p.number is not None}
        allowed, cutoff = self.qualities(title, kind)
        for rel in [f for f in files if f not in known]:
            try:
                parsed = await kind.parse(PurePosixPath(rel).name)
            except Exception:
                parsed = None
            if parsed is None or title_key(parsed.title) not in want_keys:
                out["unplaced"].append(rel)
                continue
            items = [by_number[n] for n in parsed.numbers if n in by_number]
            if not items and len(rows) == 1:  # (a book: its one item)
                items = [rows[0][1]]
            if not items:
                out["unplaced"].append(rel)
                continue
            quality = parsed.quality or "Unknown"
            met = _rank(quality, allowed) <= _rank(cutoff, allowed)
            if await self.library.adopt(title, dest, rel, items, judged=(quality, met)):
                out["adopted"] += 1
        return out

    async def rss(self, releases: list[ReleaseCandidate]) -> tuple[int, list[str]]:
        """The RSS sync's releases, offered to every plugin kind's title: (titles that had
        any of theirs, releases grabbed)."""
        actor = Actor(type="system", id="automation", name="RSS sync")
        matched, grabbed = 0, []
        for kind_id, kind, _got in self.titles.running():
            async with self.db.sessionmaker() as s:
                titles = list(
                    (await s.execute(select(Title).where(Title.kind == kind_id))).scalars()
                )
            for title in titles:
                rows, wanted, allowed, files = await self._wanted(title, kind, None)
                if not wanted:
                    continue
                current = {w.id: _rank(files[w.id], allowed) for _p, w in wanted if w.id in files}
                details = self._details(title, rows)
                picks = await self.decide(
                    title, kind, details, wanted, releases, allowed=allowed, current=current
                )
                if picks:
                    matched += 1
                    grabbed += await self._grab(picks, wanted, actor)
        return matched, grabbed

    async def _grab(
        self,
        picks: list[Pick],
        wanted: list[tuple[PluginItem, WantedItem]],
        actor: Actor,
        *,
        asked: bool = False,
    ) -> list[str]:
        """Grab the best releases until every wanted item is covered; their names. An
        upgrade, with Look for upgrades on Ask first (items not asked for by name): kept
        to be confirmed in the Queue instead."""
        out: list[str] = []
        needed = {w.id for _p, w in wanted}
        have = {w.id for _p, w in wanted if w.state == "acquired"}
        ask = not asked and self.upgrades is not None and self.upgrades() == "ask"
        for pick in picks:
            if not set(pick.items) <= needed:
                continue  # already covered by a better release
            decision = Decision(
                candidate=pick.candidate, parsed=parse_release(pick.candidate.title),
                quality=pick.quality, tier=None, format_score=0, matched_formats=[],
                cutoff_met=False,
            )  # fmt: skip
            if ask and set(pick.items) <= have:
                await self.grabs.offer(decision, pick.items)
                needed -= set(pick.items)
                if not needed:
                    break
                continue
            try:
                _grab, created = await self.grabs.grab(
                    decision, pick.items, reason="search", actor=actor
                )
            except Exception as exc:  # taken meanwhile, gone: the next one
                log.info("plugin.grab_skipped", release=pick.candidate.title, why=str(exc))
                continue
            if created:
                out.append(pick.candidate.title)
                needed -= set(pick.items)
            if not needed:
                break
        return out

    async def _wanted(
        self, title: Title, kind: RunningKind, item_ids: list[str] | None
    ) -> tuple[
        list[tuple[PluginItem, WantedItem]],
        list[tuple[PluginItem, WantedItem]],
        list[str],
        dict[str, str],
    ]:
        """(all items, those to look for, accepted qualities, the files' qualities): the
        missing ones out now, and those with a file below the cutoff (upgrades)."""
        rows = await self._rows(title.id)
        today = date.today()
        allowed, cutoff = self.qualities(title, kind)
        files = await self.current([w.id for _p, w in rows if w.state == "acquired"])

        looks = bool(item_ids) or self.upgrades is None or self.upgrades() != "off"

        def upgradable(w: WantedItem) -> bool:
            if not looks:  # upgrades off: only items asked for by name
                return False
            have = files.get(w.id)
            return have is not None and _rank(have, allowed) > _rank(cutoff, allowed)

        wanted = [
            (p, w) for p, w in rows
            if (w.id in item_ids if item_ids else w.monitored)
            and ((w.state == "missing" and (item_ids or p.released is None or p.released <= today))
                 or (w.state == "acquired" and upgradable(w)))
        ]  # fmt: skip
        return rows, wanted, allowed, files

    async def decide(
        self,
        title: Title,
        kind: RunningKind,
        details: TitleDetails,
        wanted: list[tuple[PluginItem, WantedItem]],
        found: list[ReleaseCandidate],
        *,
        allowed: list[str] | None = None,
        current: dict[str, int] | None = None,
        refused: list[Refused] | None = None,
        skipped: list[tuple[ReleaseCandidate, str, str, str | None]] | None = None,
    ) -> list[Pick]:
        """The releases worth grabbing, best first: this title's, of wanted items, not
        blocklisted, of an accepted quality (an item that has a file: only a better one);
        the better quality, then more wanted items, then more seeders. ``skipped``: each
        release not taken, (it, why: a RejectionCode, in words, its quality), for Choose a
        release to list."""

        def skip(c: ReleaseCandidate, code: str, words: str, quality: str | None = None) -> None:
            if skipped is not None:
                skipped.append((c, code, words, quality))

        allowed = allowed or list(kind.qualities.names)
        current = current or {}
        by_number = {p.number: w.id for p, w in wanted if p.number is not None}
        # a whole group (volume): its wanted items, by the group's number
        in_group: dict[float, list[str]] = {}
        group_number = {g.ref: g.number for g in details.groups if g.number is not None}
        for p, w in wanted:
            if p.group_ref in group_number:
                in_group.setdefault(group_number[p.group_ref], []).append(w.id)
        entries = await self.grabs.blocklist(title.id)
        blocked = {(e.release_title or "").lower() for e in entries}
        blocked |= {e.info_hash for e in entries if e.info_hash}
        # its name, or another it's known by (API 1.7: a manga's original-language name)
        want_keys = {k for k in map(title_key, [details.name, *details.aliases]) if k}
        names = list(kind.qualities.names)
        # Download rules: Never / Must include skip a release; Prefer ranks it
        rules = compile_rules(self.rules(), title.kind) if self.rules else None
        # sizes per item, MB (smallest, ideal, largest): the type's own (Download rules),
        # else what the plugin declares
        declared: dict[str, tuple[float, float | None]] = getattr(kind.qualities, "sizes", {})
        sizes: dict[str, tuple[float, float | None, float | None]] = {
            q: (lo, None, hi) for q, (lo, hi) in declared.items()
        }
        if self.rules:
            for q, v in self.rules().of(title.kind).sizes.items():
                sizes[q] = (v.min, v.preferred, v.max)
        if getattr(title, "any_size", False):
            sizes = {}  # the title takes any size (its page)
        allowance = getattr(title, "size_allowance", None) or 1.0  # the title's own
        picks = []
        for c in found:
            if c.title.lower() in blocked or (c.info_hash and c.info_hash in blocked):
                skip(c, "blocklisted", "Blocklisted")
                continue
            if rules and (rules.never_hit(c.title) or rules.must_miss(c.title)):
                skip(c, "rule", "Download rules: Never, or Must include")
                continue
            try:
                parsed = await kind.parse(c.title)
            except Exception:  # the plugin's parser failing on a name: not this kind's
                parsed = None
            if parsed is None or title_key(parsed.title) not in want_keys:
                skip(c, "wrong_title", f"Not {details.name}")
                continue
            if (
                parsed.year
                and details.year
                and abs(parsed.year - details.year) > 1
                and len(parsed.numbers) != 1
            ):
                skip(c, "wrong_year", f"{parsed.year}, not {details.year}")
                continue
            quality = parsed.quality if parsed.quality in names else None
            if quality is not None and quality not in allowed:
                skip(c, "quality_not_allowed", f"{quality}: not a quality this title takes",
                     quality)  # fmt: skip
                continue  # a quality the title doesn't accept
            rank = _rank(quality or "Unknown", allowed)
            ids = [by_number[n] for n in parsed.numbers if n in by_number]
            if not parsed.numbers and parsed.group is not None:
                ids = in_group.get(parsed.group, [])  # a whole volume
            covered = [
                w for w in dict.fromkeys(ids)
                if w not in current or (quality is not None and rank < current[w])
            ]  # fmt: skip
            if not covered:
                if ids:
                    skip(c, "not_an_upgrade", "Not better than the file it has", quality)
                else:
                    skip(c, "wrong_episode", f"Not a wanted {kind.levels[-1]}", quality)
                continue
            bounds = sizes.get(quality) if quality is not None else None
            off = 0.0
            if bounds is not None and c.size:
                n = len(parsed.numbers) or len(dict.fromkeys(ids)) or 1
                mb = c.size / 1_000_000 / n  # per item
                lo, ideal, hi = bounds
                off = abs(mb - ideal * allowance) if ideal is not None else 0.0
                too: str | None = None
                if mb < lo * allowance:
                    too = "size_too_small"
                elif hi is not None and mb > hi * allowance:
                    too = "size_too_large"
                if too:  # the kind's sizes for this quality, times the allowance
                    if refused is not None:
                        need = round_up(mb / hi) if too == "size_too_large" and hi else None
                        refused.append(Refused(c.title, c.size, c.seeders, quality, (too,),
                                               allowance_needed=need))  # fmt: skip
                    skip(c, too, "Too small" if too == "size_too_small" else "Too large",
                         quality)  # fmt: skip
                    continue
            picks.append(Pick(c, quality or "Unknown", rank, covered, off))
        bonus = rules.bonus if rules else (lambda _t: 0)
        picks.sort(
            key=lambda p: (p.rank, -bonus(p.candidate.title), -len(p.items), p.off_ideal,
                           -(p.candidate.seeders or 0))
        )  # fmt: skip
        return picks

    # ---- import ----------------------------------------------------------------------------

    async def import_download(
        self, d: Any, grab: Any, title: Title, waiting: list[WantedItem], dest: Any
    ) -> dict[str, Any]:
        """A finished download of a plugin kind's title: the kind says which file is which
        item; each is named by the kind's naming and filed like any other."""
        lib = self.library
        try:
            kind, _got = self.titles.kind(title.kind)
        except Exception:
            raise ImportProblem(f"the plugin for {title.kind} isn't running") from None
        rows = await self._rows(title.id)
        by_wanted = {w.id: p for p, w in rows}
        items = [
            Item(by_wanted[w.id].ref, by_wanted[w.id].number, by_wanted[w.id].name,
                 by_wanted[w.id].released, by_wanted[w.id].group_ref)
            for w in waiting if w.id in by_wanted
        ]  # fmt: skip
        ref_to_wanted = {by_wanted[w.id].ref: w for w in waiting if w.id in by_wanted}
        client_files = {f.path.replace("\\", "/"): f for f in await lib._files(d)}
        files = [File(path, f.size) for path, f in client_files.items()]
        try:
            chosen = await kind.pick(files, items)
        except Exception as exc:
            raise ImportProblem(
                f"{kind.name} couldn't tell the files apart: {exc}", retry=False
            ) from None
        if not chosen:
            raise ImportProblem(
                f"no file in the download is one of the wanted {kind.levels[-1]}s", retry=False
            )
        details = self._details(title, rows)
        quality = (grab.release or {}).get("quality") or "Unknown"
        parsed = parse_release(grab.release_title)
        done = []
        for path, ref in chosen.items():
            cf = client_files.get(path.replace("\\", "/"))
            w = ref_to_wanted.get(ref)
            if cf is None or w is None:
                continue
            item = next(i for i in items if i.ref == ref)
            try:
                rel = await self.file_name(
                    title, kind, details, item, PurePosixPath(cf.path).suffix
                )
            except Exception as exc:
                raise ImportProblem(f"{kind.name}'s naming failed: {exc}", retry=False) from None
            src = await lib._on_disk(d, cf)
            dst = Path(dest.path) / rel
            mode = await lib._place(src, dst, dest, d, cf.path, items=[w])
            mf, replaced, _cutoff = await lib._record(
                d, grab, title, dest, [w], rel, dst, mode, parsed, quality, 0, None, cf.path
            )
            await lib._announce(title, dest, mf, rel, quality, mode, replaced)
            done.append({"media_file_id": mf.id, "path": str(dst), "link_mode": mode})
        if not done:
            raise ImportProblem("the plugin chose no file of the download", retry=False)
        return {"files": done}

    # ---- every few hours ---------------------------------------------------------------------

    async def search_missing(self, *, actor: Actor) -> dict[str, Any]:
        """Every plugin kind's titles with wanted items out and missing: searched."""
        running = {kid for kid, _k, _g in self.titles.running()}
        if not running:
            return {"titles": 0, "grabbed": 0}
        async with self.db.sessionmaker() as s:
            ids = list((await s.execute(select(Title.id).where(Title.kind.in_(running)))).scalars())
        grabbed = 0
        for tid in ids:
            try:
                grabbed += (await self.search(tid, actor=actor))["grabbed"]
            except Exception as exc:
                log.warning("plugin.search_missing_failed", title=tid, error=str(exc))
        return {"titles": len(ids), "grabbed": grabbed}


def _suffix(kind: RunningKind) -> str:
    """The file type of the kind's best quality, for an example name (Comics: ".cbz")."""
    types = {t.lower() for t in kind.file_types}
    for q in kind.qualities.names:
        if f".{q.lower()}" in types:
            return f".{q.lower()}"
    return sorted(types)[0] if types else ""


def _rank(quality: str, allowed: list[str]) -> int:
    """0 for the best accepted quality; unknown and unaccepted ones after every accepted."""
    return allowed.index(quality) if quality in allowed else len(allowed)
