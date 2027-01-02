"""Application factory. The web UI, tray and CLI are all clients of the API built here."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import structlog
from fastapi import APIRouter, FastAPI

import fetchbox
from fetchbox import migrations
from fetchbox.config import Settings
from fetchbox.core.db import Database
from fetchbox.core.errors import install_error_handlers
from fetchbox.core.events import Actor, EventBus
from fetchbox.core.health import HealthRegistry
from fetchbox.core.jobs import JobRunner
from fetchbox.core.providers import registry as provider_registry
from fetchbox.core.schedules import ScheduleDef, Scheduler
from fetchbox.core.secrets import load_or_create as load_secrets
from fetchbox.core.state import AppState
from fetchbox.modules.auth import router as auth_router
from fetchbox.modules.auth.cookies import SessionCookieRenewal
from fetchbox.modules.auth.service import AuthService
from fetchbox.modules.automation import router as automation_router
from fetchbox.modules.automation.search import AutoSearch
from fetchbox.modules.automation.unlock import UnlockService
from fetchbox.modules.discovery import router as discovery_router
from fetchbox.modules.discovery.service import DiscoveryService
from fetchbox.modules.downloads import router as downloads_router
from fetchbox.modules.downloads.service import DownloadsService
from fetchbox.modules.events import router as events_router
from fetchbox.modules.integrations import router as integrations_router
from fetchbox.modules.integrations.service import IntegrationsService
from fetchbox.modules.library import router as library_router
from fetchbox.modules.library.existing import ExistingLibrary
from fetchbox.modules.library.existing_music import ExistingMusic
from fetchbox.modules.library.maintenance import LibraryCheck
from fetchbox.modules.library.migrate import Migrator
from fetchbox.modules.library.music_tags import DeferredTags
from fetchbox.modules.library.service import LibraryService
from fetchbox.modules.media import keep_router, music_router, versions_router
from fetchbox.modules.media import router as media_router
from fetchbox.modules.media.music import MusicService
from fetchbox.modules.media.service import MediaService
from fetchbox.modules.media_requests import router as requests_router
from fetchbox.modules.notifications import router as notifications_router
from fetchbox.modules.notifications.service import NotificationsService
from fetchbox.modules.profiles import router as profiles_router
from fetchbox.modules.profiles import scoring_router
from fetchbox.modules.profiles.service import ProfilesService
from fetchbox.modules.releases import router as releases_router
from fetchbox.modules.releases.grabs import GrabsService
from fetchbox.modules.releases.service import ReleasesService
from fetchbox.modules.sources import router as sources_router
from fetchbox.modules.sources.service import SourcesService
from fetchbox.modules.storage import router as storage_router
from fetchbox.modules.storage.service import StorageService
from fetchbox.modules.system import (
    activity_router,
    backups_router,
    config_router,
    jobs_router,
    logs_router,
    themes,
)
from fetchbox.modules.system import jobs as system_jobs
from fetchbox.modules.system import router as system_router
from fetchbox.modules.system.activity import ActivityWriter
from fetchbox.modules.system.backups import Backups, sqlite_path
from fetchbox.modules.system.config import ConfigService
from fetchbox.modules.system.portable import Portable
from fetchbox.modules.system.reset import DataReset
from fetchbox.modules.system.service import register_core_checks
from fetchbox.modules.system.updates import UpdateChecker
from fetchbox.modules.trending import router as trending_router
from fetchbox.modules.watchlist import router as watchlist_router
from fetchbox.plugin import router as plugins_router
from fetchbox.providers import builtin as _builtin_providers  # noqa: F401 (registers them)
from fetchbox.security_headers import SecurityHeaders
from fetchbox.ui import STATIC_DIR, install_ui

API_PREFIX = "/api/v1"
log = structlog.get_logger("fetchbox.app")


# Every module router mounted under /api/v1. tests/test_route_scopes.py checks that this
# list accounts for every operation in the OpenAPI document.
API_ROUTERS: tuple[APIRouter, ...] = (
    auth_router.router,
    system_router.router,
    jobs_router.router,
    events_router.router,
    activity_router.router,
    logs_router.router,
    automation_router.router,
    automation_router.search_router,
    profiles_router.router,
    scoring_router.router,
    discovery_router.router,
    media_router.router,
    keep_router.router,
    versions_router.router,
    music_router.router,
    sources_router.router,
    sources_router.definitions_router,
    releases_router.router,
    releases_router.grabs_router,
    releases_router.rules_router,
    releases_router.upgrades_router,
    downloads_router.router,
    storage_router.router,
    library_router.router,
    integrations_router.router,
    watchlist_router.router,
    trending_router.router,
    requests_router.router,
    notifications_router.router,
    plugins_router.router,
    backups_router.router,
    config_router.router,
    themes.router,
)


def build_api_router() -> APIRouter:
    api = APIRouter(prefix=API_PREFIX)
    for r in API_ROUTERS:
        api.include_router(r)
    return api


def print_bootstrap_key(key: str) -> None:
    """Show the first-run key once, on stdout, bypassing logging (which redacts keys)."""
    bar = "=" * 72
    print(
        f"\n{bar}\n Fetchbox first run\n\n"
        f" API key 'default' (scope *), shown only once:\n\n   {key}\n\n"
        f" Set the admin password in the web UI, or: fetchbox reset-password\n{bar}\n",
        flush=True,
    )


def create_app(
    settings: Settings,
    *,
    job_handler_hooks: Sequence[Callable[[JobRunner], None]] = (),
    on_bootstrap_key: Callable[[str], None] = print_bootstrap_key,
    static_dir: Path | None = None,
) -> FastAPI:
    """`job_handler_hooks` let modules (and tests) register job handlers before start."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        from fetchbox.modules.profiles.trash import STORE as trash_guides

        trash_guides.data_dir = settings.data_dir  # (TRaSH Guides' newest, once updated)
        trash_guides.reset()
        from fetchbox.core.logbuffer import buffer

        buffer()  # the live logs page's recent lines (also when logging wasn't set up by serve)
        backups = Backups(settings.data_dir, settings.database_url)
        if sqlite_path(settings.database_url) is not None:
            # A restore staged by POST /backups/{id}/restore is applied now, before
            # anything opens the database; then a backup if a migration is due.
            restored = await asyncio.to_thread(backups.apply_pending)
            if restored:
                log.warning("backup.restored", backup_created_at=restored.get("created_at"),
                            app_version=restored.get("app_version"))  # fmt: skip
            if settings.run_migrations:
                pre = await asyncio.to_thread(backups.before_migrations)
                if pre is not None:
                    log.info("backup.pre_migration", backup=pre.id)
        if settings.run_migrations:
            await asyncio.to_thread(migrations.upgrade, settings.database_url)

        db = Database(settings.database_url)
        bus = EventBus()
        app.state.backups = backups
        jobs = JobRunner(db, bus)
        box, _created = load_secrets(settings.data_dir)
        state = AppState(
            data_dir=settings.data_dir,
            db=db,
            bus=bus,
            health=HealthRegistry(),
            providers=provider_registry,
            jobs=jobs,
            scheduler=Scheduler(db, jobs),
            secrets=box,
        )
        auth = AuthService(db, bus)
        app.state.auth = auth
        if (first_key := await auth.bootstrap()) is not None:
            on_bootstrap_key(first_key)

        profiles = ProfilesService(db, bus)
        await profiles.seed_defaults()
        app.state.profiles = profiles
        from fetchbox.modules.media.versions import VersionsService

        app.state.versions = VersionsService(db, bus, profiles=profiles)

        env = {}
        if settings.tmdb_api_key is not None:
            env["tmdb.api_key"] = settings.tmdb_api_key.get_secret_value()
        config = ConfigService(db, bus, box, env=env)
        await config.load()
        app.state.config = config
        discovery = DiscoveryService(config)
        app.state.discovery = discovery
        state.health.register("metadata", discovery.health, fix_url="/settings/metadata#tmdb")
        media = MediaService(db, bus, discovery, profiles)
        media.register_jobs(jobs, state.scheduler)
        app.state.media = media
        media.automatic = lambda: bool(config.current.search.automatic)
        from fetchbox.modules.media.localized import Localizer

        localizer = Localizer(db, discovery)  # titles in people's languages (not English)
        localizer.register(jobs, state.scheduler, bus)
        app.state.localizer = localizer
        music = MusicService(db, bus, jobs, media)
        music.config = config  # (the user's fanart.tv key)
        music.register_jobs(state.scheduler)
        app.state.music = music
        from fetchbox.modules.media.covers import Covers, Pictures

        app.state.covers = music.covers = Covers(settings.data_dir / "covers")  # (kept)
        app.state.pictures = Pictures(settings.data_dir / "pictures")  # (chosen ones, kept)
        from fetchbox.modules.media.youtube import MusicVideos

        app.state.music_videos = MusicVideos(settings.data_dir / "youtube", music)  # (kept)
        from fetchbox.modules.media.adding import Adds

        adds = Adds(jobs, media, music)  # adding any kind of title in the background
        adds.register()
        app.state.adds = adds
        sources = SourcesService(db, bus, box, provider_registry)
        await sources.sync_definitions(seed=settings.seed_indexers)
        app.state.sources = sources
        state.health.register("indexers", sources.health, fix_url="/settings/indexers")
        grabs = GrabsService(db, bus)
        app.state.grabs = grabs
        releases = ReleasesService(db, bus, grabs, media, profiles, config, sources)
        releases.album_tracks = lambda album_id: music.choose_edition(album_id, only_if_unset=True)
        app.state.releases = releases
        autosearch = AutoSearch(
            db,
            bus,
            jobs,
            releases=releases,
            grabs=grabs,
            media=media,
            sources=sources,
            config=config,
        )
        autosearch.register_jobs(state.scheduler)
        app.state.autosearch = autosearch
        from fetchbox.modules.trending.explore import Explore
        from fetchbox.modules.trending.popular import PopularLists
        from fetchbox.modules.trending.service import TrendingService

        app.state.popular = PopularLists(config, discovery, media)
        app.state.explore = Explore(discovery, media)
        app.state.explore.data_dir = settings.data_dir  # (the lists, saved for a restart)
        from fetchbox.modules.trending.person_music import PersonMusic

        # (the same person in movies and in Music: by id, through Wikidata)
        app.state.person_music = PersonMusic(app.state.explore, app.state.music)
        # (no TMDB key or Trakt: Popular is Explore's own first row, TVmaze's or Wikidata's)
        app.state.popular.explore = app.state.explore
        from fetchbox.modules.discovery.related import Related

        app.state.related = Related(discovery, media)  # (a title's series, sequels, spin-offs)
        from fetchbox.modules.discovery.collections import Collections

        app.state.collections = Collections(db, discovery, settings.data_dir)  # (complete them)
        app.state.related.music = music
        from fetchbox.modules.trending.shelves import Shelves

        app.state.shelves = Shelves(media)
        trending = TrendingService(db, jobs, sources, discovery, media, music)
        trending.register_jobs(state.scheduler)
        app.state.trending = trending
        from fetchbox.modules.trending.ready import Ready

        # (Downloadable marks on posters: the feeds Trending reads, and titles checked)
        app.state.ready = Ready(db, trending, releases, discovery)
        app.state.ready.explore = app.state.explore  # (without a key: its lists read first)
        downloads = DownloadsService(
            db,
            bus,
            box,
            provider_registry,
            jobs,
            sources,
            downloads_root=settings.downloads_dir,
            state_dir=settings.data_dir / "torrents",
            isolated=settings.torrent_isolated,
        )
        downloads.register_jobs()
        app.state.downloads = downloads
        # removing a title stops its downloads still under way
        media.before_remove = lambda tid, actor: downloads.stop_for_title(tid, actor=actor)
        app.state.versions.before_remove = lambda ids, actor: downloads.stop_for_items(
            ids, actor=actor
        )
        downloads.choose_files = music.skip_for  # songs wanted from an album: their files only
        releases.protocols = downloads.protocols
        uploads = settings.downloads_dir / "Torrents" / "Uploaded"
        downloads.uploads_dir = releases.uploads_dir = uploads

        async def seed_check(torrents: dict[str, tuple[str, ...]]) -> dict[str, int]:
            from fetchbox.modules.releases.torrents import live_seeders

            go, local = downloads.scrape_from()
            return await live_seeders(torrents, local=local) if go else {}

        releases.seed_check = seed_check
        storage = StorageService(
            db,
            bus,
            downloads_root=settings.downloads_dir,
            torrents_dir=settings.downloads_dir / "Torrents",
        )
        app.state.storage = storage
        library = LibraryService(db, bus, jobs, storage, downloads, profiles, media)
        library.music = music

        def music_naming() -> Any:
            from fetchbox.modules.library.music_files import Naming

            m = config.current.music
            return Naming(
                folder=m.folder,
                track=m.track,
                disc_folders=m.disc_folders,
                type_folders=m.type_folders,
            )

        library.music_naming = music_naming
        from fetchbox.modules.media.removing import Removes

        removes = Removes(jobs, media, library)  # removing titles (several: a job)
        removes.register()
        app.state.removes = removes
        library.subtitles = lambda: config.current.subtitles
        storage.register_jobs(jobs, state.scheduler, lambda: config.current.storage.recycle_days)
        backups_router.register(jobs, state.scheduler, backups)
        integrations = IntegrationsService(db, bus, box, provider_registry)
        notifications = NotificationsService(db, bus, box, provider_registry)
        notifications.public_only = lambda: config.current.network.block_private_webhooks
        app.state.notifications = notifications
        await notifications.desktop_once(settings.data_dir)  # (the desktop app: new versions)
        app.state.integrations = integrations
        library.server_folders = integrations.folder_ids  # (which film a folder holds)
        app.state.collections.on_server = integrations.have  # (what Plex has: had)
        app.state.collections.albums_on_server = integrations.albums

        # (a title an older Plex agent matched, an IMDb or TVDB id only: its TMDB id)
        async def find_title(source: str, value: str) -> Any:
            if source not in ("imdb", "tvdb"):
                return None
            return await discovery.provider().find_by_external_id(
                "imdb" if source == "imdb" else "tvdb", value
            )

        integrations.find_title = find_title
        from fetchbox.modules.trending.personal import Personal

        # (Explore's rows for you: what you watched, what's missing from your series)
        app.state.explore.personal = Personal(discovery, media, app.state.related, integrations)
        app.state.portable = Portable(db, box, provider_registry, config)
        app.state.updates = UpdateChecker()
        existing = ExistingLibrary(
            db, jobs, storage=storage, media=media, discovery=discovery, library=library
        )
        existing.music = ExistingMusic(db, music=music, profiles=profiles)
        existing.link_lookup = integrations.link  # Plex: which episode a file is
        existing.register_jobs(state.scheduler)
        library_check = LibraryCheck(db, bus, jobs, storage)
        library_check.register_jobs(state.scheduler)
        state.health.register(
            "library_files", library_check.health, fix_url="/settings/library#check"
        )
        app.state.library_check = library_check
        DeferredTags(db, bus, jobs).register_jobs()
        migrator = Migrator(
            db, jobs, storage=storage, media=media, profiles=profiles, library=library
        )
        migrator.music, migrator.music_import = music, existing.music
        migrator.register_jobs()
        app.state.migrator = migrator
        app.state.existing = existing
        adds.rescan = existing.rescan  # (a plugin title added with its folder there)
        from fetchbox.modules.library.outside import NotInFetchbox

        # (the Library's Not in Fetchbox: in your folders, or only on the media server)
        app.state.outside = NotInFetchbox(db, bus, existing, storage, discovery)
        app.state.outside.server_titles = integrations.titles
        library.register_jobs()
        app.state.library = library
        app.state.unlock = UnlockService(
            db, bus, library=library, grabs=grabs, autosearch=autosearch
        )
        await storage.seed(await library.seed())
        await storage.merge_duplicates()
        await storage.recover()

        activity_writer = ActivityWriter(db, bus)
        activity_writer.start()  # before anything else emits, so startup is logged
        app.state.activity = activity_writer
        app.state.reset = DataReset(
            db, bus, backups=backups, downloads=downloads, library=library,
            activity=activity_writer,
        )  # fmt: skip

        plugins = state.providers.load_entry_points()
        register_core_checks(state)
        # Replaces the core "bindings import" check with the running engine's state.
        state.health.register("torrent_engine", downloads.health, fix_url="/settings/downloads")
        state.health.register("storage", storage.health, fix_url="/settings/library")
        state.health.register("download_folder", downloads.folder_health, fix_url="/queue#unlinked")
        app.state.fb = state
        system_jobs.register(state)
        for hook in job_handler_hooks:
            hook(state.jobs)
        await state.jobs.start()
        # Engine and import before the scheduler: its run-at-start health check would
        # otherwise see the torrent engine "not running".
        await downloads.start()
        await library.start()
        await autosearch.start()
        await state.scheduler.start()
        # Plugins last: everything they work through is running
        from fetchbox.plugin.host import PluginHost
        from fetchbox.plugin.manager import PluginManager
        from fetchbox.plugin.services import Services

        plugin_host = PluginHost(
            db=db, bus=bus, scheduler=state.scheduler, data_dir=settings.data_dir,
            providers=state.providers,
            library_roots=lambda: _library_roots(storage),
            services=Services(library=library, media=media, jobs=jobs,
                              notifications=notifications, autosearch=autosearch),
        )  # fmt: skip
        app.state.plugins = PluginManager(
            db=db, box=box, host=plugin_host, data_dir=settings.data_dir,
            enabled=not settings.no_plugins, health=state.health,
        )  # fmt: skip
        await app.state.plugins.start()
        from fetchbox.plugin import autoupdate

        autoupdate.register(jobs, state.scheduler, app, db)  # (Fetchbox's and plugins')
        from fetchbox.plugin.titles import REFRESH_ALL, PluginTitles

        app.state.plugin_host = plugin_host  # (its running plugins' words: /plugins/translations)
        # a removed plugin's library folder: not checked or reported (Health) any more
        storage.kinds_in_use = lambda: (
            {"movie", "series", "music"}
            | {k for got in plugin_host.loaded.values() for k in got.kinds}
        )
        app.state.plugin_titles = PluginTitles(plugin_host, storage)
        adds.plugins = app.state.plugin_titles
        app.state.popular.plugins = app.state.plugin_titles
        app.state.shelves.plugins = app.state.plugin_titles
        from fetchbox.plugin.pipeline import SEARCH_MISSING, PluginPipeline

        pipeline = PluginPipeline(
            app.state.plugin_titles, sources=sources, grabs=grabs, library=library
        )
        app.state.plugin_pipeline = pipeline
        app.state.outside.plugins = app.state.plugin_titles  # (books, comics)
        pipeline.rules = lambda: config.current.rules
        pipeline.upgrades = lambda: config.current.search.upgrades
        library.plugin_import = pipeline.import_download
        app.state.existing.plugins = pipeline  # (Rescan folder, Library check: their files)
        library.plugin_namer = pipeline.name_for  # (Rename: their files, by their naming)
        library.plugin_folder = pipeline.folder_of  # (a title's folder, by its naming)
        autosearch.plugin_rss = pipeline.rss
        from fetchbox.plugin.trending import PluginTrending

        trending.plugins = PluginTrending(app.state.plugin_titles)

        @state.jobs.handler(SEARCH_MISSING)
        async def _search_missing(ctx: Any) -> dict[str, Any]:
            return await pipeline.search_missing(actor=Actor(type="system", id="plugins"))

        state.scheduler.define(
            ScheduleDef(
                name=SEARCH_MISSING,
                job_type=SEARCH_MISSING,
                every=timedelta(hours=6),
                description="Search for plugin media kinds' missing items",
            )
        )
        plugin_titles: PluginTitles = app.state.plugin_titles

        @state.jobs.handler(REFRESH_ALL, queue="net", max_attempts=1)
        async def _refresh_plugin_titles(ctx: Any) -> dict[str, Any]:
            return await plugin_titles.refresh_all(actor=Actor(type="system", id="plugins"))

        state.scheduler.define(
            ScheduleDef(
                name=REFRESH_ALL,
                job_type=REFRESH_ALL,
                every=timedelta(days=1),
                description="Read plugin media kinds' titles again: new items appear",
            )
        )
        from fetchbox.modules.watchlist.service import SYNC_JOB, WatchlistService

        watchlist = WatchlistService(
            db, bus, box, config, media, discovery, profiles, app.state.integrations
        )
        app.state.watchlist = watchlist
        adds.watchlist = watchlist  # (a watchlist item approved in the background)

        from fetchbox.modules.media_requests.service import EVERY as REQUESTS_EVERY
        from fetchbox.modules.media_requests.service import TICK_JOB, RequestsService

        requests = RequestsService(
            db, bus, media=media, music=app.state.music, profiles=profiles, config=config,
            library=app.state.library, integrations=app.state.integrations,
            discovery=discovery,
        )  # fmt: skip
        requests.versions = app.state.versions
        app.state.requests = requests
        if getattr(app.state, "plugin_titles", None) is not None:
            # requests for plugins' kinds (Comics, Books): which run, adding one's title
            plugin_titles = app.state.plugin_titles
            requests.plugin_kinds = lambda: [k for k, _, _ in plugin_titles.running()]

            async def _request_plugin(kind: str, ref: str, *, actor: Actor) -> Any:
                return await plugin_titles.add(kind, ref, actor=actor)

            requests.plugins_add = _request_plugin
        requests.register(jobs)  # (approving one whose title must be added: in the background)
        music.notify = requests.notify  # (a song added in the background that couldn't be)
        adds.notify = requests.notify
        from fetchbox.modules.compat.service import Compat

        app.state.compat = Compat(db)
        watchlist.requests = requests
        from fetchbox.modules.media_requests.delivery import Delivery

        requests.delivery = Delivery(app.state.notifications, config)
        requests.existing = app.state.existing
        requests.storage = app.state.storage
        requests.watchlist = watchlist
        from fetchbox.modules.media_requests.saving import SaveService

        saves = SaveService(db, bus)  # saving files to their device (Can save files)
        saves.on_saved = requests.saved
        requests.saves = saves
        app.state.saves = saves

        # keeping a title only for a while: until it's watched, or for some days
        from fetchbox.modules.media.keeping import EVERY as KEEP_EVERY
        from fetchbox.modules.media.keeping import JOB as KEEP_JOB
        from fetchbox.modules.media.keeping import KeepService

        keeping = KeepService(
            db, bus, media=media, library=app.state.library, downloads=app.state.downloads,
            integrations=app.state.integrations,
            grace_days=lambda: config.current.storage.keep_after_watched_days,
            remove_when_deleted=lambda: config.current.storage.keep_remove_when_deleted,
        )  # fmt: skip
        keeping.notify = requests.notify
        keeping.busy = saves.busy
        app.state.keeping = keeping
        adds.keeping = keeping

        @state.jobs.handler(KEEP_JOB, queue="net", max_attempts=1)
        async def _tick_keeping(ctx: Any) -> dict[str, Any]:
            return await keeping.tick()

        state.scheduler.define(
            ScheduleDef(
                name=KEEP_JOB,
                job_type=KEEP_JOB,
                every=KEEP_EVERY,
                description="Titles kept until watched (or for some days): delete what's "
                "been watched, a day after telling you (to the recycle folder)",
            )
        )

        from fetchbox.modules.notifications.digest import DIGEST_EVERY, DIGEST_JOB, compose

        @state.jobs.handler(DIGEST_JOB, queue="io", max_attempts=1)
        async def _weekly_digest(ctx: Any) -> dict[str, Any]:
            said = await compose(db, downloads=app.state.downloads, keeping=keeping)
            if said is None:
                return {"sent": False, "why": "nothing to say this week"}
            await bus.emit("digest.weekly", title=said[0], body=said[1])
            return {"sent": True}

        state.scheduler.define(
            ScheduleDef(
                name=DIGEST_JOB,
                job_type=DIGEST_JOB,
                every=DIGEST_EVERY,
                description="The weekly digest to the notification targets that chose it: "
                "what arrived, what's coming, what's stuck, what's leaving",
            )
        )

        @state.jobs.handler(TICK_JOB, queue="net", max_attempts=1)
        async def _tick_requests(ctx: Any) -> dict[str, Any]:
            return await requests.tick()

        state.scheduler.define(
            ScheduleDef(
                name=TICK_JOB,
                job_type=TICK_JOB,
                every=REQUESTS_EVERY,
                description="Requests: tell people what's arrived; remove what they asked "
                "for once its time is up (to the recycle folder)",
            )
        )

        @state.jobs.handler(SYNC_JOB, queue="net", max_attempts=1)
        async def _sync_watchlists(ctx: Any) -> dict[str, Any]:
            return await watchlist.sync()

        state.scheduler.define(
            ScheduleDef(
                name=SYNC_JOB,
                job_type=SYNC_JOB,
                every=timedelta(minutes=10),
                description="Read the Plex watchlists: what's new there is added",
            )
        )
        await state.scheduler.sync()
        if os.environ.get("FETCHBOX_DB_GUARD"):  # debug: report what blocks the loop
            from fetchbox.core import watchdog

            app.state.watchdog_stop = watchdog.start(asyncio.get_running_loop())

        log.info(
            "started",
            version=fetchbox.__version__,
            data_dir=str(settings.data_dir),
            bind=f"{settings.host}:{settings.port}",
            plugins=plugins,
        )
        await state.bus.emit("system.started", version=fetchbox.__version__)
        app.state.explore.warm()  # (Add's and Explore's rows, read in the background)
        app.state.shelves.warm(["music", *(k for k, _, _ in app.state.plugin_titles.running())])
        try:
            yield
        finally:
            await state.bus.emit("system.stopping")
            await app.state.explore.stop()
            await app.state.shelves.stop()
            await app.state.ready.stop()
            await app.state.collections.stop()
            if (stop := getattr(app.state, "watchdog_stop", None)) is not None:
                stop.set()
            await app.state.plugins.stop()
            await app.state.integrations.stop()
            await app.state.notifications.stop()
            await state.scheduler.stop()
            await state.jobs.stop(timeout=30)
            await autosearch.stop()
            await library.stop()
            await downloads.stop()  # saves the engine's resume data
            await activity_writer.stop()
            await auth.drain()
            await discovery.aclose()
            await localizer.aclose()
            await sources.aclose()
            await state.db.dispose()
            log.info("stopped")

    app = FastAPI(
        title="Fetchbox",
        version=fetchbox.__version__,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    install_error_handlers(app)
    app.add_middleware(SecurityHeaders)
    app.add_middleware(SessionCookieRenewal)
    from fetchbox.api_cors import ApiCors

    app.add_middleware(ApiCors)  # (outermost: a browser's "may I?" answered first)
    app.include_router(build_api_router())
    # (each harmless change marked in the API description: apps and assistants read it)
    from fetchbox.modules.auth.harmless import mark

    plain_openapi = app.openapi

    def marked_openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            app.openapi_schema = mark(plain_openapi())
        return app.openapi_schema

    app.openapi = marked_openapi  # type: ignore[method-assign]
    # Sonarr- and Radarr-compatible APIs (Bazarr, nzb360, LunaSea): before the web app's pages
    from fetchbox.modules.compat import router as compat_router

    app.include_router(compat_router.sonarr)
    app.include_router(compat_router.radarr)
    install_ui(app, static_dir or STATIC_DIR)
    return app


async def _library_roots(storage: Any) -> list[str]:
    """Every library folder: what a plugin with Library files may read."""
    return [d.path for d in await storage.destinations() if d.path]
