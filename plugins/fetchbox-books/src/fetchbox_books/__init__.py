"""Books: a media kind for ebooks, with metadata from Open Library (no key needed).

On the Add page a book is found by its title or author (Open Library); it's downloaded from
your indexers' Books category and filed as "Frank Herbert/Dune (1965).epub" by default.
Each book is one title with one item (the book), like a movie.

How it plugs into Fetchbox (see the Comics plugin, which explains each step in detail):
search() finds books; title() gives the book (its author kept in ``extra``); queries() asks
the indexers for "Author Title" in the Books category; parse() reads release names (the
title part); name_tokens() fills in the file's place. Only the plugin API is used.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date
from typing import Any, ClassVar

from fetchbox_books.names import parse
from fetchbox_books.openlibrary import COVERS, OpenLibrary, _year
from fetchbox_plugin import (
    Hit,
    Item,
    MediaKind,
    Naming,
    Parsed,
    Permission,
    Plugin,
    Qualities,
    Query,
    TitleDetails,
)

try:  # plugin API 1.5 (Fetchbox 0.14.0): a title's other pictures; none before it
    from fetchbox_plugin import Picture
except ImportError:  # pragma: no cover
    Picture = None  # type: ignore[assignment,misc]
NEW_API = Picture is not None
try:  # plugin API 1.9 (Fetchbox 0.19.0): Explore's rows, genres and moods
    from fetchbox_plugin import Shelf, Shelves, Tile
except ImportError:  # pragma: no cover
    Shelf = Shelves = Tile = None  # type: ignore[assignment,misc]
SUBJECTS = 3  # a book's subjects shown under its name

# Explore's genres and moods: Open Library searches (its subjects), the most read lately first
GENRES: list[tuple[str, str]] = [
    ("Fantasy", 'subject:"fantasy fiction"'), ("Science fiction", 'subject:"science fiction"'),
    ("Mystery", 'subject:"detective and mystery stories"'), ("Thrillers", "subject:thrillers"),
    ("Romance", 'subject:"love stories"'), ("Horror", 'subject:"horror tales"'),
    ("Historical fiction", 'subject:"historical fiction"'),
    ("Young adult", 'subject:"young adult fiction"'),
    ("Classics", 'subject:"classic literature"'), ("Biography", "subject:biography"),
    ("History", "subject:history"), ("Self-help", 'subject:"self-help techniques"'),
]  # fmt: skip
MOODS: list[tuple[str, str]] = [
    ("cozy", 'subject:"cozy mystery"'), ("funny", "subject:humor"),
    ("romantic", 'subject:"romance fiction"'), ("thrilling", 'subject:"suspense fiction"'),
    ("spooky", 'subject:"ghost stories"'), ("mind_bending", 'subject:"psychological fiction"'),
    ("epic", 'subject:"epic fantasy"'), ("true_stories", 'subject:"true crime"'),
]  # fmt: skip
TILE_READS = 4  # searches at a time, for the tiles' pictures

# Fetchbox: the indexer categories searched (Newznab/Torznab: Books > EBook, and Books)
EBOOKS = (7020, 7000)


def _hit(d: dict[str, Any]) -> Hit:
    """An Open Library work (a search's, trending's) as a search result."""
    authors = ", ".join((d.get("author_name") or [])[:2])
    first = d.get("first_sentence")
    first = str((first[0] if isinstance(first, list) and first else first) or "")
    if NEW_API:  # (API 1.5: the author and facts beside it, its first sentence as words)
        editions, pages = d.get("edition_count"), d.get("number_of_pages_median")
        more: dict[str, Any] = {"byline": authors, "facts": [x for x in (
            f"{editions} editions" if editions else None,
            f"{pages} pages" if pages else None) if x]}  # fmt: skip
        about = first
    else:
        more, about = {}, f"by {authors}" if authors else ""
    return Hit(
        ref=str(d.get("key") or "").rsplit("/", 1)[-1], name=str(d.get("title") or ""),
        year=d.get("first_publish_year"), overview=about,
        poster_url=COVERS.format(d["cover_i"]) if d.get("cover_i") else None, **more,
    )  # fmt: skip


class Books(MediaKind):
    id = "books"
    name = "Books"
    levels = ("book", "book")
    file_types = frozenset({".epub", ".azw3", ".azw", ".mobi", ".pdf"})
    qualities = Qualities(["EPUB", "AZW3", "MOBI", "PDF"])
    naming = Naming("{author}/{title} ({year})", tokens={"author", "title", "year"})
    categories = EBOOKS

    def _ol(self, ctx: Any) -> OpenLibrary:
        return OpenLibrary(ctx)

    async def search(self, ctx: Any, text: str) -> list[Hit]:
        """Books matching a title or an author; each shows its author and first year."""
        return [_hit(d) for d in await self._ol(ctx).search(text)]

    # (API 1.5) the Add page's list beside Most downloaded: Open Library's trending books
    popular_name = "Popular"
    popular_source = "Open Library"

    async def popular(self, ctx: Any, window: str) -> list[Hit]:
        """What people are reading on Open Library, today or this week."""
        return [
            _hit(d) for d in await self._ol(ctx).trending("daily" if window == "day" else "weekly")
        ]

    async def related(self, ctx: Any, ref: str) -> list[Hit]:
        """(API 1.10) Books like this one: its author's others (the most read first), then
        books on its subjects (Open Library's)."""
        return [_hit(d) for d in await self._ol(ctx).related(ref)]

    async def explore(self, ctx: Any) -> Any:
        """(API 1.9) Explore: Open Library's trending books (today, this week, this month,
        this year), new lately; its subjects as genres and moods, each tile with the
        cover of its most read book."""
        ol = self._ol(ctx)
        year = date.today().year

        async def safe(coro: Any) -> list[dict[str, Any]]:
            try:
                return list(await coro)
            except Exception:  # (one list not read: the others still are)
                return []

        day, week, month, ever, new = await asyncio.gather(
            safe(ol.trending("daily")), safe(ol.trending("weekly")), safe(ol.trending("monthly")),
            safe(ol.trending("yearly")),
            safe(ol.subject(f"first_publish_year:[{year - 1} TO {year}]")),
        )  # fmt: skip
        gate = asyncio.Semaphore(TILE_READS)

        async def cover(query: str) -> str | None:
            async with gate:
                got = await safe(ol.subject(query, limit=6))
            return next((_hit(d).poster_url for d in got if d.get("cover_i")), None)

        pics = await asyncio.gather(*(cover(q) for _, q in [*GENRES, *MOODS]))
        genre_pics, mood_pics = pics[: len(GENRES)], pics[len(GENRES) :]
        hits = [[_hit(d) for d in x] for x in (day, week, month, new, ever)]
        return Shelves(
            # (the banner's covers: Open Library's large ones)
            hero=[replace(h, poster_url=str(h.poster_url).replace("-M.jpg", "-L.jpg"))
                  for h in hits[1] if h.poster_url][:5],
            rows=[Shelf("Trending today", hits[0]), Shelf("Trending this week", hits[1]),
                  Shelf("Popular this month", hits[2]), Shelf("New releases", hits[3]),
                  Shelf("Popular this year", hits[4])],
            genres=[Tile(ref=f"genre:{n}", name=name, picture=p)
                    for n, ((name, _), p) in enumerate(zip(GENRES, genre_pics, strict=True)) if p],
            moods=[Tile(ref=f"mood:{m}", mood=m, picture=p)
                   for (m, _), p in zip(MOODS, mood_pics, strict=True) if p],
            credit="From Open Library",
        )  # fmt: skip

    async def browse(self, ctx: Any, ref: str, page: int = 1) -> list[Hit]:
        """(API 1.9) A genre's or mood's books, the most read lately first."""
        what, _, key = ref.partition(":")
        query = None
        if what == "genre" and key.isdigit() and int(key) < len(GENRES):
            query = GENRES[int(key)][1]
        elif what == "mood":
            query = dict(MOODS).get(key)
        if query is None:
            return []
        return [_hit(d) for d in await self._ol(ctx).subject(query, page=page)]

    async def title(self, ctx: Any, ref: str) -> TitleDetails:
        w = await self._ol(ctx).work(ref)
        desc = w.get("description")
        overview = desc.get("value", "") if isinstance(desc, dict) else str(desc or "")
        year = _year(w.get("first_publish_date"))
        covers = [c for c in w.get("covers") or [] if isinstance(c, int) and c > 0]
        name = str(w.get("title") or "")
        return TitleDetails(
            ref=ref, name=name, year=year, overview=overview[:2000],
            poster_url=COVERS.format(covers[0]) if covers else None,
            items=[Item(ref=ref, number=1.0, name=name,
                        released=date(year, 1, 1) if year else None)],
            extra={"author": w.get("_author") or ""},
            # (API 1.5: its author and subjects under its name, its other covers to choose
            # from; an older Fetchbox has no such fields)
            **({"pictures": [Picture(COVERS.format(c), "Open Library") for c in covers[1:24]],
                "byline": w.get("_author") or "",
                "facts": [str(x) for x in (w.get("subjects") or [])[:SUBJECTS]]}
               if NEW_API else {}),
        )  # fmt: skip

    def queries(self, title: TitleDetails, items: list[Item]) -> list[Query]:
        author = str(title.extra.get("author") or "")
        return [Query(f"{author} {title.name}".strip(), EBOOKS)]

    def parse(self, release_name: str) -> Parsed | None:
        return parse(release_name)

    def name_tokens(self, title: TitleDetails, item: Item) -> dict[str, object]:
        return {"author": title.extra.get("author") or "Unknown author", "title": title.name,
                "year": title.year or ""}  # fmt: skip


class BooksPlugin(Plugin):
    id = "books"
    name = "Books"
    description = "Ebooks found on Open Library, filed as EPUB, AZW3, MOBI or PDF."
    # Fetchbox: its words in other languages (plugin API 1.4; English shows where missing)
    translations: ClassVar[dict[str, dict[str, str]]] = {
        "ja": {
            "Books": "本",
            "book": "本",
            "Ebooks found on Open Library, filed as EPUB, AZW3, MOBI or PDF.": (
                "Open Library で見つけた電子書籍を EPUB、AZW3、MOBI、PDF で保存します。"
            ),
            "by {authors}": "著者：{authors}",  # noqa: RUF001
            "Unknown author": "著者不明",
            "Open Library doesn't have that book": "Open Library にその本はありません",
            "Open Library works": "Open Library に接続できます",
            "Trending today": "今日のトレンド",
            "Trending this week": "今週のトレンド",
            "Popular this month": "今月の人気",
            "New releases": "新刊",
            "Popular this year": "今年の人気",
            "From Open Library": "Open Library より",
            "Fantasy": "ファンタジー",
            "Science fiction": "SF",
            "Mystery": "ミステリー",
            "Thrillers": "スリラー",
            "Romance": "ロマンス",
            "Horror": "ホラー",
            "Historical fiction": "歴史小説",
            "Young adult": "ヤングアダルト",
            "Classics": "古典",
            "Biography": "伝記",
            "History": "歴史",
            "Self-help": "自己啓発",
        },
        "ru": {
            "Books": "Книги",
            "book": "книга",
            "Ebooks found on Open Library, filed as EPUB, AZW3, MOBI or PDF.": (
                "Электронные книги из Open Library в EPUB, AZW3, MOBI или PDF."
            ),
            "by {authors}": "автор: {authors}",
            "Unknown author": "Автор неизвестен",
            "Open Library doesn't have that book": "В Open Library нет этой книги",  # noqa: RUF001
            "Open Library works": "Open Library работает",
            "Trending today": "Популярно сегодня",
            "Trending this week": "Популярно на этой неделе",
            "Popular this month": "Популярно в этом месяце",
            "New releases": "Новинки",
            "Popular this year": "Популярно в этом году",
            "From Open Library": "Из Open Library",
            "Fantasy": "Фэнтези",
            "Science fiction": "Научная фантастика",
            "Mystery": "Детективы",
            "Thrillers": "Триллеры",
            "Romance": "Любовные романы",
            "Horror": "Ужасы",
            "Historical fiction": "Исторические романы",
            "Young adult": "Для подростков",
            "Classics": "Классика",
            "Biography": "Биографии",
            "History": "История",
            "Self-help": "Саморазвитие",
        },
    }
    fetchbox_api = 1
    homepage = "https://github.com/getfetchbox/fetchbox/tree/main/plugins/fetchbox-books"
    permissions: ClassVar[set[Permission]] = {Permission.NETWORK}
    hosts: ClassVar[set[str]] = {"openlibrary.org"}
    contributes: ClassVar[list[type[Any]]] = [Books]
