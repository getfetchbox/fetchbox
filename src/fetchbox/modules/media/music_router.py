"""Music API: find and add artists, their albums with tracks, and album editions.

Artists are titles (kind ``music``): listing, monitoring, deleting and history use the
same /titles and /wanted endpoints as movies and series. Each album is one wanted item.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, Field

from fetchbox.core.db import utcnow
from fetchbox.core.errors import ProblemError
from fetchbox.core.errors import problem_responses as pr
from fetchbox.modules.auth.deps import CurrentPrincipal, authenticated, require
from fetchbox.modules.media.adding import BACKGROUND, NAME, QUEUED_RESPONSE, queued
from fetchbox.modules.media.covers import MBID, SIZES, image_type
from fetchbox.modules.media.keeping import TitleKeepIn
from fetchbox.modules.media.music import MusicService
from fetchbox.modules.media.router import (
    AboutText,
    TitleOut,
    WantedOut,
    _folder,
    _one,
    _user,
    about_out,
    own_folder,
)
from fetchbox.modules.media.state import TitleState, item_state
from fetchbox.modules.releases.rules import default_profile_id
from fetchbox.providers.metadata import MetadataError
from fetchbox.providers.metadata.musicbrainz import BandPerson, MusicBrainzError

router = APIRouter(tags=["music"])
_read = [Depends(require("media:read"))]
_write = [Depends(require("media:write"))]

AlbumKind = Literal["album", "ep", "single", "live", "compilation", "other"]


def _music(request: Request) -> MusicService:
    svc: MusicService = request.app.state.music
    return svc


class ArtistHit(BaseModel):
    mbid: str
    name: str
    sort_name: str
    type: str | None = Field(description="Person, Group, Orchestra, ...")
    country: str | None
    disambiguation: str = Field(description='What tells same-named artists apart: "UK band"')
    begin_year: int | None
    in_library: str | None = Field(description="The title id, when already added")


@router.get("/music/search", response_model=list[ArtistHit], dependencies=_read, responses=pr(409))
async def search_artists(
    request: Request, q: str = Query(min_length=1, max_length=200)
) -> list[ArtistHit]:
    """Find an artist on MusicBrainz."""
    music = _music(request)
    have = {t.mbid: t.id for t in await music.artists()}
    return [
        ArtistHit(
            mbid=a.id,
            name=a.name,
            sort_name=a.sort_name,
            type=a.type,
            country=a.country,
            disambiguation=a.disambiguation,
            begin_year=a.begin_year,
            in_library=have.get(a.id),
        )
        for a in await music.search(q)
    ]


class BandPersonOut(BaseModel):
    mbid: str
    name: str
    current: bool = Field(description="Still in it (or MusicBrainz doesn't say they left)")
    begin_year: int | None = None
    end_year: int | None = Field(None, description="Left: when, where known")
    in_library: str | None = Field(None, description="Their title, when they're in Music")
    self: bool = Field(False, description="solo: the artist whose page it is")


class MembersOut(BaseModel):
    kind: Literal["members", "solo", "groups", ""] = Field(
        description="members: a band's; solo: a solo artist (themselves first, then the "
        "bands they're in); groups: the bands another kind of artist is in; empty: none known"
    )
    people: list[BandPersonOut] = Field(
        description="solo: the artist themselves first (``self``); then still in it, then "
        "those who left, the earliest to join first"
    )


MAX_BAND_PEOPLE = 40


@router.get("/music/members", response_model=MembersOut, dependencies=_read)
async def band_members(
    request: Request,
    artist: str = Query(pattern=MBID.pattern, description="MusicBrainz artist id"),
) -> MembersOut:
    """A band's members, or the bands a solo artist is in, as MusicBrainz lists them (by
    id: the same request as their links, kept a day). Neither known, or MusicBrainz not
    answering: none (the page shows no row)."""
    music = _music(request)
    try:
        links = await music.links(artist)
    except (MusicBrainzError, MetadataError):
        return MembersOut(kind="", people=[])
    have = {t.mbid: t.id for t in await music.artists()}

    def out(p: BandPerson) -> BandPersonOut:
        return BandPersonOut(mbid=p.mbid, name=p.name, current=p.current,
                             begin_year=p.begin_year, end_year=p.end_year,
                             in_library=have.get(p.mbid))  # fmt: skip

    if links.members:
        return MembersOut(kind="members", people=[out(p) for p in links.members[:MAX_BAND_PEOPLE]])
    if links.type == "Person" and links.name:  # (a solo artist: their own face, even alone)
        me = BandPersonOut(mbid=artist, name=links.name, current=True,
                           in_library=have.get(artist), self=True)  # fmt: skip
        groups = [out(p) for p in links.groups[: MAX_BAND_PEOPLE - 1]]
        return MembersOut(kind="solo", people=[me, *groups])
    if links.groups:
        return MembersOut(kind="groups", people=[out(p) for p in links.groups[:MAX_BAND_PEOPLE]])
    return MembersOut(kind="", people=[])


class AboutOut(BaseModel):
    artist: dict[str, AboutText] = Field(description="The artist's, by language")
    album: dict[str, AboutText] = Field(description="The album's, by language")
    photo: str | None = Field(
        description="The artist's photo: only from what MusicBrainz links "
        "to them (their Deezer artist, else Wikimedia Commons')"
    )


@router.get("/music/about", response_model=AboutOut, dependencies=_read, responses=pr(409))
async def music_about(
    request: Request,
    artist: str | None = Query(default=None, min_length=36, max_length=36,
                               description="MusicBrainz artist id"),
    album: str | None = Query(default=None, min_length=36, max_length=36,
                              description="MusicBrainz release group id"),
) -> AboutOut:  # fmt: skip
    """What Wikipedia says about an artist and an album, by language (Add's dialog: one not
    in the library yet)."""
    try:
        got = await _music(request).about(artist, album)
    except (MusicBrainzError, MetadataError) as exc:
        raise ProblemError(409, "Conflict", exc.message) from None
    return AboutOut(artist=about_out(got["artist"]), album=about_out(got["album"]),
                    photo=got["photo"])  # fmt: skip


class PhotoOut(BaseModel):
    photo: str | None = Field(description="None: MusicBrainz links them to no photo")


@router.get("/music/artist-photo", response_model=PhotoOut, dependencies=_read)
async def artist_photo(
    request: Request,
    artist: str = Query(min_length=36, max_length=36, description="MusicBrainz artist id"),
    big: bool = Query(False, description="Large (Add's dialog); else small (a list's)"),
) -> PhotoOut:
    """An artist's photo, for a search's list of artists: only from what MusicBrainz links
    to them (their Deezer artist, else their picture on Wikimedia Commons), so never a
    namesake's. Kept a day. None when there's none, or MusicBrainz can't be reached."""
    try:
        return PhotoOut(photo=await _music(request).photo(artist, big=big))
    except (MusicBrainzError, MetadataError):
        return PhotoOut(photo=None)


class PhotosOut(BaseModel):
    photos: dict[str, str] = Field(
        description="MusicBrainz artist id -> photo; one left out: ask /music/artist-photo"
    )


@router.get("/music/artist-photos", response_model=PhotosOut, dependencies=_read,
            responses=pr(422))  # fmt: skip
async def artist_photos(
    request: Request,
    q: str = Query(min_length=1, max_length=200, description="The words searched for"),
    artists: str = Query(max_length=25 * 37, description="MusicBrainz artist ids, comma-separated"),
    big: bool = False,
) -> PhotosOut:
    """A search's artists' photos at once (a second or so: one MusicBrainz request for
    them all): Deezer's artists for the same words, each one's photo given to the
    MusicBrainz artist MusicBrainz links it to (never one by name). The ones not found
    here: /music/artist-photo, one at a time."""
    ids = [a.strip() for a in artists.split(",") if a.strip()]
    if len(ids) > 25 or any(len(a) != 36 for a in ids):
        raise ProblemError(422, "Validation Failed", "up to 25 MusicBrainz artist ids")
    try:
        return PhotosOut(photos=await _music(request).photos(q, ids, big=big))
    except (MusicBrainzError, MetadataError):
        return PhotosOut(photos={})


class AlbumArtOut(BaseModel):
    cover: str | None = None
    disc: str | None = Field(None, description="The disc itself, cut out (a transparent PNG)")


class ArtOut(BaseModel):
    on: bool = Field(description="fanart.tv is asked: the user's personal key is set (and "
                     "this copy carries Fetchbox's project key)")  # fmt: skip
    background: str | None = Field(None, description="A wide picture (1920x1080)")
    backgrounds: list[str] = Field(default_factory=list, description="All of them, best first")
    photo: str | None = None
    albums: dict[str, AlbumArtOut] = Field(
        default_factory=dict, description="MusicBrainz release group id -> its artwork"
    )


@router.get("/music/art", response_model=ArtOut, dependencies=_read)
async def artist_art(
    request: Request,
    artist: str = Query(min_length=36, max_length=36, description="MusicBrainz artist id"),
) -> ArtOut:
    """fanart.tv's artwork for an artist, by their MusicBrainz id (never by name): wide
    backgrounds, a photo, their albums' disc images. Only with the user's own fanart.tv
    personal key (Settings > Posters & info), else `on` false and nothing; nothing too when
    fanart.tv has none or can't be reached. It adds to the pictures from elsewhere."""
    art = await _music(request).art(artist)
    if art is None:
        return ArtOut(on=False)
    return ArtOut(
        on=True, background=art.backgrounds[0] if art.backgrounds else None,
        backgrounds=art.backgrounds[:12], photo=art.photos[0] if art.photos else None,
        albums={rg: AlbumArtOut(cover=a.cover, disc=a.disc) for rg, a in art.albums.items()},
    )  # fmt: skip


class BackgroundsOut(BaseModel):
    backgrounds: dict[str, str] = Field(
        description='"mb:<MusicBrainz id>" or "dz:<Deezer id>" -> a wide picture'
    )


@router.get("/music/backgrounds", response_model=BackgroundsOut, dependencies=_read,
            responses=pr(422))  # fmt: skip
async def artist_backgrounds(
    request: Request,
    artists: str = Query("", max_length=10 * 37, description="MusicBrainz ids, comma-separated"),
    deezer: str = Query("", max_length=10 * 13, description="Deezer artist ids, comma-separated"),
) -> BackgroundsOut:
    """Explore's banner: fanart.tv's wide picture for each of its artists (up to 10), by
    MusicBrainz id, or a Deezer artist's through the MusicBrainz artist MusicBrainz links it
    to. Only the ones found; nothing without the user's fanart.tv personal key."""
    mbids = [a.strip() for a in artists.split(",") if a.strip()]
    dz = [d.strip() for d in deezer.split(",") if d.strip()]
    if (
        len(mbids) > 10
        or len(dz) > 10
        or any(len(a) != 36 for a in mbids)
        or not all(d.isdigit() for d in dz)
    ):
        raise ProblemError(422, "Validation Failed", "up to 10 MusicBrainz and 10 Deezer ids")
    return BackgroundsOut(
        backgrounds=await _music(request).backgrounds(mbids, [int(d) for d in dz])
    )


class FanartOut(BaseModel):
    built_in: bool = Field(description="This copy carries Fetchbox's fanart.tv project key "
                           "(a release does; one run from the source code doesn't)")  # fmt: skip
    on: bool = Field(description="And the user's personal key is set: fanart.tv is asked")


@router.get("/music/fanart", response_model=FanartOut, dependencies=_read)
async def fanart_status(request: Request) -> FanartOut:
    """Whether fanart.tv's music artwork can be had here (Settings > Posters & info)."""
    from fetchbox.built_in import fanart_project_key

    return FanartOut(built_in=fanart_project_key() is not None,
                     on=_music(request).fanart_keys() is not None)  # fmt: skip


class ArtistIn(BaseModel):
    mbid: str = Field(min_length=36, max_length=36, description="MusicBrainz artist id")
    profile_id: str | None = Field(
        default=None, description="Empty: the default quality in Settings > Download rules"
    )
    monitor_mode: Literal["all", "future", "latest", "none"] = Field(
        default="all",
        description="all; future: released after adding; latest: the newest and future ones",
    )
    album_kinds: list[AlbumKind] | None = Field(
        default=None,
        description="Which kinds are wanted; empty: the Download rules' (studio albums at first)",
    )
    search: bool | None = Field(
        default=None, description="Search for wanted albums now; empty: the Download rules'"
    )
    folder: str | None = Field(
        default=None,
        max_length=4000,
        description="Its own library folder. Empty, or the default folder for its kind: "
        "the one set in Settings (and it follows that). An existing folder is reused; "
        "another path becomes a new library folder",
    )
    title_folder: str | None = Field(
        default=None,
        max_length=255,
        description="Its own folder inside the library folder (an existing one: new files "
        "join it). Empty: the naming decides, when the first file is filed",
    )
    keep: TitleKeepIn | None = Field(
        default=None, description="How long it's kept: for good (empty), until it's watched "
        "(movies and shows), or for some days"
    )  # fmt: skip


@router.post(
    "/music/artists",
    status_code=201,
    response_model=TitleOut,
    dependencies=_write,
    responses={**pr(409, 422), **QUEUED_RESPONSE},
)
async def add_artist(
    body: ArtistIn, request: Request, response: Response, p: CurrentPrincipal,
    background: bool = BACKGROUND, name: str | None = NAME,
) -> Any:  # fmt: skip
    """Add an artist with all their albums; the chosen kinds are wanted per the mode."""
    music = _music(request)
    cfg = request.app.state.config.current
    rules = cfg.rules.music  # Settings > Download rules fills in what wasn't given
    profile_id = body.profile_id or await default_profile_id(
        request.app.state.profiles, cfg.rules, "music"
    )
    if profile_id is None:
        raise ProblemError(422, "Validation Failed", "no quality profile for music")
    search = rules.search_on_add if body.search is None else body.search
    later = None if search else utcnow() + timedelta(hours=cfg.search.missing_every_hours)
    if background:
        args: dict[str, Any] = {
            "mbid": body.mbid, "profile_id": profile_id, "monitor_mode": body.monitor_mode,
            "album_kinds": list(body.album_kinds if body.album_kinds is not None
                                else rules.album_kinds),
            "search_after": later.isoformat() if later else None,
            "title_folder": own_folder(body.title_folder),
        }  # fmt: skip
        if body.keep is not None:
            args["keep"] = body.keep.model_dump()
        adds = request.app.state.adds
        await adds.check("artist", args)
        resolve = _folder(request, "music", body.folder, p)
        args["destination_id"] = await resolve() if resolve else None
        return queued(await adds.queue("artist", args, name=name or body.mbid, actor=p.actor(),
                                       user=_user(p)))  # fmt: skip
    t = await music.add_artist(
        body.mbid,
        profile_id=profile_id,
        monitor_mode=body.monitor_mode,
        album_kinds=list(body.album_kinds if body.album_kinds is not None else rules.album_kinds),
        actor=p.actor(),
        search_after=later,
        folder=_folder(request, "music", body.folder, p),
        title_folder=own_folder(body.title_folder),
    )
    response.status_code = 201
    return await _one(request.app.state.media, t, response)


class TrackOut(BaseModel):
    id: str
    disc: int
    number: int
    name: str
    length_ms: int | None
    recording: str | None = Field(default=None, description="Its MusicBrainz recording")
    here: bool = Field(default=False, description="It has a file in the library")


class AlbumOut(BaseModel):
    id: str
    state: TitleState | None = Field(
        default=None, description="Have it, Downloading, Looking for it, Not out yet, ..."
    )
    mbid: str
    name: str
    kind: AlbumKind
    secondary_types: list[str]
    release_date: date | None
    cover_url: str | None
    edition_mbid: str | None = Field(description="The edition whose track list is wanted")
    editions: int = Field(description="How many editions MusicBrainz knows (0: not looked up)")
    wanted: WantedOut
    tracks: list[TrackOut]
    songs: list[str] | None = Field(
        default=None, description="Only these songs of it are wanted (added on their own)"
    )
    song_ids: list[str] | None = Field(
        default=None, description="Those songs' MusicBrainz recordings, in the same order"
    )
    about: dict[str, AboutText] = Field(
        default={}, description="What Wikipedia says about it, by language; empty where none"
    )


@router.get(
    "/titles/{title_id}/albums",
    response_model=list[AlbumOut],
    dependencies=_read,
    responses=pr(404),
)
async def list_albums(title_id: str, request: Request) -> list[AlbumOut]:
    """An artist's albums, newest first, each with its wanted item and tracks."""
    here = await request.app.state.library.tracks_here(title_id)
    auto = request.app.state.media.automatic()
    return [
        AlbumOut(
            id=a.id,
            mbid=a.mbid,
            name=a.name,
            kind=a.kind,
            secondary_types=a.secondary_types or [],
            release_date=a.release_date,
            cover_url=(a.meta or {}).get("cover"),
            edition_mbid=a.edition_mbid,
            editions=len((a.meta or {}).get("editions") or []),
            wanted=WantedOut.model_validate(w),
            state=item_state(w, a.release_date, auto),
            tracks=[
                TrackOut(
                    id=t.id,
                    disc=t.disc,
                    number=t.number,
                    name=t.name,
                    length_ms=t.length_ms,
                    recording=t.recording_mbid,
                    here=t.id in here,
                )
                for t in tracks
            ],
            songs=[str(x.get("title") or "") for x in a.songs] if a.songs else None,
            song_ids=[str(x.get("recording") or "") for x in a.songs] if a.songs else None,
            about=about_out((a.meta or {}).get("about")),
        )
        for a, w, tracks in await _music(request).albums(title_id)
    ]


class EditionOut(BaseModel):
    mbid: str
    title: str
    date: date | None
    country: str | None
    formats: list[str]
    tracks: int
    length_ms: int


@router.get(
    "/albums/{album_id}/editions",
    response_model=list[EditionOut],
    dependencies=_read,
    responses=pr(404, 409),
)
async def list_editions(album_id: str, request: Request) -> list[EditionOut]:
    """The album's official editions (asks MusicBrainz)."""
    return [
        EditionOut(
            mbid=e.id,
            title=e.title,
            date=e.date,
            country=e.country,
            formats=e.formats,
            tracks=e.track_count,
            length_ms=e.length_ms,
        )
        for e in await _music(request).editions(album_id)
    ]


class EditionIn(BaseModel):
    edition_mbid: str = Field(min_length=36, max_length=36)


@router.put(
    "/albums/{album_id}/edition", status_code=204, dependencies=_write,
    responses={**pr(404, 422), **QUEUED_RESPONSE},
)  # fmt: skip
async def choose_edition(
    album_id: str, body: EditionIn, request: Request, p: CurrentPrincipal,
    background: bool = BACKGROUND,
) -> Response:  # fmt: skip
    """Want this edition's track list (e.g. the deluxe one); ``background``: its track list
    fetched as a job (202)."""
    if background:
        album = await _music(request)._album(album_id)  # (404 now)
        return queued(await request.app.state.adds.queue(
            "edition", {"album_id": album_id, "edition_mbid": body.edition_mbid},
            name=album.name, actor=p.actor(), user=_user(p)))  # fmt: skip
    await _music(request).choose_edition(album_id, body.edition_mbid)
    return Response(status_code=204)


# ---- songs and albums on their own ----------------------------------------------------------


class SongHit(BaseModel):
    title: str
    artist: str
    album: str = Field(description="An album it's on (Deezer's), to tell versions apart")
    isrc: str | None = Field(description="The recording's code: which recording it is")
    cover: str | None
    seconds: int | None


class RecordHit(BaseModel):
    title: str
    artist: str
    kind: str = Field(description="album, ep, single or compile (Deezer's word)")
    tracks: int | None
    cover: str | None


class ArtistFound(ArtistHit):
    picture: str | None = Field(
        description="The artist's photo: only the Deezer artist MusicBrainz links to them "
        "(never a photo found by name); empty when none is linked"
    )


class MusicFound(BaseModel):
    songs: list[SongHit]
    albums: list[RecordHit]
    artists: list[ArtistFound]
    first: Literal["songs", "albums", "artists"] = Field(
        description="Which group answers the search best (shown first)"
    )
    problem: str | None = Field(description="A source that didn't answer (the rest still did)")
    photos: bool = Field(
        True,
        description="Whether the artists' photos were looked for (their picture); false "
        "when that couldn't be asked, so /music/artist-photos may be",
    )


@router.get(
    "/covers/{album}/{size}",
    dependencies=[Depends(authenticated())],  # (anyone signed in: Discover shows them too)
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}, **pr(404)},
)
async def album_cover(
    request: Request,
    album: str = Path(pattern=MBID.pattern, description="MusicBrainz release group id"),
    size: int = Path(description="Its width, in pixels: 250, 500 or 1200"),
) -> Response:
    """An album's front cover (the Cover Art Archive's), kept by Fetchbox once fetched, so
    it comes at once after (and the browser keeps it). 404: the archive has none (or
    can't be reached now)."""
    if size not in SIZES:
        raise ProblemError(422, "Unprocessable Entity", "size: 250, 500 or 1200", slug="invalid")
    path = await request.app.state.covers.get(album, size)
    if path is None:
        raise ProblemError(404, "Not Found", "No cover for this album", slug="not-found")
    body = await asyncio.to_thread(path.read_bytes)
    return Response(body, media_type=image_type(body[:16]) or "image/jpeg",
                    headers={"Cache-Control": "private, max-age=2592000"})  # fmt: skip


class YouTubeOut(BaseModel):
    video: str | None = Field(
        None, description="what=video: a YouTube video id (the best-known song's) to play"
    )
    page: str | None = Field(None, description="what=page: its YouTube page, where it's known")
    search: str = Field(description="A YouTube search for it (the link when there's no page)")
    later: bool = Field(
        False, description="It couldn't be looked up now (try again later): nothing kept"
    )


@router.get(
    "/music/youtube",
    response_model=YouTubeOut,
    dependencies=[Depends(authenticated())],  # (anyone signed in: Discover previews them too)
)
async def music_youtube(
    request: Request,
    what: Literal["video", "page"] = Query(
        "video", description="video: what a card plays; page: the link on its dialog and page"
    ),
    artist: str = Query("", max_length=300, description="The artist's name"),
    artist_mbid: str = Query("", pattern=f"^(|{MBID.pattern.strip('^$')})$"),
    deezer_artist: int = Query(0, ge=0, description="Deezer's artist id (its charts')"),
    album: str = Query("", max_length=300, description="An album's name: it, not the artist"),
    album_mbid: str = Query("", pattern=f"^(|{MBID.pattern.strip('^$')})$"),
    deezer_album: int = Query(0, ge=0, description="Deezer's album id (its charts')"),
) -> YouTubeOut:
    """An artist or album on YouTube: the video its card plays as it's previewed (their
    best-known song's official video, from Wikidata, found by id: never one of the same
    name) or its YouTube link (their channel, the album's playlist; else a search). Looked
    up once and kept; ``later``: couldn't be now."""
    from fetchbox.modules.media.youtube import Found, Music

    m = Music(artist=artist.strip(), artist_mbid=artist_mbid, deezer_artist=deezer_artist,
              album=album.strip(), album_mbid=album_mbid, deezer_album=deezer_album)  # fmt: skip
    if not (m.artist_mbid or m.deezer_artist or m.album_mbid or m.deezer_album):  # (a search)
        found = Found(search=m.search())
    else:
        videos = request.app.state.music_videos
        found = await (videos.video(m) if what == "video" else videos.page(m))
    return YouTubeOut(video=found.video, page=found.page, search=found.search, later=found.later)


@router.get("/music/find", response_model=MusicFound, dependencies=_read)
async def find_music(
    request: Request,
    q: str = Query(min_length=1, max_length=200),
    part: Literal["all", "songs", "artists"] = Query(
        "all",
        description="all; songs (songs and albums only: quick); artists (artists only: "
        "MusicBrainz, can take seconds). Asked side by side, the quick part shows first.",
    ),
) -> MusicFound:
    """Songs, albums and artists: songs and albums from Deezer (popular first, with
    covers), artists from MusicBrainz, with the photos MusicBrainz links them to. The same
    words again within half an hour: answered at once."""
    music = _music(request)
    got = await music.find(q, part)
    have = {t.mbid: t.id for t in await music.artists()}
    return MusicFound(
        songs=[SongHit(**vars(s)) for s in got["songs"]],
        albums=[RecordHit(**vars(r)) for r in got["albums"]],
        artists=[
            ArtistFound(
                mbid=a.id,
                name=a.name,
                sort_name=a.sort_name,
                type=a.type,
                country=a.country,
                disambiguation=a.disambiguation,
                begin_year=a.begin_year,
                in_library=have.get(a.id),
                picture=pic,
            )
            for a, pic in got["artists"]
        ],
        first=got["first"],
        problem=got["problem"],
        photos=got["photos"],
    )


class SubjectAlbum(BaseModel):
    mbid: str
    title: str
    artist: str
    artist_mbid: str | None
    kind: str = Field(description="album or compile")
    year: int | None
    cover: str | None
    artist_in_library: str | None = Field(description="Its artist's library id, if added")


class MusicSubjectOut(BaseModel):
    subjects: list[str] = Field(description="The subject it found (the words), or none")
    albums: list[SubjectAlbum]


@router.get("/music/subject", response_model=MusicSubjectOut, dependencies=_read)
async def music_subject(
    request: Request, q: str = Query(min_length=1, max_length=200)
) -> MusicSubjectOut:
    """Albums about a subject, for Add's search beside the names that match: what people
    tagged with those words on MusicBrainz ("christmas", "sea shanty"), the most tagged
    first. None when nobody did."""
    music = _music(request)
    subjects, found = await music.albums_about(q)
    have = {t.mbid: t.id for t in await music.artists()}
    albums = [SubjectAlbum(**a, artist_in_library=have.get(a.get("artist_mbid"))) for a in found]
    return MusicSubjectOut(subjects=subjects if albums else [], albums=albums)


class PickOut(BaseModel):
    """A song or album found on MusicBrainz: what adding it downloads."""

    artist_mbid: str
    artist: str
    album_mbid: str
    album: str = Field(description="The release it's downloaded from (a song: its single, "
                       "else the album it first came out on)")  # fmt: skip
    album_kind: str = Field(description="album, ep, single, live, compilation or other")
    year: int | None
    cover: str
    recording: str | None = Field(description="A song: its MusicBrainz recording")
    title: str | None = Field(description="A song: its name")
    have: Literal["album", "song", "wanted"] | None = Field(
        description="Already in the library (all of the album, or this song), or on its way"
    )
    mine: MineOut | None = Field(
        default=None, description="What of the album the library has or wants already"
    )


class SongIn(BaseModel):
    recording: str = Field(min_length=36, max_length=36)
    title: str = Field(min_length=1, max_length=500)


class MineOut(BaseModel):
    whole: bool = Field(description="All of it is wanted (monitored)")
    wanted: list[SongIn] = Field(description="The songs of it wanted (when not all of it)")
    here: list[SongIn] = Field(description="Its songs with a file in the library")


async def _mine(request: Request, artist_mbid: str, album_mbid: str) -> MineOut | None:
    got = await _music(request).album_of(artist_mbid, album_mbid)
    if got is None:
        return None
    album, w, tracks = got
    here = await request.app.state.library.tracks_here(album.title_id)

    def song(t: Any) -> SongIn | None:
        return SongIn(recording=t.recording_mbid, title=t.name) if t.recording_mbid else None

    return MineOut(
        whole=w.monitored and album.songs is None,
        wanted=[
            SongIn(recording=str(x["recording"]), title=str(x["title"]))
            for x in album.songs or []
            if w.monitored and x.get("recording")
        ],
        here=[x for t in tracks if t.id in here and (x := song(t)) is not None],
    )


@router.get("/music/song", response_model=PickOut, dependencies=_read, responses=pr(404, 409))
async def find_song(
    request: Request,
    title: str = Query(min_length=1, max_length=500),
    artist: str = Query(min_length=1, max_length=500),
    isrc: str | None = Query(default=None, max_length=20),
) -> PickOut:
    """A song (from /music/find) on MusicBrainz, and the release to download it from."""
    from fetchbox.providers.metadata.musicbrainz import cover_url

    music = _music(request)
    p = await music.find_song(title, artist, isrc)
    if p is None:
        raise ProblemError(
            404, "Not Found", f"{title} by {artist} isn't on MusicBrainz, so it can't be added"
        )
    return PickOut(
        artist_mbid=p.artist.id, artist=p.artist.name, album_mbid=p.album.id,
        album=p.album.title, album_kind=p.album.kind,
        year=p.album.release_date.year if p.album.release_date else None,
        cover=cover_url(p.album.id), recording=p.recording_id, title=p.title,
        have=await music.have(p.artist.id, p.album.id, p.recording_id, p.title),
        mine=await _mine(request, p.artist.id, p.album.id),
    )  # fmt: skip


@router.get("/music/album", response_model=PickOut, dependencies=_read, responses=pr(404, 409, 422))
async def find_album(
    request: Request,
    mbid: str | None = Query(default=None, min_length=36, max_length=36),
    title: str | None = Query(default=None, max_length=500),
    artist: str | None = Query(default=None, max_length=500),
) -> PickOut:
    """An album on MusicBrainz: by its id (Trending's), or its name and artist (a search's)."""
    from fetchbox.providers.metadata.musicbrainz import cover_url

    if not mbid and not (title and artist):
        raise ProblemError(422, "Validation Failed", "an album's mbid, or its title and artist")
    music = _music(request)
    got = await music.find_album(mbid=mbid, title=title, artist=artist)
    if got is None:
        raise ProblemError(
            404, "Not Found", f"{title} by {artist} isn't on MusicBrainz, so it can't be added"
        )
    a, g = got
    return PickOut(
        artist_mbid=a.id, artist=a.name, album_mbid=g.id, album=g.title, album_kind=g.kind,
        year=g.release_date.year if g.release_date else None, cover=cover_url(g.id),
        recording=None, title=None, have=await music.have(a.id, g.id, None),
        mine=await _mine(request, a.id, g.id),
    )  # fmt: skip


class AlbumTrackOut(BaseModel):
    disc: int
    number: int
    title: str
    length_ms: int | None
    recording: str


@router.get("/music/album-tracks", response_model=list[AlbumTrackOut], dependencies=_read,
            responses=pr(409))  # fmt: skip
async def album_tracks(
    request: Request,
    album_mbid: str = Query(min_length=36, max_length=36),
    recording: str | None = Query(default=None, min_length=36, max_length=36),
) -> list[AlbumTrackOut]:
    """An album's track list, to choose songs from in Add's dialog: its standard edition's,
    or the edition a song (``recording``) is on. MusicBrainz busy: 409."""
    return [
        AlbumTrackOut(
            disc=t.disc,
            number=t.number,
            title=t.title,
            length_ms=t.length_ms,
            recording=t.recording_id,
        )
        for t in await _music(request).album_tracks(album_mbid, recording)
    ]


class FindIn(BaseModel):
    title: str | None = Field(default=None, max_length=500, description="The song's or album's")
    artist: str | None = Field(default=None, max_length=500)
    isrc: str | None = Field(default=None, max_length=20, description="A song's code (Deezer's)")
    mbid: str | None = Field(default=None, min_length=36, max_length=36,
                             description="An album's MusicBrainz id, when known")  # fmt: skip


class PickIn(BaseModel):
    artist_mbid: str = Field(min_length=36, max_length=36)
    album_mbid: str = Field(min_length=36, max_length=36)
    song: SongIn | None = None
    songs: list[SongIn] | None = Field(default=None, max_length=500)


class WantLaterIn(BaseModel):
    what: Literal["song", "album"]
    find: FindIn = Field(description="How to find it on MusicBrainz (as /music/song, /music/album)")
    pick: PickIn | None = Field(default=None, description="Already found: what /music/want takes")
    profile_id: str | None = None
    search: bool | None = Field(
        default=None, description="Search once added; empty: the Download rules'"
    )
    folder: str | None = Field(default=None, max_length=4000)
    title_folder: str | None = Field(default=None, max_length=255)
    keep: TitleKeepIn | None = Field(
        default=None, description="How long it's kept: for good (empty), until it's watched "
        "(movies and shows), or for some days"
    )  # fmt: skip


class WantLaterOut(BaseModel):
    job_id: str = Field(description="The job adding it (Activity shows it)")


class WantIn(BaseModel):
    artist_mbid: str = Field(min_length=36, max_length=36)
    album_mbid: str = Field(min_length=36, max_length=36)
    song: SongIn | None = Field(default=None, description="Just this song of it; empty: all of it")
    songs: list[SongIn] | None = Field(
        default=None, max_length=500,
        description="Just these songs of it (chosen in Add's dialog); with song: both",
    )  # fmt: skip
    profile_id: str | None = None
    search: bool | None = Field(default=None, description="Search now; empty: the Download rules'")
    folder: str | None = Field(default=None, max_length=4000)
    title_folder: str | None = Field(default=None, max_length=255)


@router.post(
    "/music/want", status_code=201, response_model=TitleOut, dependencies=_write,
    responses=pr(409, 422),
)  # fmt: skip
async def want_music(
    body: WantIn, request: Request, response: Response, p: CurrentPrincipal
) -> TitleOut:
    """Download one album, or one song of it, and nothing else of the artist's (who is
    added first, wanting nothing more, when new). The artist is returned."""
    music = _music(request)
    cfg = request.app.state.config.current
    profile_id = body.profile_id or await default_profile_id(
        request.app.state.profiles, cfg.rules, "music"
    )
    if profile_id is None:
        raise ProblemError(422, "Validation Failed", "no quality profile for music")
    search = cfg.rules.music.search_on_add if body.search is None else body.search
    later = None if search else utcnow() + timedelta(hours=cfg.search.missing_every_hours)
    t, _ = await music.want(
        body.artist_mbid, body.album_mbid,
        song=body.song.model_dump() if body.song else None,
        songs=[x.model_dump() for x in body.songs] if body.songs else None,
        profile_id=profile_id, actor=p.actor(), search_after=later,
        folder=_folder(request, "music", body.folder, p),
        title_folder=own_folder(body.title_folder),
    )  # fmt: skip
    response.status_code = 201
    return await _one(request.app.state.media, t, response)


@router.delete(
    "/titles/{title_id}/albums/{album_id}", status_code=204, dependencies=_write,
    responses=pr(404, 409),
)  # fmt: skip
async def remove_album(
    title_id: str,
    album_id: str,
    request: Request,
    p: CurrentPrincipal,
    delete_files: bool = Query(
        False,
        description="Its files too: each to its library folder's recycle folder (deleted for "
        "good after the days set there; at once where it has none), media servers told. "
        "Not given: files on disk are kept, only no longer counted",
    ),
) -> Response:
    """Take an album (or the songs of it wanted) off, as removing a title does for one: its
    downloads under way stopped, its files forgotten (or deleted), no longer wanted. The
    album stays in the artist's list, to want again. A file that can't be deleted: 409."""
    music = _music(request)
    item = await music.album_item(title_id, album_id)
    await request.app.state.downloads.stop_for_items([item], actor=p.actor())
    library = request.app.state.library
    for f, items in await library.files(title_id):
        if set(items) == {item}:  # (a file shared with another album: stays)
            await library.delete_file(f.id, delete_from_disk=delete_files, actor=p.actor())
    await music.unwant_album(title_id, album_id, actor=p.actor())
    return Response(status_code=204)


class AlbumSongsIn(BaseModel):
    songs: list[SongIn] | None = Field(
        max_length=500,
        description="The songs of it wanted: null all of it, [] none (no longer monitored)",
    )
    delete_files: bool = Field(
        default=False,
        description="The files of songs no longer wanted go too: each to its library "
        "folder's recycle folder (at once where it has none). Not given: they stay",
    )
    search: bool | None = Field(
        default=None, description="A song newly wanted: searched now; empty: the Download rules'"
    )
    add: bool = Field(
        default=False,
        description="These songs as well as the ones wanted already (the album all wanted: "
        "unchanged); not given: just these",
    )


@router.put(
    "/titles/{title_id}/albums/{album_id}/songs", status_code=204, dependencies=_write,
    responses=pr(404, 409, 422),
)  # fmt: skip
async def set_album_songs(
    title_id: str, album_id: str, body: AlbumSongsIn, request: Request, p: CurrentPrincipal
) -> Response:
    """Which songs of an album are wanted, as ticked on its artist's page: those newly
    ticked looked for, those unticked no longer (their files kept, or deleted with
    ``delete_files``). None ticked with ``delete_files``: as removing the album is."""
    music = _music(request)
    item = await music.album_item(title_id, album_id)
    library = request.app.state.library
    if body.songs == [] and body.delete_files:
        await request.app.state.downloads.stop_for_items([item], actor=p.actor())
        for f, items in await library.files(title_id):
            if set(items) == {item}:
                await library.delete_file(f.id, delete_from_disk=True, actor=p.actor())
        await music.unwant_album(title_id, album_id, actor=p.actor())
        return Response(status_code=204)
    cfg = request.app.state.config.current
    search = cfg.rules.music.search_on_add if body.search is None else body.search
    later = None if search else utcnow() + timedelta(hours=cfg.search.missing_every_hours)
    here = await library.tracks_here(title_id)
    try:
        gone = await music.set_songs(
            title_id, album_id,
            None if body.songs is None else [x.model_dump() for x in body.songs],
            here=here, search_after=later, actor=p.actor(), add=body.add,
        )  # fmt: skip
    except MusicBrainzError as exc:  # (its editions asked for: busy, or not answering)
        raise ProblemError(409, "Conflict", exc.message, slug="musicbrainz-busy") from exc
    if body.delete_files and gone:
        drop = set(gone)
        for f, items in await library.files(title_id):
            if f.track_id in drop and set(items) == {item}:
                await library.delete_file(f.id, delete_from_disk=True, actor=p.actor())
    return Response(status_code=204)


@router.post(
    "/music/want-later", status_code=202, response_model=WantLaterOut, dependencies=_write,
    responses=pr(422),
)  # fmt: skip
async def want_music_later(
    body: WantLaterIn, request: Request, p: CurrentPrincipal
) -> WantLaterOut:
    """Add a song or an album as /music/want does, once MusicBrainz answers: for when it's
    busy or down. Tried again and again in the background (for hours); the song appears
    under its artist once added. One MusicBrainz doesn't have, or that couldn't be added in
    the end, is said in the bell of who added it."""
    f = body.find
    if not (body.pick or (body.what == "song" and f.title and f.artist)
            or (body.what == "album" and (f.mbid or (f.title and f.artist)))):  # fmt: skip
        raise ProblemError(422, "Validation Failed", "what to find: a title and artist, or an id")
    cfg = request.app.state.config.current
    profile_id = body.profile_id or await default_profile_id(
        request.app.state.profiles, cfg.rules, "music"
    )
    if profile_id is None:
        raise ProblemError(422, "Validation Failed", "no quality profile for music")
    search = cfg.rules.music.search_on_add if body.search is None else body.search
    later = None if search else utcnow() + timedelta(hours=cfg.search.missing_every_hours)
    adds = request.app.state.adds
    args: dict[str, Any] = {
        "what": body.what, "find": f.model_dump(),
        "pick": body.pick.model_dump() if body.pick else None,
        "profile_id": profile_id, "search_after": later.isoformat() if later else None,
        "title_folder": own_folder(body.title_folder),
        # (one job for the same song or album, added twice before it's done)
        "key": "|".join(str(x or "") for x in (body.what, f.title, f.artist, f.mbid)),
    }  # fmt: skip
    if body.keep is not None:
        args["keep"] = body.keep.model_dump()
    await adds.check("release", args)
    resolve = _folder(request, "music", body.folder, p)
    args["destination_id"] = await resolve() if resolve else None
    name = " by ".join(x for x in (f.title, f.artist) if x) or "it"
    return WantLaterOut(job_id=await adds.queue("release", args, name=name, actor=p.actor(),
                                                user=_user(p)))  # fmt: skip
