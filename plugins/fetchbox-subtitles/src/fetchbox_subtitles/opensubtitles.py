"""The OpenSubtitles REST API (api.opensubtitles.com, v1), as much of it as this plugin uses."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

API = "https://api.opensubtitles.com/api/v1"
HOST = "api.opensubtitles.com"
TOKEN_SECONDS = 23 * 3600  # a login token lasts a day
# OpenSubtitles wants "AppName vVersion", and its gateway refuses any name with "fetch" in it
# (so Fetchbox's own User-Agent is blocked: "kong-user-agent-block")
USER_AGENT = "FBox Subtitles v0.2.0"


class OpenSubtitlesError(Exception):
    pass


class QuotaReached(OpenSubtitlesError):
    """No downloads left today; ``reset`` says when (as OpenSubtitles writes it)."""

    def __init__(self, reset: str) -> None:
        super().__init__(f"no downloads left until {reset}")
        self.reset = reset


@dataclass(frozen=True)
class Found:
    file_id: int
    language: str
    release: str
    downloads: int
    hash_match: bool
    hearing_impaired: bool
    machine_made: bool


# what a search asks by, and what OpenSubtitles says each result is for (feature_details)
WHICH = ("tmdb_id", "imdb_id", "parent_tmdb_id", "parent_imdb_id", "season_number",
         "episode_number")  # fmt: skip
IDS = ("tmdb_id", "imdb_id", "parent_tmdb_id", "parent_imdb_id")
EPISODE = re.compile(
    r"(?i)(?<![a-z0-9])s(\d{1,3})[ ._-]?e(\d{1,4})|(?<!\d)(\d{1,2})x(\d{1,3})(?!\d)"
)


def _id(v: Any) -> str:
    return str(v).removeprefix("tt").lstrip("0")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKD", text).casefold())


def same_title(feature: dict[str, Any], known: dict[str, Any], release: str = "") -> bool:
    """Whether a result is for what was asked. OpenSubtitles sends other films' subtitles
    along when their (wrongly recorded) hash is this file's, marked "timed to this file" (a
    search for Dragon Ball Super: Broly got Crazy Rich Asians' first). So a result must be
    said to be this film or episode: an id of it the same, none different (season and
    number too). One it says nothing about counts only when its release name has the
    title's name in it (``known["title"]``), and for an episode its season and number
    (S01E05, 1x05); else it's left out."""
    said_any = False
    for k in WHICH:
        asked, said = known.get(k), feature.get(k)
        if asked in (None, "") or said in (None, "", 0):
            continue
        if _id(said) != _id(asked):
            return False
        said_any = said_any or k in IDS
    if said_any:
        return True
    name = _words(str(known.get("title") or ""))
    have = _words(release)
    if not name or not any(have[i : i + len(name)] == name for i in range(len(have))):
        return False
    season, number = known.get("season_number"), known.get("episode_number")
    if season is None or number is None:
        return True
    # an episode: its season and number in the name too (S01E05, 1x05), else not this one
    marks = EPISODE.findall(release)
    return any(int(a or c) == int(season) and int(b or d) == int(number) for a, b, c, d in marks)


def _said(r: Any) -> str:
    """What OpenSubtitles said about a refusal, if anything."""
    try:
        body = r.json()
    except ValueError:
        return ""
    return str(body.get("message") or body.get("error") or "") if isinstance(body, dict) else ""


class OpenSubtitles:
    def __init__(self, ctx: Any, api_key: str, username: str = "", password: str = "") -> None:
        self.ctx = ctx
        self.api_key = api_key
        self.username = username
        self.password = password
        ctx.http.limit(HOST, per_second=1)  # what OpenSubtitles asks of apps

    def _headers(self, token: str | None = None) -> dict[str, str]:
        h = {"Api-Key": self.api_key, "Accept": "application/json", "User-Agent": USER_AGENT}
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    async def _token(self) -> str | None:
        """Signed in, downloads count against the account (more a day); optional."""
        if not (self.username and self.password):
            return None

        async def login() -> str | None:
            r = await self.ctx.http.post(
                f"{API}/login",
                headers=self._headers(),
                json={"username": self.username, "password": self.password},
            )
            if r.status_code != 200:
                said = _said(r)
                hint = "check the username and password" if r.status_code == 401 else ""
                raise OpenSubtitlesError(
                    f"signing in failed ({r.status_code}): "
                    + "; ".join(x for x in (said, hint) if x)
                )
            return str(r.json().get("token") or "") or None

        token: str | None = await self.ctx.cache.remember(
            f"token:{self.username}", TOKEN_SECONDS, login
        )
        return token

    async def check(self) -> str:
        r = await self.ctx.http.get(f"{API}/infos/languages", headers=self._headers())
        if r.status_code in (401, 403):
            raise OpenSubtitlesError("OpenSubtitles refused the API key")
        r.raise_for_status()
        if self.username:
            await self._token()
            return "The API key and the account work"
        return "The API key works"

    async def search(self, params: dict[str, Any]) -> list[Found]:
        """``params``: what to search by; its "known" (not sent): every id of what it's for,
        to leave out results OpenSubtitles says are another's."""
        params = dict(params)
        known = {**params, **(params.pop("known", None) or {})}
        r = await self.ctx.http.get(f"{API}/subtitles", headers=self._headers(), params=params)
        if r.status_code in (401, 403):
            raise OpenSubtitlesError("OpenSubtitles refused the API key")
        r.raise_for_status()
        out = []
        for d in r.json().get("data") or []:
            a = d.get("attributes") or {}
            release = str(a.get("release") or "")
            if not same_title(a.get("feature_details") or {}, known, release):
                continue  # (another film's or episode's, sent along with a hash match)
            for f in a.get("files") or []:
                if isinstance(f.get("file_id"), int):
                    out.append(
                        Found(
                            file_id=f["file_id"],
                            language=str(a.get("language") or ""),
                            release=str(a.get("release") or f.get("file_name") or ""),
                            downloads=int(a.get("download_count") or 0),
                            hash_match=bool(a.get("moviehash_match")),
                            hearing_impaired=bool(a.get("hearing_impaired")),
                            machine_made=bool(
                                a.get("ai_translated") or a.get("machine_translated")
                            ),
                        )
                    )
        return out

    async def download(self, file_id: int) -> bytes:
        r = await self.ctx.http.post(
            f"{API}/download",
            headers=self._headers(await self._token()),
            json={"file_id": file_id, "sub_format": "srt"},
        )
        if r.status_code == 406 or (r.status_code == 200 and r.json().get("remaining") == -1):
            raise QuotaReached(str(r.json().get("reset_time") or "tomorrow"))
        r.raise_for_status()
        link = r.json().get("link")
        if not link:
            raise OpenSubtitlesError("OpenSubtitles gave no download link")
        got = await self.ctx.http.get(link)
        got.raise_for_status()
        return bytes(got.content)
