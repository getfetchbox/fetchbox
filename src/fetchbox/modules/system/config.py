"""Runtime configuration edited through the API (``GET/PATCH /system/config``).

Stored as one versioned JSON row; secret fields are encrypted with the install key.
Environment variables (``FETCHBOX_TMDB_API_KEY``) override the stored value, matching
the precedence in ``fetchbox.config``; the API reports which fields are overridden.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator, model_validator

from fetchbox.core.concurrency import PreconditionFailed, check_if_match
from fetchbox.core.db import Database
from fetchbox.core.errors import FieldError, ProblemError
from fetchbox.core.events import Actor, EventBus
from fetchbox.core.languages import is_code
from fetchbox.core.secrets import MASK, SecretBox, is_encrypted, strip_key
from fetchbox.modules.system.models import ConfigRow

ROW_ID = "system"
_AAD = "config"


class TmdbConfig(BaseModel):
    @field_validator("api_key", mode="before")
    @classmethod
    def _strip_key(cls, v: object) -> object:
        return strip_key(v)  # a pasted key often carries a trailing space or newline

    api_key: SecretStr | None = Field(
        default=None, description="TMDB API key (v3) or read access token (v4)"
    )
    language: str = Field(default="en-US", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    include_adult: bool = False
    region: str | None = Field(
        default=None,
        pattern=r"^[A-Z]{2}$",
        description="Your country (ISO 3166-1, like GB): Explore's streaming services, "
        "in cinemas, coming soon and TV schedule are for it; empty: the language's (US)",
    )


class TvdbConfig(BaseModel):
    """Optional: only for absolute episode numbers (anime)."""

    @field_validator("api_key", "pin", mode="before")
    @classmethod
    def _strip_key(cls, v: object) -> object:
        return strip_key(v)

    api_key: SecretStr | None = Field(default=None, description="TheTVDB v4 API key")
    pin: SecretStr | None = Field(default=None, description="Subscriber PIN, for user keys")


class FanartConfig(BaseModel):
    """Optional: more music artwork (fanart.tv's artist backgrounds, photos and disc
    images) with the user's own fanart.tv personal key."""

    @field_validator("personal_key", mode="before")
    @classmethod
    def _strip_key(cls, v: object) -> object:
        return strip_key(v)

    personal_key: SecretStr | None = Field(
        default=None, description="Your fanart.tv personal API key (fanart.tv > your profile)"
    )


# Look for upgrades, until set (the tests written before it was there run with "auto")
UPGRADES_DEFAULT: Literal["off", "ask", "auto"] = "off"
# Music: search for a new artist straight away, like movies and TV (it waited for the next
# scheduled search before; the tests written then still do)
MUSIC_SEARCH_ON_ADD = True


class SearchConfig(BaseModel):
    min_seeders: int = Field(default=1, ge=0, description="Reject torrents with fewer seeders")
    live_seeders: bool = Field(
        default=True,
        description="When an indexer's seeder count is below min_seeders, ask the torrent's "
        "trackers for the live count first (an indexer's can be stale)",
    )
    season_pack_share: float = Field(
        default=1.0,
        gt=0,
        le=1,
        description="Share of a finished season's episodes that must be wanted to grab a pack",
    )
    automatic: bool = Field(
        default=True, description="Search for missing items and upgrades on a schedule"
    )
    missing_every_hours: int = Field(
        default=6, ge=1, le=24 * 30, description="How often each missing item is searched"
    )
    upgrades: Literal["off", "ask", "auto"] = Field(
        default_factory=lambda: UPGRADES_DEFAULT,
        description="Look for better copies of what you already have (on a schedule and in "
        "RSS): off (a downloaded file stays as it is; a better copy only when you ask for "
        "one: Unlock, Choose a release, Download a different release), ask (found, then "
        "downloaded once you confirm it in the Queue), auto (downloaded straight away)",
    )
    upgrade_every_hours: int = Field(
        default=24, ge=1, le=24 * 30, description="How often each upgradable item is searched"
    )
    retry_alternatives: int = Field(
        default=3,
        ge=0,
        le=20,
        description="After a failed download, search again at once this many times",
    )


class StorageConfig(BaseModel):
    recycle_days: int = Field(
        default=7, ge=1, le=365, description="Days deleted files stay in recycle folders"
    )
    keep_after_watched_days: int = Field(
        default=2, ge=1, le=60,
        description="A title kept until it's watched: its files are deleted this many days "
        "after (each episode of a show on its own)",
    )  # fmt: skip
    keep_remove_when_deleted: bool = Field(
        default=True,
        description="A kept movie whose time is up: removed from the library once its files "
        "are deleted (off: it stays, not monitored). The same for a show that has ended, "
        "once nothing of it is left",
    )
    rename_existing: bool = Field(
        default=False,
        description="Allow renaming files already in the library to the current naming "
        "(Settings > Library). Off: only new downloads are named; files already there, "
        "and in Plex, keep their names",
    )


class UpdatesConfig(BaseModel):
    check: bool = Field(
        default=True,
        description="Check GitHub for a newer Fetchbox release (every 6 hours at most)",
    )
    auto_install: bool = Field(
        default=False,
        description="Install a newer Fetchbox by itself (the desktop app: when nothing is "
        "being imported)",
    )
    plugins: dict[str, bool] = Field(
        default={}, description="A plugin (its id) updated by itself from the latest release"
    )


class PatternRule(BaseModel):
    """An advanced release-name rule: a regular expression and what it's worth."""

    pattern: str = Field(min_length=1, max_length=500, description="A regular expression")
    score: int = Field(default=10, ge=-1000, le=1000, description="Added when it matches")
    name: str | None = Field(default=None, max_length=100)

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, v: str) -> str:
        import re

        try:
            re.compile(v, re.IGNORECASE)
        except re.error as exc:
            raise ValueError(f"not a valid pattern: {exc}") from None
        return v


class ItemSize(BaseModel):
    """A plugin format's size of one item, MB."""

    min: float = Field(default=0, ge=0)
    preferred: float | None = Field(default=None, ge=0)
    max: float | None = Field(default=None, ge=0)


# between copies that pass, what matters most first (as it always was)
Choice = Literal["kind", "prefer", "seeders", "indexer", "size"]
CHOOSE_BY: tuple[Choice, ...] = ("kind", "prefer", "seeders", "indexer", "size")


class Scoring(BaseModel):
    """Release scoring with TRaSH Guides' formats (movies and TV): a preset (one of TRaSH's
    quality profiles), its groups switched on or off, and scores of your own. Off (no
    preset, nothing of your own): releases are chosen as before."""

    preset: str = Field(default="", description="A TRaSH quality profile's trash_id; empty: off")
    groups: dict[str, bool] = Field(
        default={}, description="A TRaSH group (trash_id) switched on or off (else its default)"
    )
    scores: dict[str, int] = Field(
        default={},
        description='Your own scores: "trash:<trash_id>" or "custom:<n>" -> score (0: none)',
    )
    custom: list[dict[str, Any]] = Field(
        default=[],
        max_length=200,
        description="Formats pasted as JSON (Radarr's, Sonarr's or TRaSH's), each with its "
        "default score",
    )
    min_score: int | None = Field(
        default=None, description="Releases scoring less are never taken (empty: the preset's)"
    )
    upgrade_until: bool = Field(
        default=False,
        description="Keep upgrading a file for a better score (until until_score); off: the "
        "score only chooses between releases",
    )
    until_score: int | None = Field(default=None, description="Empty: the preset's")

    @property
    def on(self) -> bool:
        return bool(self.preset or self.custom or self.scores)


class KindRules(BaseModel):
    """Download rules for one media type (Movies, TV, Music, or a plugin's)."""

    default_profile_id: str | None = Field(
        default=None, description="The quality profile new titles get; empty: the first one"
    )
    never: list[str] = Field(
        default=[], description="Releases whose names contain any of these are never taken"
    )
    must: list[str] = Field(
        default=[], description="When set, a release's name must contain at least one of these"
    )
    prefer: list[str] = Field(
        default=[], description="Each of these in a release's name ranks it higher"
    )
    patterns: list[PatternRule] = Field(default=[], description="Advanced: regular expressions")
    # when adding
    series_mode: Literal["all", "future", "missing", "first_season", "latest_season", "none"] = (
        Field(default="all", description="TV: which episodes of a new show")
    )
    minimum_availability: Literal["announced", "in_cinemas", "released"] = Field(
        default="released", description="Movies: when to start searching"
    )
    album_kinds: list[str] = Field(
        default=["album"], description="Music: which kinds of release are wanted"
    )
    search_on_add: bool = Field(default=True, description="Search for a new title straight away")
    choose_by: list[Choice] = Field(
        default=list(CHOOSE_BY),
        description="Retired (kept for older callers; unused): Release Pick Priority is one "
        "list for every type now (rules.choose_by)",
    )
    # a plugin's type (Comics): the formats a new title takes, best first, and when it's
    # good enough (empty: every format the plugin has; the best)
    qualities: list[str] = Field(default=[], description="Plugin types: accepted formats")
    cutoff: str | None = Field(default=None, description="Plugin types: good enough at")
    size_allowance: float | None = Field(
        default=None,
        ge=0.1,
        le=10,
        description="Retired (kept for older callers; unused): each type's profiles have "
        "its own sizes now, and a title its own File sizes",
    )
    sizes: dict[str, ItemSize] = Field(
        default={},
        description="Plugin types: a format's size of one item, MB (smallest, ideal, "
        "largest); replaces what the plugin declares",
    )
    scoring: Scoring = Field(
        default_factory=Scoring, description="Movies and TV: release scoring (TRaSH Guides)"
    )

    @field_validator("never", "must", "prefer")
    @classmethod
    def _words(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(w.strip() for w in v if w and w.strip()))

    @field_validator("choose_by")
    @classmethod
    def _all_once(cls, v: list[Choice]) -> list[Choice]:
        # each once, and any left out after the rest in their usual order
        seen = list(dict.fromkeys(v))
        return seen + [c for c in CHOOSE_BY if c not in seen]


class RulesConfig(BaseModel):
    """Settings > Download rules: one place for what gets downloaded, per media type."""

    never: list[str] = Field(
        default=[],
        description="Everything: releases whose names contain any of these are never taken, "
        "for every media type (no exceptions)",
    )
    prefer_protocol: Literal["either", "torrent", "usenet"] = Field(
        default="either", description="Between equally good releases, which to take"
    )
    choose_by: list[Choice] | None = Field(
        default=None,
        description="Release Pick Priority, for every type: between copies that pass, what "
        "matters most, first: the kind of copy (its resolution's order), Prefer words (and "
        "the preferred protocol), more seeders, indexer order, closest to the ideal size "
        "(until set: what Movies had, when each type had its own)",
    )
    movie: KindRules = KindRules()
    series: KindRules = KindRules()
    music: KindRules = Field(default_factory=lambda: KindRules(search_on_add=MUSIC_SEARCH_ON_ADD))
    kinds: dict[str, KindRules] = Field(default={}, description="A plugin's media types")

    @field_validator("never")
    @classmethod
    def _words(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(w.strip() for w in v if w and w.strip()))

    @model_validator(mode="after")
    def _one_pick_priority(self) -> RulesConfig:
        # one list for every type: until set, the one Movies had (each type had its own)
        seen = list(dict.fromkeys(self.choose_by or self.movie.choose_by))
        self.choose_by = seen + [c for c in CHOOSE_BY if c not in seen]
        return self

    def picks_by(self) -> list[Choice]:
        """Release Pick Priority (every type's)."""
        return list(self.choose_by or CHOOSE_BY)

    def of(self, kind: str) -> KindRules:
        if kind in ("movie", "series", "music"):
            rules: KindRules = getattr(self, kind)
            return rules
        return self.kinds.get(kind) or KindRules()


class WatchlistConfig(BaseModel):
    """Plex watchlists (Settings > Media servers): how a watchlisted title is added."""

    movie_profile_id: str | None = Field(
        default=None, description="Quality profile for watchlisted movies; empty: the first one"
    )
    series_profile_id: str | None = Field(
        default=None, description="Quality profile for watchlisted shows; empty: the first one"
    )
    series_mode: Literal["all", "future", "missing", "first_season", "latest_season", "none"] = (
        Field(default="all", description="Which episodes of a watchlisted show to download")
    )
    ask_first: bool = Field(
        default=False,
        description="Watchlisted titles wait for your approval instead of downloading",
    )
    client_id: str = Field(
        default="", description="This Fetchbox's id with Plex (made on first sign-in)"
    )
    trakt_client_id: SecretStr | None = Field(
        default=None,
        description="Trakt: the Client ID of an API app you made at trakt.tv/oauth/applications "
        "(free); it reads public watchlists",
    )

    @field_validator("trakt_client_id", mode="before")
    @classmethod
    def _strip_trakt(cls, v: object) -> object:
        return strip_key(v)


class SetupConfig(BaseModel):
    dismissed: bool = Field(
        default=False,
        description="The first-run setup was finished or skipped (it opens by itself only "
        "until then, and only on a fresh install)",
    )


class MusicConfig(BaseModel):
    folder: Literal["artist/album (year)", "artist/album", "artist - album (year)"] = Field(
        default="artist/album (year)", description="Album folders in the music library"
    )
    track: Literal["nn - title", "nn. title", "artist - nn - title"] = Field(
        default="nn - title", description="Track file names"
    )
    disc_folders: bool = Field(
        default=True, description="Multi-disc albums: a CD1 / CD2 folder (else 1-01, 2-01)"
    )
    type_folders: bool = Field(
        default=False,
        description="A folder per type inside the artist's (Album, EP, Single, Broadcast, "
        "Other: MusicBrainz's, as Lidarr's {Album Type}); new downloads only",
    )


class SubtitlesConfig(BaseModel):
    keep: bool = Field(
        default=True,
        description="Keep the subtitle files a release comes with, in these languages, beside "
        "the video (Movie.en.srt); off: they're deleted with the rest of the download. New "
        "downloads only",
    )
    languages: list[str] = Field(
        default=["en"],
        min_length=1,
        description="Subtitle languages, the main one first (codes from "
        "GET /system/subtitle-languages). The Subtitles plugin uses them too",
    )

    @field_validator("languages")
    @classmethod
    def _known(cls, v: list[str]) -> list[str]:
        out = list(dict.fromkeys(x.strip().lower() for x in v))
        if wrong := [x for x in out if not is_code(x)]:
            raise ValueError(f"unknown language code(s): {', '.join(wrong)}")
        return out


class NetworkConfig(BaseModel):
    trusted_proxies: list[str] = Field(
        default=[],
        description="Reverse proxies (addresses or ranges like 172.18.0.0/16) whose "
        "X-Forwarded-For / X-Forwarded-Host / X-Forwarded-Proto are believed",
    )
    auth_header: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9-]{1,64}$",
        description="Sign in whoever this header names (e.g. Remote-User from Authelia "
        "or Authentik), only on requests from a trusted proxy",
    )
    public_url: str | None = Field(
        default=None,
        max_length=500,
        description="The address people use to reach Fetchbox from outside your home "
        "(https://fetchbox.example.com, a Tailscale name): invite links use it",
    )
    block_private_webhooks: bool = Field(
        default=False,
        description="Only send webhook and Discord notifications to public internet "
        "addresses (for installs reachable from the internet)",
    )
    api_websites: Literal["none", "any", "listed"] = Field(
        default="none",
        description="Web pages on other websites that may call the API from a browser "
        "(CORS): none, any (an API key is still needed), or those listed. Never with the "
        "browser's sign-in cookie",
    )
    api_website_list: list[str] = Field(
        default=[],
        description='Websites allowed when api_websites is "listed": http(s)://name:port',
    )

    @field_validator("api_website_list")
    @classmethod
    def _websites(cls, v: list[str]) -> list[str]:
        """Each as a browser names it (its Origin): scheme://host[:port], lower case, no
        path or trailing slash; each once."""
        out: list[str] = []
        for raw in v:
            s = raw.strip().rstrip("/")
            if not s:
                continue
            if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+", s, re.IGNORECASE):
                raise ValueError(f"{raw!r}: a website like http://example.com:5874")
            if s.lower() not in out:
                out.append(s.lower())
        return out

    @field_validator("public_url")
    @classmethod
    def _public_url(cls, v: str | None) -> str | None:
        v = (v or "").strip().rstrip("/")
        if not v:
            return None
        if not v.startswith(("http://", "https://")) or " " in v or len(v) < 10:
            raise ValueError("an address like https://fetchbox.example.com")
        return v

    @field_validator("trusted_proxies")
    @classmethod
    def _networks(cls, v: list[str]) -> list[str]:
        import ipaddress

        out = []
        for raw in v:
            raw = raw.strip()
            if not raw:
                continue
            try:
                out.append(str(ipaddress.ip_network(raw, strict=False)))
            except ValueError:
                raise ValueError(f"{raw!r} isn't an IP address or range") from None
        return out


class RequestsConfig(BaseModel):
    sign_in: list[Literal["password", "plex", "jellyfin", "emby"]] = Field(
        default=["password"],
        description="How requesters (friends and family) may sign in: a password (from "
        "their invite) always; their Plex, Jellyfin or Emby account when added here",
    )
    plex_open: bool = Field(
        default=False,
        description="Anyone your Plex server is shared with can sign in with Plex (they "
        "become a requester); off: only people added under Settings > Users",
    )


class SystemConfig(BaseModel):
    tmdb: TmdbConfig = TmdbConfig()
    tvdb: TvdbConfig = TvdbConfig()
    fanart: FanartConfig = FanartConfig()
    search: SearchConfig = Field(default_factory=SearchConfig)
    storage: StorageConfig = StorageConfig()
    updates: UpdatesConfig = UpdatesConfig()
    network: NetworkConfig = NetworkConfig()
    music: MusicConfig = MusicConfig()
    subtitles: SubtitlesConfig = SubtitlesConfig()
    setup: SetupConfig = SetupConfig()
    watchlist: WatchlistConfig = WatchlistConfig()
    rules: RulesConfig = RulesConfig()
    requests: RequestsConfig = RequestsConfig()


SECRETS: tuple[tuple[str, str], ...] = (
    ("tmdb", "api_key"), ("tvdb", "api_key"), ("tvdb", "pin"), ("watchlist", "trakt_client_id"),
    ("fanart", "personal_key"),
)  # fmt: skip


Listener = Callable[[SystemConfig], Awaitable[None]]


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in patch.items():
        out[k] = (
            _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        )
    return out


def _changed_paths(a: dict[str, Any], b: dict[str, Any], prefix: str = "") -> list[str]:
    paths: list[str] = []
    for k in sorted(set(a) | set(b)):
        va, vb = a.get(k), b.get(k)
        if isinstance(va, dict) and isinstance(vb, dict):
            paths += _changed_paths(va, vb, f"{prefix}{k}.")
        elif va != vb:
            paths.append(prefix + k)
    return paths


def _reveal(cfg: SystemConfig) -> dict[str, Any]:
    """Dump with secret values in clear, for change detection only."""
    data = cfg.model_dump(mode="python")
    for section, name in SECRETS:
        v = data[section].get(name)
        data[section][name] = v.get_secret_value() if isinstance(v, SecretStr) else v
    return data


class ConfigService:
    def __init__(
        self,
        db: Database,
        bus: EventBus,
        box: SecretBox,
        *,
        env: dict[str, Any] | None = None,
    ) -> None:
        self.db = db
        self.bus = bus
        self.box = box
        self.env = env or {}  # dotted path -> value, e.g. {"tmdb.api_key": "..."}
        self._listeners: list[Listener] = []
        self._current = SystemConfig()
        self._stored: dict[str, Any] = {}  # sealed form, as in the DB
        self.version = 0

    def on_change(self, listener: Listener) -> None:
        self._listeners.append(listener)

    @property
    def current(self) -> SystemConfig:
        """Effective config: stored values with environment overrides applied."""
        return self._current

    async def load(self) -> None:
        async with self.db.sessionmaker() as s:
            row = await s.get(ConfigRow, ROW_ID)
        self._stored = dict(row.data) if row else {}
        self.version = row.version if row else 0
        self._current = self._effective(self._stored)

    def _open(self, stored: dict[str, Any]) -> dict[str, Any]:
        data = _deep_merge({}, stored)
        for section, name in SECRETS:
            v = data.get(section, {}).get(name)
            if is_encrypted(v):
                data[section][name] = self.box.decrypt(v, aad=f"{_AAD}:{section}.{name}")
        return data

    def _seal(self, cfg: SystemConfig) -> dict[str, Any]:
        data = cfg.model_dump(mode="python")
        for section, name in SECRETS:
            v = data[section].get(name)
            if isinstance(v, SecretStr):
                v = v.get_secret_value()
            data[section][name] = self.box.encrypt(v, aad=f"{_AAD}:{section}.{name}") if v else None
        return data

    def _effective(self, stored: dict[str, Any]) -> SystemConfig:
        data = self._open(stored)
        for path, value in self.env.items():
            section, name = path.split(".", 1)
            data.setdefault(section, {})[name] = value
        return SystemConfig.model_validate(data)

    def view(self) -> dict[str, Any]:
        """API view: secrets masked, plus which fields the environment overrides."""
        data = self._current.model_dump(mode="json")
        for section, name in SECRETS:
            data[section][name] = MASK if getattr(getattr(self._current, section), name) else None
        return {"config": data, "overridden": sorted(self.env), "version": self.version}

    async def update(
        self, patch: dict[str, Any], *, if_match: str | None, actor: Actor
    ) -> dict[str, Any]:
        bad = [
            FieldError(field=f"body.{k}", message="must be an object of settings")
            if k in SystemConfig.model_fields
            else FieldError(field=f"body.{k}", message="unknown config section")
            for k, v in patch.items()
            if k not in SystemConfig.model_fields or not isinstance(v, dict)
        ]
        for k, v in patch.items():
            if isinstance(v, dict) and k in SystemConfig.model_fields:
                section = getattr(SystemConfig(), k)
                bad += [
                    FieldError(field=f"body.{k}.{name}", message="unknown setting")
                    for name in v
                    if name not in type(section).model_fields
                ]
        if bad:
            raise ProblemError(422, "Validation Failed", slug="validation", errors=bad)
        for path in self.env:
            section, name = path.split(".", 1)
            if name in patch.get(section, {}):
                raise ProblemError(
                    409,
                    "Conflict",
                    f"{path} is set by an environment variable; change it there",
                    slug="conflict",
                )
        async with self.db.sessionmaker() as s, s.begin():
            row = await s.get(ConfigRow, ROW_ID)
            if if_match is not None:
                if row is None:
                    if if_match.strip() != '"v0"':  # nothing stored yet is version 0
                        raise PreconditionFailed()
                else:
                    check_if_match(row, if_match)
            stored = dict(row.data) if row else {}
            plain = self._open(stored)
            for section, name in SECRETS:  # MASK sent back = keep the current secret
                if patch.get(section, {}).get(name) == MASK:
                    patch[section][name] = plain.get(section, {}).get(name)
            try:
                cfg = SystemConfig.model_validate(_deep_merge(plain, patch))
            except ValidationError as exc:
                raise ProblemError(
                    422,
                    "Validation Failed",
                    slug="validation",
                    errors=[
                        FieldError(
                            field=".".join(str(p) for p in ("body", *e["loc"])),
                            message=e["msg"].removeprefix("Value error, "),
                        )
                        for e in exc.errors()
                    ],
                ) from None
            before = _reveal(SystemConfig.model_validate(plain))
            changed = _changed_paths(before, _reveal(cfg))
            sealed = self._seal(cfg)
            if row is None:
                row = ConfigRow(id=ROW_ID, data=sealed)
                s.add(row)
            elif changed:
                row.data = sealed
            await s.flush()
            version = row.version
        self._stored, self.version = sealed, version
        self._current = self._effective(sealed)
        if changed:
            # Values are never put on the bus: they may be secrets.
            await self.bus.emit("system.config_changed", actor=actor, fields=changed)
            for listener in self._listeners:
                await listener(self._current)
        return self.view()
