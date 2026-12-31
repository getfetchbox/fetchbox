"""Comics: a media kind for comic series and their issues, with metadata from ComicVine.

On the Add page a series is found by name (ComicVine); its issues are what's wanted and
downloaded, named "Saga (2012)/Saga #061 (2023).cbz" by default.

How it plugs into Fetchbox, start to finish (each place is marked "Fetchbox:" below):

1. Install: pyproject.toml's entry point ("fetchbox.plugins": comics = ...ComicsPlugin)
   is how Fetchbox finds the plugin in an installed wheel. ComicsPlugin says what it is,
   which plugin API it targets and what it uses (shown before it's turned on).
2. Settings: ComicsSettings becomes the form in Settings > Plugins (the key is a Secret:
   stored encrypted, never shown again); its test() is the Test button. Until the key is
   set the plugin doesn't start.
3. Turned on: Comics (a MediaKind) is registered: the Add page gets a Comics button, the
   Library a Comics tab, and a "Comics" library folder is made beside Movies the first
   time a series is added.
4. Add page: search() finds series by name; picking one calls title() for its issues.
   Fetchbox stores the series and makes each issue a wanted item (with its date, for the
   Calendar). The title page's Refresh calls title() again for new issues.
5. Searching (on request, and every 6 hours for what's missing): queries() says what to
   ask the indexers (in Settings > Indexers) for; Fetchbox searches them in `categories`.
6. Choosing: parse() reads each release name the indexers return; Fetchbox keeps those
   for this series and a wanted issue, in a quality the title accepts (`qualities`, best
   first; the cutoff is chosen per title), and grabs the best. RSS feeds go the same way.
7. Downloaded: Fetchbox's default pick() matches the files to issues (by the issue
   numbers in their names, among `file_types`); name_tokens() fills in `naming` for each
   file's place in the library. Better releases replace files below the title's cutoff.

Everything here uses only the plugin API (fetchbox_plugin), never Fetchbox's internals,
so it keeps working across Fetchbox versions within API 1.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import replace
from datetime import date, timedelta
from typing import Any, ClassVar

from fetchbox_comics import anilist
from fetchbox_comics.anilist import AniList
from fetchbox_comics.comicvine import VOLUME, ComicVine, _date, _plain, _year
from fetchbox_comics.names import claims, parse
from fetchbox_plugin import (
    Field,
    Hit,
    Item,
    MediaKind,
    Naming,
    Parsed,
    Permission,
    Plugin,
    Qualities,
    Query,
    Secret,
    Settings,
    TitleDetails,
)

try:  # plugin API 1.5: a title's other pictures
    from fetchbox_plugin import Picture
except ImportError:  # pragma: no cover
    Picture = None  # type: ignore[assignment,misc]

# Plugin API 1.5 (Fetchbox 0.14.0) gives items an overview and a cover; an older Fetchbox's
# Item has neither, so they're only given where it has them
NEW_API = "overview" in getattr(Item, "__dataclass_fields__", {})
# Plugin API 1.7 (Fetchbox 0.14.5) gives a series its other names (a manga's Japanese one)
ALIASES = "aliases" in getattr(Hit, "__dataclass_fields__", {})
# Plugin API 1.11 (Fetchbox 0.20.9): a result's rating ("★ 8.4")
RATINGS = "rating" in getattr(Hit, "__dataclass_fields__", {})
# Plugin API 1.9 (Fetchbox 0.19.0): Explore's rows, genres and moods, and a wide picture
try:
    from fetchbox_plugin import Shelf, Shelves, Tile
except ImportError:  # pragma: no cover
    Shelf = Shelves = Tile = None  # type: ignore[assignment,misc]
BACKDROPS = "backdrop_url" in getattr(Hit, "__dataclass_fields__", {})
# Explore's genres (AniList's), and moods: genres in it and genres kept out
GENRES = ["Action", "Adventure", "Comedy", "Drama", "Fantasy", "Horror", "Mystery",
          "Psychological", "Romance", "Sci-Fi", "Slice of Life", "Sports", "Supernatural",
          "Thriller"]  # fmt: skip
MOODS: dict[str, tuple[list[str], list[str]]] = {
    "cozy": (["Slice of Life"], ["Horror", "Psychological", "Thriller", "Ecchi"]),
    "funny": (["Comedy"], ["Horror", "Psychological"]),
    "romantic": (["Romance"], ["Horror", "Ecchi"]),
    "thrilling": (["Thriller"], ["Comedy"]),
    "spooky": (["Horror", "Supernatural"], ["Comedy", "Romance"]),
    "mind_bending": (["Psychological", "Mystery"], ["Comedy"]),
    "epic": (["Adventure", "Fantasy"], ["Comedy", "Slice of Life", "Romance"]),
}
# A gentle genre's tile never pictures a manga also in one of these
TILE_CLASH: dict[str, list[str]] = {
    "Comedy": ["Horror", "Ecchi"], "Romance": ["Horror", "Ecchi"],
    "Slice of Life": ["Horror", "Ecchi", "Psychological"], "Sports": ["Ecchi"],
}  # fmt: skip
# AniList's relations that make a manga's series (in order), and those beside it (then
# readers' recommendations)
LINE = {"PREQUEL", "SEQUEL", "PARENT"}
SIDE = {"SPIN_OFF", "SIDE_STORY", "ALTERNATIVE"}
SERIES_WORDS = 3000  # a series' description kept (its page shows the first lines, More the rest)
ISSUE_WORDS = 2000  # an issue's
CREATORS = 3  # the people named under a series' name: those on most of its issues


# ComicVine's manga publishers (English and Japanese): their series are manga, said with
# them ("Manga" among its facts: Most downloaded's Manga list)
MANGA_PUBLISHERS = {
    "viz", "viz media", "kodansha", "kodansha comics", "kodansha usa", "yen press",
    "seven seas", "seven seas entertainment", "vertical", "vertical comics", "tokyopop",
    "dark horse manga", "square enix", "square enix manga", "j-novel club", "denpa",
    "shueisha", "shogakukan", "hakusensha", "akita shoten", "kadokawa", "futabasha",
    "houbunsha", "ichijinsha", "mag garden", "digital manga publishing", "one peace books",
    "ghost ship", "airship", "azuki", "inklore", "tokyopop manga",
    "carlsen manga", "egmont manga", "panini manga", "planet manga", "star comics", "j-pop",
    "ki-oon", "kana", "pika", "glénat manga", "kazé", "kaze", "tokyopop gmbh", "norma editorial",
}  # fmt: skip


def _key(name: str) -> str:
    return re.sub(r"[\W_]+", "", name.lower())


def _as_manga(h: Hit) -> Hit:
    """A ComicVine series that's manga, saying so ("Manga" among its facts)."""
    if "Manga" in (h.facts or []):
        return h
    facts = list(h.facts or [])
    return replace(h, facts=[*facts[:1], "Manga", *facts[1:]])


def _cover(m: dict[str, Any]) -> str | None:
    c = m.get("coverImage") or {}
    return c.get("extraLarge") or c.get("large")


def _manga_hit(m: dict[str, Any]) -> Hit:
    """An AniList manga as a search result (its banner, for Explore's, where there's one)."""
    more: dict[str, Any] = {}
    if NEW_API:
        more = {"byline": anilist.creators(m), "facts": anilist.facts(m)}
    if ALIASES:
        more["aliases"] = anilist.aliases(m)
    if BACKDROPS and m.get("bannerImage"):
        more["backdrop_url"] = m["bannerImage"]
    if RATINGS and isinstance(m.get("averageScore"), int | float):
        more["rating"] = round(m["averageScore"] / 10, 1)
    return Hit(
        ref=f"{anilist.PREFIX}-{m['id']}", name=anilist.name(m), year=anilist.year(m),
        overview=anilist.about(m, 400), poster_url=(m.get("coverImage") or {}).get("large"),
        **more,
    )  # fmt: skip


def _facts(v: dict[str, Any]) -> list[str]:
    """A series' publisher and how many issues it has; "Manga" when its publisher's is."""
    count = v.get("count_of_issues")
    publisher = (v.get("publisher") or {}).get("name")
    manga = "Manga" if str(publisher or "").strip().lower() in MANGA_PUBLISHERS else None
    return [x for x in (publisher, manga, f"{count} issues" if count else None) if x]


def _creators(v: dict[str, Any]) -> str:
    """Who made the series: the people on most of its issues (ComicVine counts them)."""
    people = [p for p in v.get("people") or [] if isinstance(p, dict) and p.get("name")]

    def issues(p: dict[str, Any]) -> int:
        try:
            return int(p.get("count") or 0)
        except (TypeError, ValueError):
            return 0

    people.sort(key=issues, reverse=True)
    return ", ".join(str(p["name"]) for p in people[:CREATORS])


# Fetchbox: the indexer categories searched for this kind (Newznab/Torznab: Books > Comics).
# Indexers that don't carry the category return nothing for it.
COMICS = (7030,)


class ComicsSettings(Settings):
    """Fetchbox: drawn as the plugin's settings form in Settings > Plugins. Each field's
    title is its label and help the hint under it; unknown fields are refused, and the
    plugin isn't started until every required field (here, the key) is set."""

    # A Secret is stored encrypted and never sent back to the browser; read it with .value
    comicvine_key: Secret = Field(
        title="ComicVine API key", help="Free: sign up at comicvine.gamespot.com/api"
    )

    async def test(self, ctx: Any) -> str:
        """Fetchbox: the Test button. Return what worked; raise to show what didn't."""
        return await ComicVine(ctx, self.comicvine_key.value).check()


def _number(v: Any) -> float | None:
    """An issue's number as a number ("61" -> 61.0, "1.5" -> 1.5), or None for one that
    isn't (it can still be wanted, just not searched for by number)."""
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None  # "½", "Alpha": not a number to search by


class Comics(MediaKind):
    """The media kind. The class attributes declare it; Fetchbox checks them when the
    class is defined (and `fetchbox plugin check` runs the same checks)."""

    # Fetchbox: the kind's id, permanent: it's stored with every comics title and file
    id = "comics"
    # Fetchbox: the Add page button and the Library tab
    name = "Comics"
    # Fetchbox: the words the UI uses for a title and its items ("series", "issue")
    levels = ("series", "issue")
    # Fetchbox: which downloaded files are this kind's (the rest of a torrent is ignored)
    file_types = frozenset({".cbz", ".cbr", ".cb7", ".pdf"})
    # Fetchbox: the qualities, best first. Each title chooses which it accepts and its
    # cutoff (the title page); a file below the cutoff is upgraded by a better release.
    # parse() reports a release's quality as one of these names.
    qualities = Qualities(["CBZ", "CB7", "CBR", "PDF"])
    # Fetchbox: where each file goes in the library folder; name_tokens() fills it in.
    # "{issue:03}" pads the number: Saga #061.
    naming = Naming(
        "{series} ({start_year})/{series} #{issue:03} ({year})",
        tokens={"series", "start_year", "issue", "year", "title", "publisher"},
    )
    # Fetchbox: `self.settings` holds the validated ComicsSettings before any method runs
    settings = ComicsSettings
    categories = COMICS

    def _cv(self, ctx: Any) -> ComicVine:
        return ComicVine(ctx, self.settings.comicvine_key.value)

    async def search(self, ctx: Any, text: str) -> list[Hit]:
        """Fetchbox: 1. the Add page. Series matching what someone typed. A Hit's `ref` is
        the plugin's own id for the series; Fetchbox gives it back to title(). ComicVine's,
        then AniList's manga (ComicVine lists few, under English names only): either
        answering is enough."""
        out: list[Hit] = []
        failed: Exception | None = None
        try:
            out = await self._cv_search(ctx, text)
        except Exception as exc:  # (AniList may still answer)
            failed = exc
        try:
            manga = await self._manga_search(ctx, text)
        except Exception:
            if failed is not None:
                raise failed from None
            manga = []
        # ComicVine's series AniList has as a manga (of that very name) are manga
        names = {_key(n) for h in manga for n in [h.name, *getattr(h, "aliases", [])]}
        if NEW_API:
            out = [_as_manga(h) if _key(h.name) in names else h for h in out]
        out += manga
        if failed is not None and not out:
            raise failed  # (ComicVine's problem, said plainly: AniList had nothing either)
        return out

    async def _manga_search(self, ctx: Any, text: str) -> list[Hit]:
        return [_manga_hit(m) for m in await AniList(ctx).search(text)]

    async def explore(self, ctx: Any) -> Any:
        """(API 1.9) Explore: the week's new issues (ComicVine), AniList's trending,
        popular and top rated manga and its popular manhwa; AniList's genres and moods, each
        tile with a picture of one of its manga."""
        al = AniList(ctx)

        async def safe(coro: Any) -> list[Any]:
            try:
                return list(await coro)
            except Exception:  # (one list not read: the others still are)
                return []

        new = await safe(self.popular(ctx, "week"))
        trending = await safe(al.browse("TRENDING_DESC"))
        popular = await safe(al.browse("POPULARITY_DESC"))
        top = await safe(al.browse("SCORE_DESC"))
        manhwa = await safe(al.browse("POPULARITY_DESC", country="KR"))
        pool = list({m["id"]: m for m in [*trending, *popular, *top, *manhwa]}.values())
        taken: set[str] = set()

        def picture(inc: list[str], exc: list[str]) -> str | None:
            fits = [m for m in pool if set(inc) & set(m.get("genres") or [])
                    and not set(exc) & set(m.get("genres") or [])]  # fmt: skip
            fits.sort(key=lambda m: len(m.get("genres") or []))  # (the fewest: the clearest)
            pics = [p for m in fits for p in (m.get("bannerImage"), _cover(m)) if p]
            pic = next((p for p in pics if p not in taken), None)
            if pic:
                taken.add(pic)
            return pic

        genres = [Tile(ref=f"genre:{g}", name=g, picture=p)
                  for g in GENRES if (p := picture([g], TILE_CLASH.get(g, [])))]  # fmt: skip
        moods = [Tile(ref=f"mood:{k}", mood=k, picture=p)
                 for k, (inc, exc) in MOODS.items() if (p := picture(inc, exc))]  # fmt: skip
        hits = [[_manga_hit(m) for m in x] for x in (trending, popular, top, manhwa)]
        return Shelves(
            hero=[h for m, h in zip(trending, hits[0], strict=True) if m.get("bannerImage")][:5],
            rows=[Shelf("New this week", new), Shelf("Trending manga", hits[0]),
                  Shelf("Popular manga", hits[1]), Shelf("Top rated manga", hits[2]),
                  Shelf("Popular manhwa", hits[3])],
            genres=genres, moods=moods, credit="From ComicVine and AniList",
        )  # fmt: skip

    async def _anilist_twin(self, ctx: Any, ref: str) -> str | None:
        """A ComicVine series' AniList ref: a manga AniList knows by the very same name."""
        if not self.settings.comicvine_key.value:
            return None
        try:
            name = str((await self._cv(ctx).volume(ref)).get("name") or "").strip()
            if not name:
                return None
            want = name.casefold()
            for m in await AniList(ctx).search(name):
                t = m.get("title") or {}
                names = [
                    t.get("english"),
                    t.get("romaji"),
                    t.get("native"),
                    *(m.get("synonyms") or []),
                ]
                if any(str(n or "").strip().casefold() == want for n in names) and m.get("id"):
                    return f"{anilist.PREFIX}-{m['id']}"
        except Exception:  # (either down: no row)
            return None
        return None

    async def related(self, ctx: Any, ref: str) -> list[Hit]:
        """(API 1.10) A manga's series on AniList: its prequels, itself, its sequels (in
        order of their start), its spin-offs and side stories, then manga its readers
        recommend. A ComicVine series (ComicVine doesn't link them): the same series on
        AniList, found by its name (a manga's; a Western comic's: none), without itself."""
        drop: int | None = None
        if not anilist.is_ref(ref):
            ref = await self._anilist_twin(ctx, ref) or ""
            if not ref:
                return []
            drop = int(ref.rsplit("-", 1)[-1])
        m, rel = await AniList(ctx).relations(ref)
        if not m.get("id"):
            return []
        line = [(anilist.year(n) or 9999, n) for kind, n in rel if kind in LINE]
        line.append((anilist.year(m) or 9999, m))
        line.sort(key=lambda x: x[0])
        side = [n for kind, n in rel if kind in SIDE]
        side += [n for kind, n in rel if kind == "RECOMMENDED"]
        if len(line) + len(side) < 2:
            return []
        seen: set[int] = {drop} if drop is not None else set()
        out = []
        for n in [*(n for _, n in line), *side]:
            if n["id"] not in seen:
                seen.add(n["id"])
                out.append(_manga_hit(n))
        return out

    async def browse(self, ctx: Any, ref: str, page: int = 1) -> list[Hit]:
        """(API 1.9) A genre's or mood's manga, the most popular first."""
        what, _, key = ref.partition(":")
        exc: list[str] = []
        if what == "genre" and key in GENRES:
            inc = [key]
        elif what == "mood" and key in MOODS:
            inc, exc = MOODS[key]
        else:
            return []
        got = await AniList(ctx).browse("POPULARITY_DESC", inc, exc or None, n=40, page=page)
        return [_manga_hit(m) for m in got]

    async def _cv_search(self, ctx: Any, text: str) -> list[Hit]:
        out = []
        for r in await self._cv(ctx).search(text):
            facts = _facts(r)
            about = _plain(r.get("deck") or r.get("description"), 400)
            more: dict[str, Any] = {"facts": facts} if NEW_API else {}
            if not NEW_API:  # (an older Fetchbox shows no facts: they stand in for the words)
                about = about or " · ".join(facts)
            out.append(Hit(
                ref=f"{VOLUME}-{r['id']}", name=str(r.get("name") or ""), year=_year(r.get("start_year")),  # noqa: E501
                overview=about, poster_url=(r.get("image") or {}).get("medium_url"), **more,
            ))  # fmt: skip
        return out

    # (API 1.5) the Add page's list beside Most downloaded: ComicVine has no popularity
    # (its site's Popular isn't in its API), so the week's new issues, by series
    popular_name = "New this week"
    popular_source = "ComicVine"
    popular_windows = False  # (the week's, whichever is asked)

    async def popular(self, ctx: Any, window: str) -> list[Hit]:
        """The series with an issue out in the last week (newest first), each once."""
        today = date.today()
        seen: dict[int, Hit] = {}
        for i in await self._cv(ctx).new_issues(today - timedelta(days=7), today):
            v = i["volume"]
            if v["id"] in seen:
                continue
            n = i.get("issue_number")
            out = _date(i.get("store_date"))
            facts = [x for x in (f"#{n}" if n else None,
                                 f"out {out:%b} {out.day}" if out else None) if x]  # fmt: skip
            seen[v["id"]] = Hit(
                ref=f"{VOLUME}-{v['id']}", name=str(v.get("name") or ""),
                overview=_plain(i.get("deck") or i.get("description"), 400),
                poster_url=(i.get("image") or {}).get("medium_url"),
                **({"facts": facts} if NEW_API else {}),
            )  # fmt: skip
        if NEW_API and seen:  # which of them are manga: their publishers, in one request
            with contextlib.suppress(Exception):
                by = await self._cv(ctx).publishers(list(seen))
                for vid, h in list(seen.items()):
                    if by.get(vid, "").strip().lower() in MANGA_PUBLISHERS:
                        seen[vid] = _as_manga(h)
        return list(seen.values())

    async def pictures(self, ctx: Any, ref: str) -> list[Any]:
        """(API 1.8) The Add dialog's slides: the series' newest issues' covers, from one
        request (title() would read every issue). AniList's manga: its cover alone."""
        if anilist.is_ref(ref) or Picture is None:
            return []
        got = await self._cv(ctx).covers(int(ref.rsplit("-", 1)[-1]))
        out = []
        for i in got:
            n = i.get("issue_number")
            out.append(Picture(str(i["image"]["medium_url"]), f"#{n}" if n else ""))
        return out

    async def _manga(self, ctx: Any, ref: str) -> TitleDetails:
        """A manga from AniList: its volumes are its issues (v01 is #1), once AniList has
        counted them (a finished manga's); a running one's aren't known yet."""
        m = await AniList(ctx).manga(ref)
        y = anilist.year(m)
        out = date(y, 1, 1) if y else None  # (out: each volume searched for)
        items = [Item(ref=f"v{n}", number=float(n), name=f"Volume {n}", released=out)
                 for n in range(1, int(m.get("volumes") or 0) + 1)]  # fmt: skip
        more: dict[str, Any] = {}
        if NEW_API:
            more = {"byline": anilist.creators(m), "facts": anilist.facts(m)}
        if ALIASES:
            more["aliases"] = anilist.aliases(m)
        return TitleDetails(
            ref=ref, name=anilist.name(m), year=y, overview=anilist.about(m, SERIES_WORDS),
            poster_url=(m.get("coverImage") or {}).get("large"), items=items,
            extra={"publisher": ""}, **more,
        )  # fmt: skip

    async def summary(self, ctx: Any, ref: str) -> TitleDetails:
        """(API 1.6) The series alone, from one request: its page opens with it, and its
        issues (title(): a request per 100 of them) fill in right after."""
        if anilist.is_ref(ref):
            return await self._manga(ctx, ref)
        v = await self._cv(ctx).volume(ref)
        more: dict[str, Any] = {"byline": _creators(v), "facts": _facts(v)} if NEW_API else {}
        return TitleDetails(
            ref=ref, name=str(v.get("name") or ""), year=_year(v.get("start_year")),
            overview=_plain(v.get("description"), SERIES_WORDS) or str(v.get("deck") or ""),
            poster_url=(v.get("image") or {}).get("medium_url"),
            extra={"publisher": (v.get("publisher") or {}).get("name")}, **more,
        )  # fmt: skip

    async def title(self, ctx: Any, ref: str) -> TitleDetails:
        """Fetchbox: 2. a series' details and issues, when it's added and on Refresh.
        Each Item becomes a wanted item; its `ref` (ComicVine's issue id) is how Fetchbox
        recognises the same issue on the next refresh (a new ref is a new issue, wanted as
        the title's monitor setting says), its `released` date puts it on the Calendar.
        `extra` is kept with the title for name_tokens() (the publisher)."""
        if anilist.is_ref(ref):
            return await self._manga(ctx, ref)
        cv = self._cv(ctx)
        v = await cv.volume(ref)
        items = []
        for i in await cv.issues(int(ref.rsplit("-", 1)[-1])):
            n = _number(i.get("issue_number"))
            # (API 1.5: an issue's summary and cover; an older Fetchbox has no such fields)
            words = {}
            if NEW_API:
                words = {"overview": _plain(i.get("description") or i.get("deck"), ISSUE_WORDS),
                         "poster_url": (i.get("image") or {}).get("medium_url")}  # fmt: skip
            items.append(Item(
                ref=str(i["id"]), number=n, name=i.get("name"),
                released=_date(i.get("store_date")) or _date(i.get("cover_date")), **words,
            ))  # fmt: skip
        items.sort(key=lambda it: (it.number is None, it.number or 0))
        # (API 1.5: its creators and facts, shown under its name)
        more: dict[str, Any] = {"byline": _creators(v), "facts": _facts(v)} if NEW_API else {}
        return TitleDetails(
            ref=ref, name=str(v.get("name") or ""), year=_year(v.get("start_year")),
            overview=_plain(v.get("description"), SERIES_WORDS) or str(v.get("deck") or ""),
            poster_url=(v.get("image") or {}).get("medium_url"),
            items=items, extra={"publisher": (v.get("publisher") or {}).get("name")}, **more,
        )  # fmt: skip

    def queries(self, title: TitleDetails, items: list[Item]) -> list[Query]:
        """Fetchbox: 3. what to ask the indexers for these wanted issues (the 6-hourly
        search, and Search missing on the title page). The default would be "Saga 61";
        comic releases write issue numbers with three digits: "Saga 061"."""
        out = []
        for i in items:
            n = i.number
            num = f"{int(n):03}" if n is not None and float(n).is_integer() else str(n or "")
            out.append(Query(f"{title.name} {num}".strip(), COMICS))
        return out

    def parse(self, release_name: str) -> Parsed | None:
        """Fetchbox: 4. what a release name says, for every result the indexers return
        (and every RSS release): the series, issue number(s), year, quality. None when it
        isn't a comic issue at all. Fetchbox then keeps the ones for this series (by name),
        for issues it wants, in a quality the title accepts. A parser that raises is
        treated as "not this kind's"."""
        return parse(release_name)

    def claims(self, release_name: str) -> bool:
        """(API 1.7) Fetchbox: a release in another kind's categories (Books') that's
        surely a comic: a manga's or comic's volume, its file type, a scan's "(Digital)".
        A newspaper's or a course's dated or numbered name isn't: it stays a book's."""
        return claims(release_name)

    # 5. pick() isn't here: Fetchbox's default (the issue numbers in the file names, among
    # file_types) matches a download's files to its issues.

    def name_tokens(self, title: TitleDetails, item: Item) -> dict[str, object]:
        """Fetchbox: 6. the values `naming`'s tokens stand for, for one issue's file, when
        a download is filed in the library."""
        n = item.number
        return {
            "series": title.name,
            "start_year": title.year,
            "issue": int(n) if n is not None and float(n).is_integer() else n,
            "year": item.released.year if item.released else title.year,
            "title": item.name or "",
            "publisher": title.extra.get("publisher") or "",
        }


class ComicsPlugin(Plugin):
    """Fetchbox: the plugin itself, named by pyproject.toml's "fetchbox.plugins" entry
    point. Settings > Plugins shows its name, description and permissions (in plain words)
    before it's turned on; `contributes` is what it adds."""

    # Fetchbox: permanent; its settings and stored data hang off it
    id = "comics"
    name = "Comics"
    description = "Comics from ComicVine and manga from AniList, filed as CBZ or CBR."
    # Fetchbox: its words in other languages (plugin API 1.4; English shows where missing)
    translations: ClassVar[dict[str, dict[str, str]]] = {
        "ja": {
            "Comics": "コミック",
            "series": "シリーズ",
            "issue": "号",
            "Comics from ComicVine and manga from AniList, filed as CBZ or CBR.": (
                "ComicVine のコミックと AniList のマンガを CBZ または CBR で保存します。"
            ),
            "ComicVine API key": "ComicVine の API キー",
            "Free: sign up at comicvine.gamespot.com/api": (
                "無料：comicvine.gamespot.com/api で登録してください"  # noqa: RUF001
            ),
            "{count} issues": "{count} 号",
            "ComicVine refused the API key": "ComicVine が API キーを拒否しました",
            "ComicVine's rate limit: try again in an hour": (
                "ComicVine の利用制限に達しました。1 時間後にもう一度お試しください"
            ),
            "The ComicVine key works": "ComicVine のキーは有効です",
            "New this week": "今週の新刊",
            "Trending manga": "トレンドのマンガ",
            "Popular manga": "人気のマンガ",
            "Top rated manga": "高評価のマンガ",
            "Popular manhwa": "人気のマンファ",
            "From ComicVine and AniList": "ComicVine と AniList より",
            "Action": "アクション",
            "Adventure": "アドベンチャー",
            "Comedy": "コメディ",
            "Drama": "ドラマ",
            "Fantasy": "ファンタジー",
            "Horror": "ホラー",
            "Mystery": "ミステリー",
            "Psychological": "サイコ",
            "Romance": "恋愛",
            "Sci-Fi": "SF",
            "Slice of Life": "日常",
            "Sports": "スポーツ",
            "Supernatural": "超常",
            "Thriller": "スリラー",
        },
        "ru": {
            "Comics": "Комиксы",
            "series": "серия",
            "issue": "выпуск",
            "Comics from ComicVine and manga from AniList, filed as CBZ or CBR.": (
                "Комиксы из ComicVine и манга из AniList в CBZ или CBR."
            ),
            "ComicVine API key": "API-ключ ComicVine",
            "Free: sign up at comicvine.gamespot.com/api": (
                "Бесплатно: зарегистрируйтесь на comicvine.gamespot.com/api"
            ),
            "{count} issues": "выпусков: {count}",
            "ComicVine refused the API key": "ComicVine отклонил API-ключ",
            "ComicVine's rate limit: try again in an hour": (
                "Лимит запросов ComicVine: попробуйте через час"
            ),
            "The ComicVine key works": "Ключ ComicVine работает",
            "New this week": "Новое на этой неделе",
            "Trending manga": "Манга в тренде",
            "Popular manga": "Популярная манга",
            "Top rated manga": "Манга с высшим рейтингом",  # noqa: RUF001
            "Popular manhwa": "Популярная манхва",
            "From ComicVine and AniList": "Из ComicVine и AniList",
            "Action": "Боевик",
            "Adventure": "Приключения",
            "Comedy": "Комедия",
            "Drama": "Драма",
            "Fantasy": "Фэнтези",
            "Horror": "Ужасы",
            "Mystery": "Детектив",
            "Psychological": "Психологическое",
            "Romance": "Романтика",
            "Sci-Fi": "Научная фантастика",
            "Slice of Life": "Повседневность",
            "Sports": "Спорт",
            "Supernatural": "Сверхъестественное",
            "Thriller": "Триллер",
        },
    }
    # Fetchbox: the plugin API it's written for; a Fetchbox without API 1 refuses it
    fetchbox_api = 1
    homepage = "https://github.com/getfetchbox/fetchbox/tree/main/plugins/fetchbox-comics"
    # Fetchbox: declared, shown when installing ("Uses the network"); `fetchbox plugin
    # check` compares them with what the code does
    permissions: ClassVar[set[Permission]] = {Permission.NETWORK}
    hosts: ClassVar[set[str]] = {"comicvine.gamespot.com", "graphql.anilist.co"}
    contributes: ClassVar[list[type[Any]]] = [Comics]
