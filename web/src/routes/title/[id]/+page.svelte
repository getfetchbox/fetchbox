<script lang="ts">
	import { untrack } from 'svelte';
	import { liveReload, type LiveEvent } from '#lib/live.svelte.ts';
	import { dayText } from '#lib/days.ts';
	import { looksFor, server } from '#lib/serverWatch.svelte.ts';
	import { mediaHave, onServer } from '#lib/mediaHave.svelte.ts';
	import StatusIcon, { type StatusTone } from '#lib/StatusIcon.svelte';
	import { goneWhy, noHomeDate, notOutWords } from '#lib/PosterCard.svelte';
	import { sceneOrder } from '#lib/sceneOrder.ts';
	import { daysUntil, localDay } from '#lib/days.ts';
	import { localUrl } from '#lib/i18n/links.ts';
	import { srv, localKind } from '#lib/i18n/serverText.ts';
	import { i18n, tx  } from '#lib/i18n/index.svelte.ts';
	import { ask, askChoice, askText } from '#lib/dialogs.svelte.ts';
	import { titleName, shownPoster, titlePoster } from '#lib/i18n/titles.svelte.ts';
	import { afterNavigate, goto } from '$app/navigation';
	import AddPage, { type AddEmbed } from '../../add/+page.svelte';
	import PluginKindAdd, { type PluginAddEmbed } from '#lib/PluginKindAdd.svelte';
	import { forgetKeptTitle } from '#lib/libraryKept.ts';
	import { page } from '$app/state';
	import Badge from '#lib/Badge.svelte';
	import Path from '#lib/Path.svelte';
	import { ownProfiles } from '#lib/kinds.ts';
	import ReleasesDialog, { type ReleasesAsk, type ReleasesTab } from '#lib/ReleasesDialog.svelte';
	import FileInfoDialog, { type FileEntry, type FileInfoAsk, type FileInfoTab } from '#lib/FileInfoDialog.svelte';
	import VersionDialog, { type VersionAsk } from '#lib/VersionDialog.svelte';
	import RowMenu from '#lib/RowMenu.svelte';
	import Cover from '#lib/Cover.svelte';
	import PictureChooser from '#lib/PictureChooser.svelte';
	import Blurb from '#lib/Blurb.svelte';
	import { addInBackground, follow, forAWhile } from '#lib/addInBackground.ts';
	import CastList from '#lib/CastList.svelte';
	import BandPeople from '#lib/BandPeople.svelte';
	import Related, { type RelatedPick } from '#lib/Related.svelte';
	import Slides, { type Slide } from '#lib/Slides.svelte';
	import TrailerViewer, { youtubeId } from '#lib/TrailerViewer.svelte';
	import { fitting, small as smallPicture } from '#lib/imageSizes.ts';
	import { loads } from '#lib/loads.ts';
	import Section from '#lib/Section.svelte';
	import PluginBits, { pluginActions, runAction, type Act } from '#lib/PluginBits.svelte';
	import SaveFiles from '#lib/SaveFiles.svelte';
	import { ago, ApiError, bytes, del, duration, get, patch, post, postForm, put, type S, type Title } from '#lib/api.ts';

	const id = $derived(page.params.id ?? '');
	let title = $state<Title | null>(null);
	// how each file was placed in the library
	const LINK: Record<string, string> = $derived({ existing: tx.link_adopted, hardlink: tx.link_hardlinked, hardlink_or_copy: tx.link_hardlinked, hardlink_only: tx.link_hardlinked, copy: tx.link_copied, move: tx.link_moved, symlink: tx.link_symlinked });
	// its words in the reader's language (none in English, or until the server has them)
	let local = $state<S['TitleTextOut'] | null>(null);
	// fetched when the title or the language changes, not each time the title reloads
	// (every few seconds): only its id and kind are followed
	const textFor = $derived(title && title.kind !== 'music' ? `${title.id}:${i18n.lang}` : '');
	$effect(() => {
		const key = textFor;
		const [id, lang] = key.split(':');
		local = null;
		if (!key || lang === 'en') return;
		get<S['TitleTextOut']>(`/titles/${id}/text`, { language: lang })
			.then((t) => textFor === key && (local = t))
			.catch(() => {});
	});
	const epName = (season: number, e: { number: number; name?: string | null }) =>
		local?.episodes[`${season}:${e.number}`] ?? e.name;
	// What friends and family asked for of it: whose, how long it's kept; the admin's say
	let asks = $state<S['RequestOut'][]>([]);
	async function loadAsks() {
		const i = id;
		const got = await get<S['RequestOut'][]>('/requests', { title_id: i, state: 'approved' }).catch(() => [] as S['RequestOut'][]);
		if (i === id) asks = got;
	}
	$effect(() => {
		void id;
		loadAsks();
	});
	async function keepAsk(r: S['RequestOut'], action: 'forever' | 'extend' | 'shorten' | 'remove') {
		let days: number | null = null;
		if (action === 'extend' || action === 'shorten') {
			const got = await askText(action === 'extend' ? tx.keep_how_many_more : tx.remove_how_many_sooner, { ok: action === 'extend' ? tx.extend_word : tx.shorten_word });
			days = Number(got);
			if (got === null || !(days > 0)) return;
		}
		if (action === 'remove' && !(await ask(tx.remove_request_confirm(r.name), tx.delete, true))) return;
		try {
			await post(`/requests/${r.id}/keep`, { action, days });
			if (action === 'remove') {
				gone = true;
				forgetKeptTitle(id);
				leaveRemoved();
			}
			else await loadAsks();
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
	function keptText(r: S['RequestOut']): string {
		if (r.keep === 'forever') return tx.kept_for_good_lower;
		if (r.expires_at) {
			const d = daysUntil(r.expires_at);
			return d <= 0 ? tx.leaving_today_lower : tx.days_left_until(d, localDay(r.expires_at));
		}
		if (!r.available_at) return r.keep === 'days' ? tx.kept_days_once_here(r.keep_days) : tx.kept_until_watched_once_here;
		return tx.kept_until_watched_lower;
	}
	// The header's text, measured: the poster beside it is as tall (see .poster)
	let infoHeight = $state(0);
	let files = $state<S['FileOut'][]>([]);
	// where its files go (or went): its library folder and its own folder in there
	let folder = $state<S['TitleFolderOut'] | null>(null);
	let history = $state<S['HistoryOut'][]>([]);
	let profiles = $state<S['ProfileOut'][]>([]);
	let destinations = $state<S['DestinationOut'][]>([]);
	// the Choose a release window: what it lists releases for (the newest ask wins)
	let choosing = $state<ReleasesAsk | null>(null);
	// the File info window: what you have of something
	let fileInfo = $state<FileInfoAsk | null>(null);
	// versions: the title's (the main one first) and the extra versions' wanted items
	let versions = $state<S['VersionOut'][]>([]);
	let versionItems = $state<S['WantedOut'][]>([]);
	let versionAsk = $state<VersionAsk | null>(null);
	let versionAsks = 0; // which Add a version window is the newest
	let seasons = $state<S['SeasonOut'][]>([]);
	let open = $state<Record<number, boolean>>({});
	// seasons whose buttons are under their name (no room beside it): their tick box and
	// Search go on the buttons' line, the row's last, not its middle
	let stacked = $state<Record<number, boolean>>({});
	function lineUp(node: HTMLElement, n: number) {
		const check = () => {
			const acts = node.querySelector('.season-acts');
			const label = node.querySelector('.season-label');
			const under = !!acts && !!label && acts.getBoundingClientRect().top >= label.getBoundingClientRect().bottom - 1;
			if (!!stacked[n] !== under) stacked = { ...stacked, [n]: under };
		};
		const ro = new ResizeObserver(check);
		ro.observe(node);
		return { destroy: () => ro.disconnect() };
	}
	let albums = $state<S['AlbumOut'][]>([]);
	let openAlbum = $state<Record<string, boolean>>({});
	// Pictures from TMDB, when it has them: a scene behind the header, a frame per episode.
	// Fetched once per title (not with the 5-second refresh); nothing waits for them.
	let backdrop = $state<string | null>(null);
	// From TMDB too: tagline, rating, certification, cast, trailer, season posters
	let playing = $state<S['Video'][] | null>(null); // the trailers shown over the page (the title's, or a season's)
	// an artist's YouTube link (where a film's Trailer is): their channel, else a search
	let youtube = $state<{ id: string; url: string } | null>(null);
	let youtubeAsked = ''; // (once a title: its page is read again every few seconds)
	$effect(() => {
		const t = title;
		if (t?.kind !== 'music' || youtubeAsked === t.id) return;
		const id = (youtubeAsked = t.id);
		const ask = { what: 'page', artist: t.name, artist_mbid: t.mbid ?? '' };
		get<S['YouTubeOut']>('/music/youtube', ask)
			.then((r) => (youtube = { id, url: r.page ?? r.search }))
			.catch(() => {});
	});
	// an artist who's also in movies and shows (the same person on TMDB, by id through
	// Wikidata): their page of those, a button beside YouTube's; none found: no button
	let filmPerson = $state<{ id: string; tmdb: number } | null>(null);
	let filmAsked = '';
	$effect(() => {
		const t = title;
		if (t?.kind !== 'music' || !t.mbid || filmAsked === t.id) return;
		const id = (filmAsked = t.id);
		get<S['ArtistPersonOut']>(`/trending/explore/artist/${t.mbid}/person`)
			.then((r) => (filmPerson = r.tmdb_id ? { id, tmdb: r.tmdb_id } : null))
			.catch(() => {});
	});
	let extra = $state<{ tagline?: string | null; rating?: number | null; certification?: string | null; cast: S['CastMember'][]; trailer_url?: string | null; trailers?: S['Video'][]; credits?: S['Credit'][] }>({ cast: [] });
	let seasonPosters = $state<Record<number, string>>({});
	let seasonTrailers = $state<Record<number, S['Video'][]>>({}); // each season's (its ▶)
	let stills = $state<Record<string, string>>({});
	let picturesFor = '';
	// Its pictures as a row above the cast (or its albums, its issues) that opens slides:
	// a movie's or show's scenes, then every kind's other pictures (other posters, the
	// artist's photos and album covers, issue covers, editions). Never waited for.
	let scenes = $state<string[]>([]);
	let others = $state<string[]>([]);
	let othersFor = '';
	let viewingPic = $state<number | null>(null);
	$effect(() => {
		const t = title;
		if (!t || t.id === othersFor) return;
		othersFor = t.id;
		others = [];
		get<S['PicturesOut']>(`/titles/${t.id}/pictures`)
			.then((p) => othersFor === t.id && (others = p.options.map((o) => o.url)))
			.catch(() => {});
	});
	const pictureRow = $derived.by((): Slide[] => {
		if (!title) return [];
		const shown = local?.poster_url ?? titlePoster(title);
		const out: Slide[] = [];
		scenes.forEach((url, i) => {
			if (url && !out.some((o) => o.url === url)) out.push({ url, alt: tx.scene_of(i + 1, scenes.length) });
		});
		for (const url of others) if (url && url !== shown && !out.some((o) => o.url === url)) out.push({ url, alt: title.name });
		return out; // (scenes first, then its other posters: all of them)
	});
	$effect(() => {
		const t = title;
		if (!t || !t.tmdb_id || (t.kind !== 'movie' && t.kind !== 'series')) return;
		const lang = i18n.lang;
		const key = `${t.kind}:${t.tmdb_id}:${lang}`;
		if (key === picturesFor) return;
		picturesFor = key;
		backdrop = null;
		stills = {};
		scenes = [];
		extra = { cast: [] };
		seasonPosters = {};
		seasonTrailers = {};
		const path = t.kind === 'movie' ? `/discovery/movies/${t.tmdb_id}` : `/discovery/series/${t.tmdb_id}`;
		get<S['MovieDetail'] | S['SeriesDetail']>(path, lang === 'en' ? undefined : { language: lang })
			.then((d) => {
				if (picturesFor !== key) return;
				backdrop = d.backdrop_urls?.[0] ?? null;
				scenes = sceneOrder(d.backdrop_urls);
				extra = { tagline: d.tagline, rating: d.rating, certification: d.certification, cast: d.cast ?? [], trailer_url: d.trailer_url, trailers: d.trailers ?? [], credits: d.credits ?? [] };
				const sp: Record<number, string> = {};
				for (const season of 'seasons' in d ? d.seasons : []) if (season.poster_url) sp[season.number] = season.poster_url;
				seasonPosters = sp;
				const st: Record<number, S['Video'][]> = {};
				for (const season of 'seasons' in d ? d.seasons : []) if (season.trailers?.length) st[season.number] = season.trailers;
				seasonTrailers = st;
				const got: Record<string, string> = {};
				for (const season of 'seasons' in d ? d.seasons : [])
					for (const ep of season.episodes ?? []) if (ep.still_url) got[`${ep.season}:${ep.number}`] = ep.still_url;
				stills = got;
			})
			.catch(() => {});
	});
	// an artist's fanart.tv artwork (only with the user's own fanart.tv key: Settings >
	// Posters & info): a wide picture behind the header, as a film's scene, its other
	// pictures in the row of pictures, and their albums' discs beside the covers
	let albumArt = $state<Record<string, S['AlbumArtOut']>>({});
	let fanartBehind = $state(false); // (the header's picture is fanart.tv's: credited)
	let artFor = '';
	$effect(() => {
		const t = title;
		if (t?.kind !== 'music' || !t.mbid || artFor === t.id) return;
		const id = (artFor = t.id);
		backdrop = null;
		scenes = [];
		albumArt = {};
		fanartBehind = false;
		get<S['ArtOut']>('/music/art', { artist: t.mbid })
			.then((r) => {
				if (artFor !== id || !r.on) return;
				backdrop = r.background ?? null;
				fanartBehind = !!r.background;
				scenes = r.backgrounds ?? [];
				albumArt = r.albums ?? {};
			})
			.catch(() => {});
	});
	// Open in Plex (Jellyfin, Emby): only when a media server has it (asked once per title)
	let watchAt = $state<S['MediaLinkOut'] | null>(null);
	const serverApp = $derived(watchAt?.app || 'Plex'); // Plex, Jellyfin or Emby
	let linkFor = '';
	$effect(() => {
		const t = title;
		if (!t || !['movie', 'series', 'music'].includes(t.kind)) return;
		// only once there's something of it to watch (asked again when that changes)
		const have = t.wanted[0]?.state === 'acquired' || (t.episodes?.acquired ?? 0) > 0 || (t.albums?.acquired ?? 0) > 0;
		const key = `${t.id}:${have}`;
		if (linkFor === key) return;
		linkFor = key;
		if (!have) {
			watchAt = null;
			return;
		}
		watchAt = null;
		const q: Record<string, string | number> = { kind: t.kind, name: t.name };
		if (t.year) q.year = t.year;
		if (t.tmdb_id) q.tmdb_id = t.tmdb_id;
		if (t.imdb_id) q.imdb_id = t.imdb_id;
		if (t.tvdb_id) q.tvdb_id = t.tvdb_id;
		if (t.mbid) q.mbid = t.mbid;
		get<S['MediaLinkOut'] | null>('/media-servers/link', q)
			.then((l) => linkFor === key && (watchAt = l))
			.catch(() => {});
	});
	// The backdrop runs the page's full width: the width it shows, measured (100vw would
	// include a vertical scrollbar, as on Windows, and the page would scroll sideways)
	$effect(() => {
		const root = document.documentElement;
		const measure = () => root.style.setProperty('--page-width', `${root.clientWidth}px`);
		measure();
		const watch = new ResizeObserver(measure);
		watch.observe(root);
		return () => {
			watch.disconnect();
			root.style.removeProperty('--page-width');
		};
	});
	// where the poster goes: Plex when you have it there, else TMDB (not once TMDB no longer
	// has it: its page there is gone)
	const posterHref = $derived(
		watchAt?.url ??
			(title?.tmdb_id && !title.gone && (title.kind === 'movie' || title.kind === 'series')
				? localUrl(`https://www.themoviedb.org/${title.kind === 'series' ? 'tv' : 'movie'}/${title.tmdb_id}`)
				: null)
	);
	// an episode you have, where Plex has it: its page there
	const plexEp = (season: number, e: S['EpisodeOut']) =>
		e.wanted.state === 'acquired' ? watchAt?.episodes?.[`${season}:${e.number}`] : undefined;
	// The ⋯ menu: closes once something in it is chosen
	let menuOpen = $state(false);
	let picking = $state(false); // Change picture
	let pickingWide = $state(false); // Change background
	// behind the header: the wide picture chosen (Fetchbox's copy, its own address under it in
	// case the copy can't be had), else its sources'
	const behind = $derived(
		title?.background_copy && title.background_url
			? `url("${title.background_copy}"), url("${title.background_url}")`
			: backdrop
				? `url("${backdrop}")`
				: null
	);
	// an artist: what Wikipedia says, in the reader's language where it has an article
	const about = $derived(title?.kind === 'music' ? (title.about?.[i18n.lang] ?? title.about?.en ?? null) : null);
	// …opening leftwards when there's no room for it on the right (a phone)
	$effect(() => {
		if (!menuOpen) return;
		requestAnimationFrame(() => {
			const menu = document.querySelector<HTMLElement>('details.more[open] > .menu');
			if (!menu) return;
			menu.classList.remove('flip');
			const room = document.documentElement.clientWidth;
			if (menu.getBoundingClientRect().right > room - 4) menu.classList.add('flip');
		});
	});
	// …and when you click anywhere else, or press Escape
	$effect(() => {
		if (!menuOpen) return;
		const outside = (e: PointerEvent) => {
			if (!(e.target instanceof Element) || !e.target.closest('details.more')) menuOpen = false;
		};
		const escape = (e: KeyboardEvent) => {
			if (e.key === 'Escape') menuOpen = false;
		};
		document.addEventListener('pointerdown', outside);
		document.addEventListener('keydown', escape);
		return () => {
			document.removeEventListener('pointerdown', outside);
			document.removeEventListener('keydown', escape);
		};
	});
	const pick = (fn: () => unknown) => () => {
		menuOpen = false;
		fn();
	};
	let editions = $state<Record<string, S['EditionOut'][]>>({});
	let showKinds = $state<Record<string, boolean>>({});
	let error = $state('');
	let message = $state('');
	$effect(() => {
		if (!message) return;
		const t = setTimeout(() => (message = ''), 8000);
		return () => clearTimeout(t);
	});
	let busy = $state('');
	let saving = $state(false); // (Save a copy's dialog open)
	// Plugins' actions for one episode (none when no plugin offers any)
	let itemActions = $state<Act[]>([]);
	$effect(() => {
		pluginActions().then((a) => (itemActions = a.filter((x) => x.on === 'item')));
	});
	// only the ones for this kind of title (Subtitles: movies and shows, not comics)
	const forHere = (a: Act) => !a.kinds || (!!title && a.kinds.includes(title.kind));
	const itemActionsHere = $derived(itemActions.filter(forHere));
	// a season's (a group's): beside its Choose a release
	let groupActions = $state<Act[]>([]);
	$effect(() => {
		pluginActions().then((a) => (groupActions = a.filter((x) => x.on === 'group')));
	});
	const groupActionsHere = $derived(groupActions.filter(forHere));
	// A plugin's button on a row: its result in a notice at the bottom of the screen, seen
	// wherever on the page it was pressed
	let toast = $state('');
	let toastTimer: ReturnType<typeof setTimeout> | undefined;
	async function runItem(a: Act, item: string) {
		clearTimeout(toastTimer);
		toast = tx.action_working(srv(a.label));
		try {
			toast = await runAction(a, item);
			await load(); // its files and history, as the plugin left them
		} catch (e) {
			toast = e instanceof ApiError ? e.message : String(e);
		}
		toastTimer = setTimeout(() => (toast = ''), 10000);
	}
	// Change: another folder for it (full path), moving what's there or not
	let editingFolder = $state(false);
	// The poster's height follows the header's text, but not the folder form: opening it
	// (Change) would otherwise make the poster grow
	let posterHeight = $state(0);
	$effect(() => {
		if (!editingFolder) posterHeight = infoHeight;
	});
	let newFolder = $state('');
	let moveFiles = $state(true);

	async function saveFolder(e: SubmitEvent) {
		e.preventDefault();
		busy = 'folder';
		error = '';
		try {
			const r = await put<S['FolderChangeOut']>(`/titles/${id}/folder`, { path: newFolder.trim(), move: moveFiles });
			editingFolder = false;
			message = r.failed.length
				? tx.folder_changed_some_failed(r.moved, r.failed.length, r.failed[0].error)
				: r.moved
					? tx.folder_changed_moved(r.moved)
					: tx.folder_changed_new;
			await load();
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			busy = '';
		}
	}

	const series = $derived(title?.kind === 'series');
	const music = $derived(title?.kind === 'music');
	// A plugin media kind's title (a comic series): its items, as the plugin listed them
	// its series (after its cast): one in the library opens its page, another Add's dialog
	function pickRelated(p: RelatedPick) {
		const t = title;
		if (!t) return;
		const id = p.video?.title_id ?? p.hit?.title_id ?? p.artist?.title_id;
		if (id) return void goto(`/title/${id}`);
		// another: Add's dialog for it, here (closing it: still here; added: told, still here)
		if (p.video) addEmbed = { open: { kind: p.video.kind === 'series' ? 'series' : 'movie', tmdbId: p.video.tmdb_id }, onclose: () => (addEmbed = null), onadded };
		else if (p.artist) addEmbed = { open: { kind: 'music', artist: p.artist.name, mbid: p.artist.mbid }, onclose: () => (addEmbed = null), onadded };
		else if (p.hit && pluginKind) pluginEmbed = { open: p.hit, onclose: () => (pluginEmbed = null), onadded };
		else if (p.hit) void goto(`/add?plugin=${encodeURIComponent(t.kind)}&q=${encodeURIComponent(p.hit.name)}`);
	}
	let addEmbed = $state<AddEmbed | null>(null);
	let pluginEmbed = $state<PluginAddEmbed | null>(null);
	let pluginKind = $state<S['MediaKindOut'] | null>(null);
	let relatedAgain = $state(0); // (added one: the row's chips again)
	let addedLink = $state<string | null>(null);
	function onadded(titleId: string | null, name: string) {
		clearTimeout(toastTimer);
		toast = titleId ? tx.added_name(name) : tx.adding_name(name);
		addedLink = titleId ? `/title/${titleId}` : null;
		relatedAgain++;
		toastTimer = setTimeout(() => ((toast = ''), (addedLink = null)), 10000);
	}
	// where this page was opened from (another of Fetchbox's pages): removing it goes back
	// there (the Library where you were, the Calendar...); opened directly: the Library
	let cameFrom = false;
	afterNavigate((n) => {
		if (n.from && n.from.url.pathname !== n.to?.url.pathname) cameFrom = true;
		else if (!n.from) cameFrom = false;
	});
	function leaveRemoved() {
		if (cameFrom) window.history.back();
		else void goto('/');
	}
	const pluginTitle = $derived(!!title && !['movie', 'series', 'music'].includes(title.kind));
	let pluginItems = $state<S['PluginItemOut'][]>([]);
	let itemWord = $state('item'); // the kind's word for them: "issue"
	let kindWord = $state(''); // the kind's name ("Books": "Related books")
	$effect(() => {
		if (pluginTitle && title)
			get<S['MediaKindOut'][]>('/plugins/kinds')
				.then((ks) => {
					const k = ks.map(localKind).find((k) => k.id === title?.kind);
					itemWord = k?.levels.at(-1) ?? 'item';
					kindWord = k?.name ?? '';
					pluginKind = k ?? null;
				})
				.catch(() => {});
	});
	$effect(() => {
		if (pluginTitle && title) get<S['PluginItemOut'][]>(`/plugins/titles/${title.id}/items`).then((x) => (pluginItems = x)).catch(() => {});
	});
	// read again in the background (its source asked there), followed while it's quick
	const refreshPlugin = () => act('refresh', async () => {
		const done = await addInBackground(`/plugins/titles/${id}/refresh`, {}, title?.name ?? '', forAWhile());
		if ('failed' in done) throw new ApiError(0, done.failed);
		pluginItems = await get<S['PluginItemOut'][]>(`/plugins/titles/${id}/items`);
	});
	// Movies and TV: read again from TMDB in the background (its details, its episodes and
	// their descriptions), followed while it's quick; the page shows it when it's done
	const refreshTitle = () => act('refresh', async () => {
		const done = await addInBackground(`/titles/${id}/refresh`, {}, title?.name ?? '', forAWhile());
		if ('failed' in done) throw new ApiError(0, done.failed);
		await load();
	});
	// Which of the kind's qualities this title takes, and when it's good enough
	let pq = $state<S['TitleQualities'] | null>(null);
	$effect(() => {
		if (pluginTitle && title) get<S['TitleQualities']>(`/plugins/titles/${title.id}/qualities`).then((q) => (pq = q)).catch(() => {});
	});
	const savePq = () => act('qualities', async () => {
		if (pq) pq = await put<S['TitleQualities']>(`/plugins/titles/${id}/qualities`, { qualities: pq.qualities, cutoff: pq.cutoff });
		message = tx.saved_plain;
	});
	const togglePq = (q: string, on: boolean) => {
		if (!pq) return;
		const set = on ? [...pq.qualities, q] : pq.qualities.filter((x) => x !== q);
		const qualities = pq.available.filter((x) => set.includes(x));
		pq = { ...pq, qualities, cutoff: qualities.includes(pq.cutoff) ? pq.cutoff : (qualities[0] ?? pq.cutoff) };
	};
	// Search all missing, or the items given: what happened, said beside the button
	let searchNote = $state('');
	const plural = (n: number, w: string) => tx.counted(n, w);
	const searchPlugin = (itemIds: string[] | null = null) =>
		act('search', async () => {
			searchNote = '';
			const r = await post<S['PluginSearchOut']>(`/plugins/titles/${id}/search`, itemIds ? { item_ids: itemIds } : {});
			searchNote = !r.searched
				? tx.nothing_to_search_item(itemWord)
				: r.grabbed
					? tx.searched_grabbed(plural(r.searched, itemWord), r.grabbed)
					: r.results
						? tx.searched_none_fitting(plural(r.searched, itemWord), r.results, itemWord)
						: tx.searched_nothing(plural(r.searched, itemWord));
			pluginItems = await get<S['PluginItemOut'][]>(`/plugins/titles/${id}/items`);
		});
	const monitorAll = (on: boolean) =>
		act('monitor', async () => {
			await put(`/plugins/titles/${id}/monitored`, { monitored: on });
			pluginItems = await get<S['PluginItemOut'][]>(`/plugins/titles/${id}/items`);
		});
	const monitorItem = (i: S['PluginItemOut'], on: boolean) =>
		act('monitor', async () => {
			await patch(`/wanted/${i.id}`, { monitored: on });
			pluginItems = await get<S['PluginItemOut'][]>(`/plugins/titles/${id}/items`);
		});
	const wanted = $derived(series || music ? null : (title?.wanted[0] ?? null));

	// the title isn't there (removed, here or in another tab or window): said plainly, and
	// not asked for again every few seconds
	let gone = $state(false);
	async function load() {
		if (gone) return;
		const asked = id;
		try {
			const [t, f, h] = await Promise.all([
				get<Title>(`/titles/${id}`),
				get<S['FileOut'][]>(`/titles/${id}/files`),
				get<S['HistoryPage']>(`/titles/${id}/history`, { limit: 50 })
			]);
			title = t;
			files = f;
			history = h.items;
			if (t.kind === 'movie' || t.kind === 'series') {
				const v = await get<S['VersionsOut']>(`/titles/${id}/versions`);
				versions = v.versions;
				versionItems = v.items;
			}
			get<S['TitleFolderOut']>(`/titles/${id}/folder`)
				.then((x) => (folder = x))
				.catch(() => (folder = null)); // no library folder for its kind yet
			if (t.kind === 'music') albums = await get<S['AlbumOut'][]>(`/titles/${id}/albums`);
			if (t.kind === 'series') {
				seasons = await get<S['SeasonOut'][]>(`/titles/${id}/episodes`);
				if (Object.keys(open).length === 0) {
					// open the newest season with something to do, else the newest
					const regular = seasons.filter((x) => x.number > 0);
					const todo = [...regular].reverse().find((x) => x.episodes.some((e) => e.wanted.state !== 'acquired' && e.wanted.monitored));
					const pick = todo ?? regular[regular.length - 1];
					if (pick) open = { [pick.number]: true };
				}
			}
		} catch (e) {
			if (asked !== id) return; // (another title's page meanwhile: not its error)
			if (e instanceof ApiError && e.status === 404) {
				gone = true;
				title = null;
				error = '';
				return;
			}
			error = e instanceof ApiError ? e.message : String(e);
		}
	}

	// what changes this page: its title's own events, and the downloads, imports and grabs
	// that bring it files (theirs don't always say which title; a burst reloads once); its
	// title removed (here, in another tab): said at once
	const LIVE = ['title.*', 'wanted.*', 'search.*', 'release.*', 'upgrade.*', 'album.*', 'download.*', 'import.*', 'file.*', 'library.*'];
	const ofThisTitle = (e: LiveEvent): boolean => {
		if (e.type === 'download.progress') return false; // (this page shows no percentages)
		if (e.subject?.type === 'title') return e.subject.id === id;
		const t = e.data.title_id;
		return typeof t === 'string' ? t === id : true;
	};
	$effect(() => {
		void id; // (only another title runs this again: not what loading reads or sets)
		untrack(() => {
			gone = false;
			error = '';
			load();
		});
		get<S['ProfileOut'][]>('/quality-profiles').then((p) => (profiles = p));
		get<S['DestinationOut'][]>('/destinations').then((d) => (destinations = d));
		return liveReload(LIVE, load, {
			fallbackMs: 5000,
			when: (e) => {
				if (e.type === 'title.removed' && e.subject?.id === id) {
					gone = true;
					title = null;
					return false;
				}
				return ofThisTitle(e);
			}
		});
	});

	// How long it's kept (for good; until watched; some days), and what's on its way to
	// being deleted: a day's warning in the bell, then its files to the recycle folder
	let keep = $state<S['KeepOut'] | null>(null);
	let keepFor = '';
	$effect(() => {
		if (!title || keepFor === id) return;
		keepFor = id;
		loadKeep();
	});
	async function loadKeep() {
		try {
			keep = await get<S['KeepOut']>(`/titles/${id}/keep`);
		} catch {
			keep = null;
		}
	}
	const keepItems = $derived(new Map((keep?.items ?? []).map((i) => [i.wanted_item_id, i])));
	const onTheWay = $derived((keep?.items ?? []).filter((i) => !i.deleted_at && i.expires_at).sort((a, b) => Date.parse(a.expires_at!) - Date.parse(b.expires_at!)));
	const keepValue = $derived(keep ? (keep.mode === 'days' ? String(keep.days) : keep.mode) : 'forever');
	function deletingWhen(iso: string): string {
		const d = daysUntil(iso);
		return d <= 0 ? tx.deleting_today : d === 1 ? tx.deleting_tomorrow : tx.deleting_in_days(d);
	}
	/** An item on its way to being deleted: when (beside its status). */
	function keptLabel(wantedId: string): string {
		const k = keepItems.get(wantedId);
		return k && !k.deleted_at && k.expires_at ? deletingWhen(k.expires_at) : '';
	}
	/** An item watch-once deleted: its status, in place of Missing or Not monitored (it's
	 *  no longer wanted, as asked). */
	function keptGone(wantedId: string): string {
		const k = keepItems.get(wantedId);
		if (!k?.deleted_at) return '';
		return k.watched_at ? tx.watched_not_kept : tx.not_kept;
	}
	const setKeep = (v: string) =>
		act('keep', async () => {
			const body = v === 'forever' || v === 'watched' ? { mode: v } : { mode: 'days', days: Number(v) };
			keep = await put<S['KeepOut']>(`/titles/${id}/keep`, body);
		});
	const extendKeep = (days: number) =>
		act('keep', async () => {
			keep = await post<S['KeepOut']>(`/titles/${id}/keep/extend`, { days });
		});
	async function deleteKeptNow() {
		if (!(await ask(tx.delete_kept_confirm(title?.name ?? '', serverApp), tx.delete, true))) return;
		await act('keep', async () => {
			keep = await post<S['KeepOut']>(`/titles/${id}/keep/delete`, {});
			await load();
		});
	}

	async function act(name: string, fn: () => Promise<unknown>, done?: string) {
		busy = name;
		error = '';
		message = '';
		try {
			await fn();
			if (done) message = done;
			await load();
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = '';
		}
	}

	const searchNow = () =>
		act('search', () => post(`/titles/${id}/search`), tx.searching_every_indexer_grab);
	// What you have of an item (its file's quality and size), for the window's top line
	const haveLine = (wid: string): string | undefined => {
		const f = files.find((x) => (x.wanted_item_ids ?? []).includes(wid));
		return f ? tx.you_have_it(f.quality.name, bytes(f.size)) : undefined;
	};
	// what Choose a release lists for something: the indexers' releases for it, and Upload
	// torrent judging yours for the same thing
	const rel = (q: Record<string, string | number | null | undefined>) => ({
		load: () => get<S['InteractiveOut']>('/releases', Object.fromEntries(Object.entries(q).filter(([, v]) => v != null)) as Record<string, string | number>),
		upload: (form: FormData) => {
			for (const [k, v] of Object.entries(q)) if (v != null) form.set(k, String(v));
			return postForm<S['InteractiveOut']>('/releases/upload', form);
		}
	});
	// (Choose a release on a song: just it taken from the album chosen)
	let grabSongs = $state<string[] | null>(null);
	const choose = (what: string, r: Pick<ReleasesTab, 'load' | 'upload'>, more: Partial<ReleasesAsk> = {}, songs: string[] | null = null) => {
		grabSongs = songs;
		choosing = { heading: tx.choose_a_release_for(what), ...r, ...more };
	};
	const releasesFor = (w: { id: string; version_id?: string | null }): ReleasesTab => ({
		label: resOf(w.version_id),
		have: haveLine(w.id),
		...rel({ wanted_item_id: w.id })
	});
	const interactive = () => {
		const extras = extrasFor(null);
		choose(title?.name ?? '', rel({ wanted_item_id: wanted!.id }), {
			have: haveLine(wanted!.id),
			tabs: extras.length ? [releasesFor(wanted!), ...extras.map(releasesFor)] : undefined
		});
	};
	// a series as a whole: complete-series and season packs, for every episode still to get
	const chooseTitle = () => {
		if (title?.kind === 'movie') return interactive();
		const main: ReleasesTab = { label: mainRes, ...rel({ title_id: id }), best: { hint: tx.best_for_show, run: searchNow } };
		const tabs: ReleasesTab[] = extraVersions.map((v) => ({ label: v.resolution, ...rel({ title_id: id, version_id: v.id }) }));
		choose(title?.name ?? '', main, { best: main.best, tabs: tabs.length ? [main, ...tabs] : undefined });
	};
	const pad = (n: number) => String(n).padStart(2, '0');
	const seasonName = (n: number) => (n === 0 ? tx.specials : tx.season_n(n));
	const epCode = (sn: number, e: S['EpisodeOut']) => `S${pad(sn)}E${pad(e.number)}`;
	const chooseSeason = (n: number) => {
		const main: ReleasesTab = { label: mainRes, ...rel({ title_id: id, season: n }), best: { hint: tx.best_for_season, run: () => searchSeason(n) } };
		const x = seasons.find((s) => s.number === n);
		const tabs: ReleasesTab[] = x
			? seasonVersions(x).map(({ v }) => ({ label: v.resolution, ...rel({ title_id: id, season: n, version_id: v.id }) }))
			: [];
		choose(seasonName(n), main, { best: main.best, tabs: tabs.length ? [main, ...tabs] : undefined });
	};
	const chooseEpisode = (sn: number, e: S['EpisodeOut']) => {
		const extras = extrasFor(e.id);
		choose(`${epCode(sn, e)}${e.name ? ` ${e.name}` : ''}`, rel({ wanted_item_id: e.wanted.id }), {
			have: haveLine(e.wanted.id),
			tabs: extras.length ? [releasesFor(e.wanted), ...extras.map(releasesFor)] : undefined
		});
	};
	// a plugin kind's item (an issue, a book): every release for it, to choose one
	const itemLabel = (i: S['PluginItemOut']) => [i.number != null ? `#${i.number}` : '', i.name ?? ''].filter(Boolean).join(' · ');
	const chooseItem = (i: S['PluginItemOut']) =>
		choose(itemLabel(i), { load: () => get<S['InteractiveOut']>(`/plugins/titles/${id}/releases`, { wanted_item_id: i.id }) }, { have: haveLine(i.id) });
	// (one that can't start throws: the window says why, and stays open to pick another)
	const grab = async (r: S['ReleaseOut'], result: S['InteractiveOut']) => {
		busy = 'grab';
		error = message = '';
		try {
			const item = result.wanted_item_id;
			await post('/grabs', {
				release_id: r.release_id,
				...(item ? { wanted_item_ids: [item] } : {}),
				...(grabSongs ? { songs: grabSongs } : {}),
				allow_rejected: !r.accepted
			});
			choosing = null;
			message = tx.grabbed_title(r.candidate.title);
			await load().catch(() => {});
		} finally {
			busy = '';
		}
	};
	// Download a different release: the one you have blocklisted, its files recycled, the
	// best other one fetched (a movie, an episode, a whole season, an album, an item)
	const differentRelease = async (name: string, path: string) => {
		if (!(await ask(tx.different_release_confirm(name), tx.download_a_different_release, true))) return;
		act('redownload', () => post(path), tx.looking_for_a_different_release(name));
	};

	// ---- File info ----
	const BUSY_STATES = ['grabbed', 'downloading', 'importing'];
	const busyItem = (state: string) => BUSY_STATES.includes(state);
	const filesOf = (wid: string) => files.filter((f) => (f.wanted_item_ids ?? []).includes(wid));
	// what a downloaded item has and what it's after: "Has HDTV 1080p · looking for WEB
	// 1080p" (the top of its list), or "· done upgrading"; nothing for a list that doesn't
	// swap copies. Its version's list (the main one's: the title's)
	function goalNote(w: S['WantedOut'] | null | undefined): string {
		if (!w || w.state !== 'acquired' || !title) return '';
		const pid = w.version_id ? versions.find((v) => v.id === w.version_id)?.profile_id : title.profile_id;
		const p = profiles.find((x) => x.id === pid);
		const f = filesOf(w.id)[0];
		if (!p || !f) return '';
		const q = String(f.quality.name);
		const tier = p.ladder.find((t) => t.qualities.includes(q));
		const have = tier && !tier.qualities.every((x) => x === 'Unknown' || x === 'Unknown-Audio') ? tier.name : q;
		if (w.cutoff_met) return tx.has_done_upgrading(have);
		return p.upgrade_allowed && server.upgrades !== 'off' && server.automaticSearch ? tx.has_looking_for(have, p.cutoff) : '';
	}
	// an episode's items still looking for better, each said (its version's resolution first
	// when it has others)
	const lookingNotes = (e: S['EpisodeOut']) => {
		const extras = extrasFor(e.id);
		return [e.wanted, ...extras]
			.filter((w) => w.state === 'acquired' && !w.cutoff_met && goalNote(w))
			.map((w) => (extras.length ? `${resOf(w.version_id)}: ${goalNote(w)}` : goalNote(w)));
	};
	// each row's name, by its wanted item: "S01E03 In Perpetuity", an album's, an item's
	const rowNames = $derived.by(() => {
		const out = new Map<string, string>();
		for (const x of seasons) for (const e of x.episodes) out.set(e.wanted.id, `${epCode(x.number, e)}${e.name ? ` ${e.name}` : ''}`);
		for (const a of albums) out.set(a.wanted.id, a.name);
		for (const i of pluginItems) out.set(i.id, itemLabel(i));
		for (const w of title?.wanted ?? []) if (!out.has(w.id)) out.set(w.id, title?.name ?? '');
		return out;
	});
	// the release a file came from: its import in the history, and the grab before it
	function releaseOf(f: S['FileOut']): FileEntry['release'] {
		const d = (h: S['HistoryOut']) => (h.data ?? {}) as Record<string, any>;
		const imp = history.find((h) => (h.type === 'imported' || h.type === 'upgraded') && d(h).path === f.relative_path);
		const name = imp ? d(imp).release_title : null;
		if (!name) return null;
		const g = history.find((h) => h.type === 'grabbed' && d(h).release_title === name);
		return { title: String(name), indexer: g ? d(g).indexer : null, when: g?.created_at ?? imp?.created_at ?? null };
	}
	function entry(f: S['FileOut'], label?: string, self?: string): FileEntry {
		const others = (f.wanted_item_ids ?? []).filter((w) => w !== self).map((w) => rowNames.get(w)).filter(Boolean);
		return { file: f, label, release: releaseOf(f), alsoHolds: others.length && self ? others.join(', ') : undefined };
	}
	// the releases on their way for these items (their latest grab, while it's busy)
	function comingFor(ids: { id: string; state: string }[]) {
		const out: { release: string; grabId: string | null }[] = [];
		for (const w of ids) {
			if (!busyItem(w.state)) continue;
			const g = history.find((h) => h.type === 'grabbed' && h.wanted_item_id === w.id);
			const data = (g?.data ?? {}) as Record<string, any>;
			const release = String(data.release_title ?? rowNames.get(w.id) ?? '');
			if (release && !out.some((o) => o.release === release)) out.push({ release, grabId: data.grab_id ?? null });
		}
		return out;
	}
	// "9 files · 20.1 GB · WEBDL-1080p", or each quality counted when they differ
	function summaryOf(list: S['FileOut'][]): string {
		if (!list.length) return '';
		const size = bytes(list.reduce((n, f) => n + (f.size ?? 0), 0));
		const counts = new Map<string, number>();
		for (const f of list) counts.set(String(f.quality.name), (counts.get(String(f.quality.name)) ?? 0) + 1);
		const q = counts.size === 1 ? [...counts.keys()][0] : [...counts].map(([k, n]) => `${n} × ${k}`).join(', ');
		return list.length === 1 ? `${q} · ${size}` : `${tx.n_files_size(list.length, size)} · ${q}`;
	}
	const uniq = (list: S['FileOut'][]) => list.filter((f, i) => list.findIndex((g) => g.id === f.id) === i);
	const showInfo = (what: string, more: Omit<FileInfoAsk, 'heading'>) => {
		fileInfo = { heading: tx.file_info_for(what), plexApp: serverApp, ...more };
	};
	// one version's file of an item (a movie, an episode): a File info tab
	const infoTab = (w: S['WantedOut'], name: string): FileInfoTab => ({
		label: resOf(w.version_id),
		entries: filesOf(w.id).map((f) => entry(f, undefined, w.id)),
		downloading: comingFor([w]),
		different: w.state === 'acquired' ? () => differentRelease(`${name} (${resOf(w.version_id)})`, `/wanted/${w.id}/redownload`) : undefined
	});
	const infoMovie = () => {
		const w = wanted!;
		const extras = extrasFor(null);
		const main = { ...infoTab(w, title?.name ?? ''), different: w.state === 'acquired' ? redownload : undefined };
		showInfo(title?.name ?? '', {
			...main,
			plexUrl: versionsOf(w, extras).have.length ? watchAt?.url : null,
			tabs: extras.length ? [main, ...extras.map((x) => infoTab(x, title?.name ?? ''))] : undefined
		});
	};
	const infoEpisode = (sn: number, e: S['EpisodeOut']) => {
		const name = `${title!.name} ${epCode(sn, e)}`;
		const extras = extrasFor(e.id);
		const main = infoTab(e.wanted, name);
		if (!extras.length) main.different = e.wanted.state === 'acquired' ? () => differentRelease(name, `/wanted/${e.wanted.id}/redownload`) : undefined;
		showInfo(rowNames.get(e.wanted.id) ?? epCode(sn, e), {
			...main,
			plexUrl: plexEp(sn, e),
			tabs: extras.length ? [main, ...extras.map((x) => infoTab(x, name))] : undefined
		});
	};
	const infoSeason = (x: S['SeasonOut']) => {
		const list = uniq(x.episodes.flatMap((e) => filesOf(e.wanted.id)));
		const have = x.episodes.some((e) => e.wanted.state === 'acquired');
		const main: FileInfoTab = {
			label: mainRes,
			summary: summaryOf(list) || undefined,
			entries: list.map((f) => entry(f, rowNames.get(f.wanted_item_ids?.[0] ?? '') ?? undefined)),
			downloading: comingFor(x.episodes.map((e) => e.wanted)),
			different: have ? () => differentRelease(`${title!.name} ${seasonName(x.number)}`, `/titles/${id}/seasons/${x.number}/redownload`) : undefined
		};
		// each extra version's files of this season, by the episode they're of
		const epOf = new Map(x.episodes.map((e) => [e.id, e]));
		const tabs: FileInfoTab[] = seasonVersions(x).map(({ v }) => {
			const mine = versionItems.filter((w) => w.version_id === v.id && w.episode_id && epOf.has(w.episode_id));
			const vf = uniq(mine.flatMap((w) => filesOf(w.id)));
			return {
				label: v.resolution,
				summary: summaryOf(vf) || undefined,
				entries: vf.map((f) => {
					const w = mine.find((m) => (f.wanted_item_ids ?? []).includes(m.id));
					const e = w?.episode_id ? epOf.get(w.episode_id) : undefined;
					return entry(f, e ? rowNames.get(e.wanted.id) : undefined);
				}),
				downloading: comingFor(mine)
			};
		});
		showInfo(`${title?.name ?? ''} ${seasonName(x.number)}`, {
			...main,
			plexUrl: have || tabs.some((t) => t.entries.length) ? watchAt?.seasons?.[String(x.number)] : null,
			tabs: tabs.length ? [main, ...tabs] : undefined
		});
	};
	const infoAlbum = (a: S['AlbumOut']) => {
		const list = filesOf(a.wanted.id);
		showInfo(a.name, {
			summary: list.length > 1 ? summaryOf(list) : undefined,
			entries: list.map((f) => entry(f)),
			downloading: comingFor([a.wanted]),
			different: a.wanted.state === 'acquired' ? () => differentRelease(a.name, `/wanted/${a.wanted.id}/redownload`) : undefined
		});
	};
	const infoItem = (i: S['PluginItemOut']) =>
		showInfo(itemLabel(i), {
			entries: filesOf(i.id).map((f) => entry(f, undefined, i.id)),
			downloading: comingFor([{ id: i.id, state: i.state }])
		});
	// ---- versions ----
	const extraVersions = $derived(versions.filter((v) => !v.main));
	const mainRes = $derived(versions.find((v) => v.main)?.resolution ?? '');
	const resOf = (vid: string | null | undefined) => (vid ? (versions.find((v) => v.id === vid)?.resolution ?? '') : mainRes);
	// an episode's (or, null, the movie's) extra versions' items
	const extrasFor = (epId: string | null) => versionItems.filter((w) => (w.episode_id ?? null) === epId);
	// what's there of it, by resolution, and what's on its way
	function versionsOf(main: S['WantedOut'] | null | undefined, extras: S['WantedOut'][]) {
		const all = [...(main ? [main] : []), ...extras];
		return {
			have: all.filter((w) => w.state === 'acquired').map((w) => resOf(w.version_id)),
			coming: all.filter((w) => busyItem(w.state)).map((w) => resOf(w.version_id))
		};
	}
	const haveAny = (e: S['EpisodeOut']) => e.wanted.state === 'acquired' || extrasFor(e.id).some((w) => w.state === 'acquired');
	// the other profiles of its kind, each with roughly how much more space it takes
	const otherProfiles = $derived(profiles.filter((p) => p.kind === title?.kind && p.id !== title?.profile_id));
	const canVersion = $derived((title?.kind === 'movie' || title?.kind === 'series') && otherProfiles.length > 0);
	// the profiles a version of which already covers all of it: not offered again
	function coveredBy(scope: { season?: number; itemIds?: string[] }): Set<string> {
		const full = (v: S['VersionOut']) => {
			if (scope.itemIds) {
				const eps = (seasons.flatMap((x) => x.episodes).filter((e) => scope.itemIds!.includes(e.wanted.id)) ?? []).map((e) => e.id);
				return eps.length > 0 && eps.every((ep) => versionItems.some((w) => w.version_id === v.id && w.episode_id === ep));
			}
			if (scope.season != null) {
				const x = seasons.find((s) => s.number === scope.season);
				return !!x && x.episodes.length > 0 && x.episodes.every((e) => versionItems.some((w) => w.version_id === v.id && w.episode_id === e.id));
			}
			return v.scope === 'title';
		};
		return new Set(extraVersions.filter(full).map((v) => v.profile_id));
	}
	function addVersion(scope: { season?: number; itemIds?: string[] }, what: string, kind: 'movie' | 'show' | 'season' | 'episode') {
		const skip = coveredBy(scope);
		const ask: VersionAsk = {
			mode: 'add',
			heading: tx.versions_for(what),
			what:
				kind === 'movie'
					? tx.version_what_movie(mainRes)
					: kind === 'show'
						? tx.version_what_show(mainRes)
						: kind === 'season'
							? tx.version_what_season(what)
							: tx.version_what_episode(mainRes),
			note: kind === 'show' ? tx.version_later_show : kind === 'season' ? tx.version_later_season : tx.version_note_one,
			choices: null,
			have: [...skip],
			// unticked: deleted from it (this title, season or episode), its files to the recycle folder
			drop: (profileIds: string[]) =>
				act('version', async () => {
					for (const pid of profileIds) {
						const v = extraVersions.find((x) => x.profile_id === pid);
						if (!v) continue;
						const qs = new URLSearchParams({ delete_files: 'true' });
						if (scope.season != null) qs.set('season', String(scope.season));
						for (const i of scope.itemIds ?? []) qs.append('item_ids', i);
						await del(`/titles/${id}/versions/${v.id}?${qs}`);
					}
					await load();
				}),
			add: (profileIds: string[]) =>
				act(
					'version',
					async () => {
						for (const profileId of profileIds) await post(`/titles/${id}/versions`, { profile_id: profileId, season: scope.season ?? null, item_ids: scope.itemIds ?? null });
						await load();
					},
					tx.version_added(profileIds.map((p) => otherProfiles.find((x) => x.id === p)?.name ?? '').join(', '))
				)
		};
		versionAsk = ask;
		const mine = ++versionAsks;
		const qs = new URLSearchParams();
		if (scope.season != null) qs.set('season', String(scope.season));
		for (const i of scope.itemIds ?? []) qs.append('item_ids', i);
		get<Record<string, number>>(`/titles/${id}/versions/estimate${qs.size ? `?${qs}` : ''}`)
			.catch(() => ({}) as Record<string, number>)
			.then((sizes) => {
				// (still this window: a newer one, or none, takes nothing from it)
				// every other profile; the ones it has already (all of what's asked about) ticked
				if (mine === versionAsks && versionAsk)
					versionAsk = { ...ask, choices: otherProfiles.map((p) => ({ profileId: p.id, name: p.name, size: skip.has(p.id) ? null : (sizes[p.id] ?? null) })) };
			});
	}
	function removeVersion(v: S['VersionOut'], scope: { season?: number; itemIds?: string[] }, what: string) {
		versionAsk = {
			mode: 'remove',
			heading: tx.remove_version_for(v.resolution, what),
			remove: (deleteFiles: boolean) =>
				act(
					'version',
					async () => {
						const qs = new URLSearchParams({ delete_files: String(deleteFiles) });
						if (scope.season != null) qs.set('season', String(scope.season));
						for (const i of scope.itemIds ?? []) qs.append('item_ids', i);
						await del(`/titles/${id}/versions/${v.id}?${qs}`);
						await load();
					},
					tx.version_removed(v.resolution)
				)
		};
	}
	// a season's extra versions (those with items in it), each with how many are there
	function seasonVersions(x: S['SeasonOut']) {
		const eps = new Set(x.episodes.map((e) => e.id));
		return extraVersions
			.map((v) => {
				const mine = versionItems.filter((w) => w.version_id === v.id && w.episode_id && eps.has(w.episode_id));
				return { v, n: mine.length, have: mine.filter((w) => w.state === 'acquired').length };
			})
			.filter((x) => x.n > 0);
	}

	// a whole title: its totals, then each file under the row it's of (in their order), and
	// any file that's no row's (so none is ever hidden)
	const infoTitle = () => {
		if (title?.kind === 'movie') return infoMovie();
		const order = [...rowNames.keys()];
		const at = (f: S['FileOut']) => {
			const i = Math.min(...(f.wanted_item_ids ?? []).map((w) => order.indexOf(w)).filter((i) => i >= 0));
			return Number.isFinite(i) ? i : -1;
		};
		const mine = files.filter((f) => at(f) >= 0).sort((a, b) => at(a) - at(b));
		const others = files.filter((f) => at(f) < 0);
		showInfo(title?.name ?? '', {
			summary: summaryOf(files) || tx.no_files_yet,
			entries: mine.map((f) => entry(f, rowNames.get(order[at(f)]))),
			others: others.map((f) => entry(f))
		});
	};
	const searchSeason = (n: number) =>
		act('search', () => post(`/titles/${id}/seasons/${n}/search`), tx.searching_season(seasonName(n)));
	const ticked = (x: S['SeasonOut']) => x.episodes.filter((e) => e.wanted.monitored).length;
	const monitorSeason = (n: number, on: boolean) =>
		act('monitor', () => patch(`/titles/${id}/seasons/${n}`, { monitored: on }));
	const monitorEpisode = (w: S['WantedOut'], on: boolean) =>
		act('monitor', () => patch(`/wanted/${w.id}`, { monitored: on }, w.etag));
	// Something unticked that has files here: whether they stay (still yours) or are deleted
	// too, asked first (nothing asked when it has none)
	async function filesChoice(name: string, its: S['FileOut'][], confirm = false): Promise<'keep' | 'delete' | null> {
		if (!its.length) return !confirm || (await ask(tx.stop_getting_question(name), tx.remove, true)) ? 'keep' : null;
		const n = its.length;
		const size = bytes(its.reduce((sum, f) => sum + (f.size ?? 0), 0));
		const recycled = its.every((f) => destinations.find((d) => d.id === f.destination_id)?.recycle ?? true);
		const got = await askChoice(tx.stop_wanting_question(name, n), [
			{ value: 'keep', label: tx.keep_the_files, detail: tx.keep_the_files_detail(n), ok: tx.keep_files_ok },
			{
				value: 'delete',
				label: tx.delete_its_files_too,
				detail: recycled ? tx.delete_its_files_detail(n, size) : tx.delete_its_files_detail_for_good(n, size),
				ok: tx.delete_files_ok,
				danger: true
			}
		]);
		return got === 'keep' || got === 'delete' ? got : null;
	}
	// the files only these items have (one shared with anything else: not theirs alone)
	const filesOnlyOf = (ids: Set<string>) => files.filter((f) => f.wanted_item_ids.length > 0 && f.wanted_item_ids.every((w) => ids.has(w)));
	// an episode's items: its own and its other versions'
	const epItems = (e: S['EpisodeOut']) => [e.wanted.id, ...extrasFor(e.id).map((w) => w.id)];
	// Episodes unticked: their files kept (as before) or deleted with them
	async function untickEpisodes(eps: S['EpisodeOut'][], name: string, keep: () => Promise<void>, confirm = false): Promise<boolean> {
		const got = await filesChoice(name, filesOnlyOf(new Set(eps.flatMap(epItems))), confirm);
		if (got === null) return false;
		if (got === 'keep') await keep();
		else await act('monitor', () => post(`/titles/${id}/unwant`, { wanted_ids: eps.map((e) => e.wanted.id), delete_files: true }), tx.files_deleted_of(name));
		return true;
	}
	// a tick box put back as it was (a question answered Cancel)
	const putBack = (el: HTMLInputElement, checked: boolean, indeterminate = false) => {
		el.checked = checked;
		el.indeterminate = indeterminate;
	};
	async function tickEpisode(x: S['SeasonOut'], e: S['EpisodeOut'], el: HTMLInputElement) {
		if (el.checked) return monitorEpisode(e.wanted, true);
		if (!(await untickEpisodes([e], epCode(x.number, e), () => monitorEpisode(e.wanted, false)))) putBack(el, true);
	}
	async function tickSeason(x: S['SeasonOut'], el: HTMLInputElement) {
		const was = { checked: x.episodes.length ? ticked(x) === x.episodes.length : x.monitored, some: ticked(x) > 0 && ticked(x) < x.episodes.length };
		if (el.checked || !x.episodes.length) return monitorSeason(x.number, el.checked);
		if (!(await untickEpisodes(x.episodes, seasonName(x.number), () => monitorSeason(x.number, false)))) putBack(el, was.checked, was.some);
	}
	// An album's songs, ticked on its track list: all of it, some, or none (its own box: the
	// whole album, – when some)
	const songWanted = (a: S['AlbumOut'], t: S['TrackOut']) =>
		a.wanted.monitored && (!a.songs || (!!t.recording && (a.song_ids ?? []).includes(t.recording)) || a.songs.some((x) => x.toLowerCase() === t.name.toLowerCase()));
	const multiDisc = (a: S['AlbumOut']) => a.tracks.some((x) => x.disc > 1);
	const songsWanted = (a: S['AlbumOut']) => a.tracks.filter((t) => songWanted(a, t)).length;
	const albumWhole = (a: S['AlbumOut']) => a.wanted.monitored && (!a.songs || (a.tracks.length > 0 && songsWanted(a) === a.tracks.length));
	const albumSome = (a: S['AlbumOut']) => a.wanted.monitored && !albumWhole(a) && !!a.songs;
	const albumOnly = (a: S['AlbumOut']) => new Set([a.wanted.id]);
	const setSongs = (a: S['AlbumOut'], picked: S['TrackOut'][] | null, del = false) =>
		act('songs', () => put(`/titles/${id}/albums/${a.id}/songs`, {
			songs: picked === null || (a.tracks.length > 0 && picked.length === a.tracks.length) ? null : picked.map((t) => ({ recording: t.recording ?? '', title: t.name })),
			...(del ? { delete_files: true } : {})
		}));
	async function tickAlbum(a: S['AlbumOut'], el: HTMLInputElement) {
		if (el.checked) return setSongs(a, null);
		const got = await filesChoice(a.name, filesOnlyOf(albumOnly(a)));
		if (got === null) return putBack(el, albumWhole(a), albumSome(a));
		await setSongs(a, [], got === 'delete');
	}
	async function tickSong(a: S['AlbumOut'], t: S['TrackOut'], el: HTMLInputElement) {
		const now = a.tracks.filter((x) => songWanted(a, x));
		if (el.checked) return setSongs(a, [...now, t]);
		const got = await filesChoice(t.name, filesOnlyOf(albumOnly(a)).filter((f) => f.track_id === t.id));
		if (got === null) return putBack(el, true);
		await setSongs(a, now.filter((x) => x.id !== t.id), got === 'delete');
	}
	async function tickDisc(a: S['AlbumOut'], disc: number, el: HTMLInputElement) {
		const on = a.tracks.filter((t) => t.disc === disc);
		const now = a.tracks.filter((x) => songWanted(a, x));
		if (el.checked) return setSongs(a, [...now.filter((x) => x.disc !== disc), ...on]);
		const ids = new Set(on.map((t) => t.id));
		const got = await filesChoice(tx.disc_of(disc, a.name), filesOnlyOf(albumOnly(a)).filter((f) => !!f.track_id && ids.has(f.track_id)));
		const n = on.filter((t) => songWanted(a, t)).length;
		if (got === null) return putBack(el, n === on.length, n > 0 && n < on.length);
		await setSongs(a, now.filter((x) => x.disc !== disc), got === 'delete');
	}	// Remove… (an episode's, a season's, a song's ⋯): as unticking it, asked first
	const removeEpisode = (x: S['SeasonOut'], e: S['EpisodeOut']) =>
		untickEpisodes([e], epCode(x.number, e), () => monitorEpisode(e.wanted, false), true);
	const removeSeason = (x: S['SeasonOut']) =>
		untickEpisodes(x.episodes.filter((e) => e.wanted.monitored), seasonName(x.number), () => monitorSeason(x.number, false), true);
	async function removeSong(a: S['AlbumOut'], t: S['TrackOut']) {
		const got = await filesChoice(t.name, filesOnlyOf(albumOnly(a)).filter((f) => f.track_id === t.id), true);
		if (got !== null) await setSongs(a, a.tracks.filter((x) => songWanted(a, x) && x.id !== t.id), got === 'delete');
	}

	const setMode = (mode: string) =>
		act('mode', () => patch(`/titles/${id}`, { monitor_mode: mode }, title!.etag));
	const setAvailability = (v: string) =>
		act('availability', () => patch(`/titles/${id}`, { minimum_availability: v }, title!.etag));
	// anything monitored that isn't released yet (movie, episode, album, item): one wording
	// a movie not out yet, as Add's dialog says it: "Not out yet: digitally Mar 16, 2027"
	const notOut = (date?: string | null) => {
		const t = title;
		if (t?.kind === 'movie' && t.no_release_date) return tx.no_release_date_yet;
		if (!date) return tx.not_out_yet_plain;
		// (its date: only an estimate; its cinema date, where known, said instead)
		if (t && date === t.available_from && noHomeDate(t)) return notOutWords(t);
		const how = !t ? tx.how_out : date === t.digital_date ? tx.how_digitally : date === t.physical_date ? tx.how_on_disc : date === t.theatrical_date ? tx.how_in_cinemas : tx.how_out;
		return tx.not_out_yet(how, dayText(date));
	};
	const todayIso = () => new Date().toISOString().slice(0, 10);
	// a show's or artist's missing (out, monitored, not here): on the media server (held, and
	// it has them), still to get (searched for only when asked), the rest looked for
	function splitMissing(c: { missing: number; asked_only?: number; held?: number }) {
		const plex = title && onServer(title.kind, title.tmdb_id) ? Math.min(c.held ?? 0, c.missing) : 0;
		const rest = c.missing - plex;
		const waiting = title?.gone || !looksFor() ? rest : Math.min(rest, Math.max(0, (c.asked_only ?? 0) - plex));
		return { plex, waiting, looking: rest - waiting };
	}
	const aired = (e: S['EpisodeOut']) => !!e.air_date && e.air_date <= new Date().toISOString().slice(0, 10);
	// Looking for it (or Still to get) only when wanted (ticked), out and not here; unticked
	// and not here: not monitored
	function epState(e: S['EpisodeOut']): string {
		if (e.wanted.state !== 'acquired' && keptGone(e.wanted.id)) return keptGone(e.wanted.id);
		if (e.wanted.state === 'missing' && !e.wanted.monitored) return tx.not_monitored_cap;
		if (e.wanted.state === 'missing' && !aired(e)) return tx.not_out_yet_plain; // (its date: its own column)
		return '';
	}
	function seasonCount(x: S['SeasonOut']): string {
		const got = x.episodes.filter(haveAny).length;
		return x.episodes.length ? tx.n_of_m_in_library(got, x.episodes.length) : tx.no_episodes_yet;
	}
	// ---- music ----
	const ARTIST_MODES: [string, string][] = $derived([
		['all', tx.artist_all_albums],
		['future', tx.artist_new_albums],
		['latest', tx.artist_latest_album],
		['none', tx.nothing]
	]);
	const KIND_NAMES: [string, string][] = $derived([
		['album', tx.albums_album],
		['ep', tx.albums_ep],
		['single', tx.albums_single],
		['live', tx.albums_live],
		['compilation', tx.albums_compilation],
		['other', tx.remixes_more]
	]);
	// Yours first: what you have or want, when that's some of their music (an artist added
	// for one album or song, of 1,270): then everything else, by kind
	const mine = (a: S['AlbumOut']) => a.wanted.monitored || a.wanted.state !== 'missing';
	const yours = $derived(albums.filter(mine));
	const splitYours = $derived(yours.length > 0 && yours.length < albums.length && yours.length <= 24);
	const albumKinds = $derived([
		...(splitYours ? [{ kind: 'yours', label: tx.yours, items: yours }] : []),
		...KIND_NAMES.map(([k, l]) => ({
			kind: k,
			label: l,
			items: albums.filter((a) => a.kind === k && !(splitYours && mine(a)))
		})).filter((g) => g.items.length)
	]);
	// a kind is shown open when one of its albums is wanted
	const kindOpen = (k: string, items: S['AlbumOut'][]) => showKinds[k] ?? items.some((a) => a.wanted.monitored);
	const released = (a: S['AlbumOut']) => !!a.release_date && a.release_date <= new Date().toISOString().slice(0, 10);
	const fmtLen = (ms: number | null) => (ms ? `${Math.floor(ms / 60000)}:${String(Math.round((ms % 60000) / 1000)).padStart(2, '0')}` : '');
	const albumLen = (a: S['AlbumOut']) => fmtLen(a.tracks.reduce((n, t) => n + (t.length_ms ?? 0), 0));
	const monitorAlbum = (a: S['AlbumOut'], on: boolean) =>
		act('monitor', () => patch(`/wanted/${a.wanted.id}`, { monitored: on }, a.wanted.etag));
	// an album wanted for some songs only: all of it from now on
	const wantWhole = (a: S['AlbumOut']) =>
		act('whole', () => post('/music/want', { artist_mbid: title?.mbid ?? '', album_mbid: a.mbid, search: true }), tx.all_of_wanted(a.name));
	const chooseAlbum = (a: S['AlbumOut']) =>
		choose(a.name, rel({ wanted_item_id: a.wanted.id }), { have: haveLine(a.wanted.id) });
	// a song of it: the album's releases, just the song taken from the one chosen (wanted
	// from now on, if it wasn't)
	const chooseSong = (a: S['AlbumOut'], t: S['TrackOut']) =>
		choose(`${t.name} (${a.name})`, rel({ wanted_item_id: a.wanted.id }), {}, [t.recording ?? '']);
	async function toggleAlbum(a: S['AlbumOut']) {
		openAlbum = { ...openAlbum, [a.id]: !openAlbum[a.id] };
		if (openAlbum[a.id] && !editions[a.id] && a.editions) {
			try {
				editions = { ...editions, [a.id]: await get<S['EditionOut'][]>(`/albums/${a.id}/editions`) };
			} catch {
				/* the track list still shows */
			}
		}
	}
	const chooseEdition = (a: S['AlbumOut'], mbid: string) =>
		// its track list fetched in the background (MusicBrainz), followed while it's quick
		act('edition', async () => {
			const r = await put<{ job_id: string }>(`/albums/${a.id}/edition?background=true`, { edition_mbid: mbid });
			const done = await follow(r.job_id, forAWhile());
			if ('failed' in done) throw new ApiError(0, done.failed);
		}, tx.edition_changed);
	const editionLabel = (e: S['EditionOut']) =>
		[e.date?.slice(0, 4), e.country, e.formats.join('+'), tx.n_tracks_plain(e.tracks), fmtLen(e.length_ms)].filter(Boolean).join(' · ');

	const MODES: [string, string][] = $derived([
		['all', tx.import_mode_all],
		['future', tx.import_mode_future],
		['missing', tx.import_mode_missing],
		['first_season', tx.first_season],
		['latest_season', tx.latest_season_opt],
		['none', tx.nothing]
	]);
	const AVAIL: [string, string][] = $derived([
		['released', tx.when_released],
		['in_cinemas', tx.when_in_cinemas],
		['announced', tx.right_away]
	]);
	const monitor = (on: boolean) =>
		act('monitor', () => patch(`/wanted/${wanted!.id}`, { monitored: on }, wanted!.etag));
	const setProfile = (pid: string) =>
		act('profile', () => patch(`/titles/${id}`, { profile_id: pid }, title!.etag));

	// File sizes for this title: its profile's (Normal), larger for this title only, or any
	// size. Shown in real sizes for this title; tucked in the ⋯ menu unless it's been
	// changed, or releases were turned down for their size.
	let showSizes = $state(false);
	const sizeShown = $derived(
		!!title &&
			(showSizes ||
				title.size_allowance != null ||
				!!title.any_size ||
				!!(title.refused?.reasons as Record<string, number> | undefined)?.size_too_large ||
				!!(title.refused?.reasons as Record<string, number> | undefined)?.size_too_small)
	);
	// the profile's largest size for its "good enough" quality, in this title's terms (MB)
	const sizeBase = $derived.by(() => {
		if (!title || pluginTitle) return null;
		const p = profiles.find((x) => x.id === title!.profile_id);
		const q = p?.ladder.find((t) => t.name === p.cutoff)?.qualities[0];
		if (!p || !q) return null;
		const lim = (p.sizes as Record<string, S['SizeLimit']> | undefined)?.[q] ?? (p.default_sizes as Record<string, S['SizeLimit']> | undefined)?.[q];
		if (!lim || lim.max == null) return null;
		const minutes = title.kind === 'music' ? 45 : (title.runtime ?? (title.kind === 'series' ? 45 : 120));
		return { mb: lim.max * minutes, per: title.kind === 'series' ? tx.per_episode : title.kind === 'music' ? tx.per_album : '' };
	});
	const sizeText = (mb: number) => (mb >= 1024 ? `${mb / 1024 < 10 ? +(mb / 1024).toFixed(1) : Math.round(mb / 1024)} GB` : `${Math.round(mb)} MB`);
	const upTo = (k: number) => (sizeBase ? tx.up_to_size(sizeText(sizeBase.mb * k), sizeBase.per) : tx.times_usual(k));
	const SIZE_STEPS: [number, string][] = $derived([[1.5, tx.size_larger], [2, tx.size_much_larger]]);
	const sizeValue = $derived(title?.any_size ? 'any' : title?.size_allowance != null ? String(title.size_allowance) : '');
	// another multiple already set (or the one a refused release needs): shown as its own size
	const sizeExtra = $derived(
		[title?.size_allowance, title?.refused?.allowance_needed as number | null | undefined]
			.filter((n): n is number => n != null && !SIZE_STEPS.some(([k]) => k === n))
			.filter((n, i, all) => all.indexOf(n) === i)
	);
	const sizeBody = (v: string) => (v === 'any' ? { any_size: true, size_allowance: null } : v === '' ? { any_size: false, size_allowance: null } : { any_size: false, size_allowance: Number(v) });
	const setSizes = (v: string) => ((showSizes = true), act('sizes', () => patch(`/titles/${id}`, sizeBody(v), title!.etag)));
	// from the found-but-not-taken note: allow it for this title, then search again
	const allowAndSearch = (v: string) =>
		act('sizes', async () => {
			await patch(`/titles/${id}`, sizeBody(v), title!.etag);
			if (pluginTitle) await post(`/plugins/titles/${id}/search`, {});
			else await post(`/titles/${id}/search`);
		}, tx.saved_searching_again);
	const stillMissing = $derived(
		!!title &&
			(title.kind === 'movie'
				? wanted?.state === 'missing'
				: title.kind === 'series'
					? !!title.episodes?.missing
					: title.kind === 'music'
						? !!title.albums?.missing
						: pluginItems.some((i) => i.state === 'missing'))
	);
	const REASONS: Record<string, string> = $derived({ size_too_large: tx.reason_too_large, size_too_small: tx.reason_too_small, quality_not_allowed: tx.reason_quality, rule: tx.reason_rule });
	const gbOf = (b: number | null | undefined) => (b ? `${(b / 1024 ** 3).toFixed(1)} GB` : '');
	const unlock = () =>
		act('unlock', () => post(`/wanted/${wanted!.id}/unlock`), tx.unlocked_upgrade);
	// A bad copy, gone: to the library folder's recycle folder (emptied after the days in
	// Settings), dropped from Plex; nothing is downloaded instead (Redownload does that)
	const deleteFile = async (f: S['FileOut']) => {
		const name = f.relative_path.split('/').pop();
		const ok = await ask(
			tx.delete_file_confirm(name),
			tx.delete,
			true
		);
		if (ok) act('delete', () => del(`/files/${f.id}`), tx.deleted);
	};
	const redownload = () => differentRelease(title?.name ?? '', `/wanted/${wanted!.id}/redownload`);
	// Files already in its folder that Fetchbox didn't know (from before it): counted as in
	// the library, where they are
	const rescan = () =>
		act('rescan', async () => {
			const r = await post<S['RescanOut']>(`/titles/${id}/rescan`);
			const parts = [r.adopted ? tx.rescan_found(r.adopted, r.by_plex) : tx.rescan_nothing];
			if (r.unplaced.length) parts.push(tx.rescan_unplaced(r.unplaced.length, r.unplaced.map((p) => p.split('/').pop()).join(', ')));
			// second copies it couldn't place (no version of their resolution): by resolution
			const byRes = new Map<string, number>();
			for (const c of r.copies ?? []) {
				const res = c.resolution ? `${c.resolution}p` : '?';
				byRes.set(res, (byRes.get(res) ?? 0) + 1);
			}
			for (const [res, n] of byRes) parts.push(tx.rescan_copies(n, res));
			message = parts.join(' ');
			if (r.adopted && pluginTitle) pluginItems = await get<S['PluginItemOut'][]>(`/plugins/titles/${id}/items`);
		});
	// out of Fetchbox, asked first: with files, whether they stay (the first choice: the safe
	// one) or are deleted too (each to its library folder's recycle folder, at once where that
	// has none; saying how many, how big)
	// An album (or the songs of it wanted) taken off, asked as removing the title is: its
	// files kept (only forgotten) or deleted too; it stays in the list, to get again
	const removeAlbum = async (a: S['AlbumOut']) => {
		const going = comingFor([a.wanted]).length;
		const stops = going ? `\n\n${tx.remove_title_stops_downloads(going)}` : '';
		const its = files.filter((f) => f.wanted_item_ids.length > 0 && f.wanted_item_ids.every((w) => w === a.wanted.id));
		let deleteFiles = false;
		if (!its.length) {
			if (!(await ask(tx.remove_album_question(a.name) + stops, tx.remove, true))) return;
		} else {
			const n = its.length;
			const size = bytes(its.reduce((sum, f) => sum + (f.size ?? 0), 0));
			const recycled = its.every((f) => destinations.find((d) => d.id === f.destination_id)?.recycle ?? true);
			const got = await askChoice(tx.remove_album_question(a.name) + stops, [
				{ value: 'keep', label: tx.keep_its_files, detail: tx.keep_its_files_detail(n), ok: tx.remove },
				{
					value: 'delete',
					label: tx.delete_its_files_too,
					detail: recycled ? tx.delete_its_files_detail(n, size) : tx.delete_its_files_detail_for_good(n, size),
					ok: tx.delete_with_files_ok,
					danger: true
				}
			]);
			if (got === null) return;
			deleteFiles = got === 'delete';
		}
		act('remove', () => del(`/titles/${id}/albums/${a.id}`, deleteFiles ? { delete_files: true } : undefined), tx.album_removed(a.name));
	};
	const remove = async () => {
		const t = title!;
		const all = [...(t.wanted ?? []), ...seasons.flatMap((x) => x.episodes.map((e) => e.wanted)), ...versionItems];
		const going = comingFor(all.filter((w) => w.state !== 'importing')).length;
		const stops = going ? `\n\n${tx.remove_title_stops_downloads(going)}` : '';
		let deleteFiles = false;
		if (!files.length) {
			if (!(await ask(tx.remove_title_confirm_no_files(t.name) + stops, tx.remove, true))) return;
		} else {
			const n = files.length;
			const size = bytes(files.reduce((sum, f) => sum + (f.size ?? 0), 0));
			const recycled = files.every((f) => destinations.find((d) => d.id === f.destination_id)?.recycle ?? true);
			const got = await askChoice(tx.remove_title_question(t.name) + stops, [
				{ value: 'keep', label: tx.keep_its_files, detail: tx.keep_its_files_detail(n), ok: tx.remove },
				{
					value: 'delete',
					label: tx.delete_its_files_too,
					detail: recycled ? tx.delete_its_files_detail(n, size) : tx.delete_its_files_detail_for_good(n, size),
					ok: tx.delete_with_files_ok,
					danger: true
				}
			]);
			if (got === null) return;
			deleteFiles = got === 'delete';
		}
		// (not act(): that reads the title again afterwards, which is gone by then)
		busy = 'delete';
		error = '';
		try {
			await del(`/titles/${id}`, deleteFiles ? { delete_files: true } : undefined, t.etag);
			gone = true; // (nothing more to ask for while it leaves)
			forgetKeptTitle(id);
			leaveRemoved();
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = '';
		}
	};

	// "en.srt" -> "English" (a subtitle's language, from its two-letter code); null otherwise
	function sidecarLanguage(suffix: string): string | null {
		const code = suffix.split('.')[0];
		if (!/^[a-z]{2}(-[a-z]{2})?$/i.test(code)) return null;
		try {
			return new Intl.DisplayNames([i18n.lang], { type: 'language' }).of(code) ?? null;
		} catch {
			return null;
		}
	}
	function fullPath(f: S['FileOut'], rel: string = f.relative_path): string {
		const dest = destinations.find((d) => d.id === f.destination_id);
		if (!dest) return rel;
		const sep = dest.path.includes('\\') && !dest.path.includes('/') ? '\\' : '/';
		return dest.path.replace(/[\\/]+$/, '') + sep + rel;
	}

	// The strip under the title: what's in the library, at a glance
	const strip = $derived.by(() => {
		if (!title) return [] as [string, string][];
		const out: [string, string][] = [];
		const total = files.reduce((n, f) => n + f.size, 0);
		const c = title.episodes ?? title.albums ?? title.items ?? null;
		if (c) {
			// files there count, ticked or not; "x of all its episodes" (as the poster's bar)
			if (!c.acquired) return out;
			const all = title.episodes?.episodes ?? title.albums?.albums ?? title.items?.items ?? c.acquired;
			const noun = title.episodes ? tx.noun_episodes : title.albums ? tx.noun_albums : tx.noun_items;
			out.push(['check', c.missing ? tx.n_of_all_noun(c.acquired, all, noun) : tx.tone_in_library]);
		} else {
			// a movie: in the library when any version is (with versions: which ones)
			const vs = versionsOf(title.wanted[0] as S['WantedOut'] | undefined, extrasFor(null));
			if (!vs.have.length) return out;
			out.push(['check', extrasFor(null).length ? `${tx.tone_in_library}: ${vs.have.join(' | ')}` : tx.tone_in_library]);
		}
		const f = files[0];
		if (f && files.length === 1) {
			out.push(['film', String(f.quality.name)]);
			const m = (f.mediainfo ?? {}) as Record<string, any>;
			if (total) out.push(['disk', bytes(total)]);
			if (m.hdr?.length) out.push(['sun', m.hdr.join(' ')]);
			const audio = (m.audio_codecs ?? []) as string[];
			if (audio.some((a) => /atmos/i.test(a))) out.push(['sound', 'Atmos']);
			else if (audio.length) out.push(['sound', [audio[0], m.audio_channels].filter(Boolean).join(' ')]);
		} else if (total) out.push(['disk', bytes(total)]);
		return out;
	});
	// History: an icon and a colour per kind of event
	// (drawn, in the status icons' style: grabbed and imported are those very icons)
	const MARK: Record<string, [string, string]> = {
		grabbed: ['down', 'accent'],
		imported: ['check', 'ok'],
		upgraded: ['up', 'ok'],
		failed: ['cross', 'error'],
		deleted: ['minus', 'warn'],
		unlocked: ['ring', 'muted'],
		sidecar_added: ['plus', 'accent'],
		sidecar_removed: ['minus', 'muted'],
		plugin_action: ['diamond', 'accent']
	};

	const EVENTS: Record<string, string> = $derived({
		grabbed: tx.ev_grabbed,
		imported: tx.ev_imported,
		upgraded: tx.ev_upgraded,
		failed: tx.ev_failed,
		deleted: tx.ev_deleted,
		unlocked: tx.ev_unlocked,
		sidecar_added: tx.ev_added,
		sidecar_removed: tx.ev_removed,
		plugin_action: tx.ev_plugin
	});
	// One row per event; a grab or import of several episodes at once shows once, counted.
	const grouped = $derived.by(() => {
		const out: { h: S['HistoryOut']; n: number }[] = [];
		for (const h of history) {
			const last = out[out.length - 1];
			const d = h.data as Record<string, unknown>;
			const ld = last?.h.data as Record<string, unknown> | undefined;
			if (last && last.h.type === h.type && ld?.release_title === d.release_title && ld?.path === d.path && ld?.reason === d.reason) last.n++;
			else out.push({ h, n: 1 });
		}
		return out;
	});
	function historyLine(): string {
		const h = grouped[0]?.h;
		if (!h) return tx.nothing_yet_plain;
		return tx.history_line(EVENTS[h.type] ?? h.type, ago(h.created_at), grouped.length);
	}
	function describe(h: S['HistoryOut']): string {
		const d = h.data as Record<string, unknown>;
		if (h.type === 'plugin_action') return `${d.plugin}: ${d.label}: ${d.message}`;
		if (h.type === 'sidecar_added' || h.type === 'sidecar_removed')
			return `${d.path} · ${d.plugin === 'fetchbox' ? tx.from_the_release : tx.by_plugin(d.plugin)}`;
		return [d.release_title, d.quality, d.reason ? srv(String(d.reason)) : d.reason, d.path].filter(Boolean).join(' · ');
	}
	// the set-once settings' line: how long it's kept, its other versions, its folder's name
	const onceSummary = $derived(
		[
			keepValue === 'forever' ? tx.keep_for_good_choice : keepValue === 'watched' ? tx.keep_until_ive_watched : tx.keep_for_n_days(Number(keepValue)),
			extraVersions.length ? `+ ${extraVersions.map((v) => v.resolution).join(', ')}` : '',
			folder?.path.split(/[\\/]/).filter(Boolean).pop() ?? ''
		]
			.filter(Boolean)
			.join(' · ')
	);
</script>

{#snippet sizes()}
	{#if sizeShown}
		<div class="set">
			<span class="set-label">{tx.file_sizes}</span>
			<div class="set-value">
			<select aria-label={tx.file_sizes} value={sizeValue} onchange={(e) => setSizes(e.currentTarget.value)} disabled={!!busy} title={tx.this_title_only_settings_download_rules}>
				<option value="">{tx.normal(upTo(1))}</option>
				{#each SIZE_STEPS as [k, name] (k)}<option value={String(k)}>{name}: {upTo(k)}</option>{/each}
				{#each sizeExtra as k (k)}<option value={String(k)}>{upTo(k).replace(/^up/, 'Up')}</option>{/each}
				<option value="any">{tx.any_size}</option>
			</select>
			</div>
		</div>
	{/if}
{/snippet}

<!-- how long it's kept; what's on its way to being deleted, and its buttons -->
{#snippet keepSet()}
	{#if keep && title}
		<div class="set">
			<span class="set-label">{tx.keep_label}</span>
			<div class="set-value">
				<select aria-label={tx.keep_label} value={keepValue} onchange={(e) => setKeep(e.currentTarget.value)} disabled={!!busy}>
					<option value="forever">{tx.keep_for_good_choice}</option>
					{#if (title.kind === 'movie' || title.kind === 'series') && (keep.watch_app || keep.mode === 'watched')}<option value="watched">{tx.keep_until_ive_watched}</option>{/if}
					{#each ['7', '14', '30'] as d (d)}<option value={d}>{tx.keep_for_n_days(Number(d))}</option>{/each}
					{#if keep.mode === 'days' && !['7', '14', '30'].includes(String(keep.days))}<option value={String(keep.days)}>{tx.keep_for_n_days(keep.days)}</option>{/if}
				</select>
				{#if onTheWay.length}
					<!-- when it goes, beside the choice; what to do about it, on the line under -->
					<span class="badge warn">{title.kind === 'series' && onTheWay.length > 1 ? tx.n_episodes_deleting(onTheWay.length, deletingWhen(onTheWay[0].expires_at!)) : deletingWhen(onTheWay[0].expires_at!)}</span>
					<div class="keep-leaving">
					<span class="keep-actions">
						<button class="small" onclick={() => extendKeep(2)} disabled={!!busy}>{tx.plus_n_days(2)}</button>
						<button class="small" onclick={() => extendKeep(7)} disabled={!!busy}>{tx.plus_n_days(7)}</button>
						<button class="small danger" onclick={deleteKeptNow} disabled={!!busy}>{tx.remove_now}</button>
					</span>
					</div>
				{/if}
				{#if keep.mode === 'watched' && !keep.watch_app}
					<!-- nothing could say it's watched: it waits (kept meanwhile) -->
					<span class="muted small">{tx.keep_waiting_for_server}</span>
				{/if}
			</div>
		</div>
	{/if}
{/snippet}

{#snippet refusedNote()}
	{#if title?.refused && stillMissing}
		{@const r = title.refused as { what: string; found: number; reasons: Record<string, number>; best: { title: string; size: number | null; seeders: number | null; reason: string }; allowance_needed: number | null }}
		<div class="refused">
			<p>
				<strong>{tx.found_took_none(r.what)}</strong>
				{#each Object.entries(r.reasons) as [code, n], i (code)}{i ? ' · ' : ''}{n} {REASONS[code] ?? code}{/each}{tx.best([gbOf(r.best.size), r.best.seeders != null ? `${r.best.seeders} seeders` : ''].filter(Boolean).join(', '))}
				<span class="muted">({r.best.title})</span>
			</p>
			<div class="row">
				{#if r.reasons.size_too_large && r.allowance_needed}
					<button class="small primary" onclick={() => allowAndSearch(String(r.allowance_needed))} disabled={!!busy}>{tx.allow_files_for_this_title(upTo(r.allowance_needed))}</button>
				{/if}
				{#if r.reasons.size_too_large || r.reasons.size_too_small}
					<button class="small" onclick={() => allowAndSearch('any')} disabled={!!busy}>{tx.any_size_for_this_title}</button>
				{/if}
				{#if title.kind === 'movie'}<button class="small" onclick={interactive} disabled={!!busy}>{tx.choose_a_release}</button>{/if}
			</div>
		</div>
	{/if}
{/snippet}

{#snippet saveCopy()}
	<!-- a copy of its files to this device (away from home, say): what friends with Can save
	     files get on Requests, every title here -->
	{#if files.length}<button role="menuitem" onclick={pick(() => (saving = true))} title={tx.save_to_device_hint}>{tx.save_a_copy}</button>{/if}
{/snippet}

{#snippet plex()}
	<a class="button primary" href={watchAt?.url} target="_blank" rel="noreferrer" title={tx.open_it_in(watchAt?.server)}>{tx.open_in(watchAt?.app || 'Plex')}</a>
{/snippet}
<!-- a row's status as just its icon (its words: its tooltip, and what a screen reader
     says), so the row stays on one line: ``words`` (not monitored, not out yet, not
     kept) shown as ``tone``'s icon, else the state's own badge icon -->
<!-- what's out, monitored and not here of a show or artist, as its statuses say: looking for
     (blue), still to get (orange: searched for only when asked), on the media server (green:
     held, and it has them) -->
{#snippet notHere(c: { missing: number; asked_only?: number; held?: number })}{@const n = splitMissing(c)}{#if n.looking}<span class="badge info with-icon"><StatusIcon tone="missing" />{tx.count_looking(n.looking)}</span>{/if}{#if n.waiting}<span class="badge warn with-icon"><StatusIcon tone="waiting" />{tx.count_waiting(n.waiting)}</span>{/if}{#if n.plex}<span class="badge ok with-icon"><StatusIcon tone="inplex" />{tx.count_in_app(n.plex, mediaHave.app)}</span>{/if}{/snippet}
{#snippet stateIcon(words: string, tone: StatusTone, state: string, askedOnly?: boolean, held?: boolean)}{#if words}<span class="muted small row-state" role="img" title={words} aria-label={words}><StatusIcon {tone} /></span>{:else}<Badge {state} why={title?.gone ? goneWhy(title) : ''} askedOnly={askedOnly || !!title?.gone} onServer={!!held && !!title && onServer(title.kind, title.tmdb_id)} iconOnly />{/if}{/snippet}
<!-- what's there of an item with versions: "1080p | 2160p ✓" (green), and what's on its
     way, "· 2160p ↓" (blue); with nothing there, its usual icon shows instead -->
<!-- under Quality: the title's other versions (each deleted with its ✕), and Add a version -->
{#snippet alsoKeep(kind: 'movie' | 'show')}
	{#if canVersion || extraVersions.length}
		<div class="set">
			<span class="set-label">{tx.also_keep_label}</span>
			<div class="set-value also">
				{#each extraVersions as v (v.id)}
					<span class="ver-pick">{v.resolution}<button type="button" class="ver-x" aria-label={tx.remove_version(v.resolution)} title={tx.remove_version(v.resolution)} onclick={() => removeVersion(v, {}, title!.name)} disabled={!!busy}>✕</button></span>
				{/each}
				{#if canVersion}<button type="button" class="link small" onclick={() => addVersion({}, title!.name, kind)} disabled={!!busy}>{tx.add_a_version}</button>{/if}
			</div>
		</div>
	{/if}
{/snippet}
{#snippet versionLine(main: S['WantedOut'] | null, extras: S['WantedOut'][])}
	{@const vs = versionsOf(main, extras)}
	<span class="ver">{#if vs.have.length}<span class="ver-have">{vs.have.join(' | ')} ✓</span>{/if}{#if vs.coming.length}<span class="ver-coming">{vs.have.length ? ' · ' : ''}{vs.coming.map((r) => `${r} ↓`).join(' · ')}</span>{/if}</span>
{/snippet}
{#snippet seasonUnder(x: S['SeasonOut'])}
	{#if x.monitored && x.episodes.length && ticked(x) < x.episodes.length}
		<!-- the season's own setting, said, not hidden in the checkbox -->
		<span class="muted small new-eps">{tx.new_episodes_in_this_season_will}</span>
	{/if}
	{@const looking = x.episodes.filter((e) => lookingNotes(e).length).length}
	{#if looking}<span class="muted small goal">{tx.looking_for_better(looking)}</span>{/if}
	{#if x.episodes.length}
		{@const got = x.episodes.filter((e) => e.wanted.state === 'acquired').length}
		<span class="season-bar" aria-hidden="true"><span style:width="{(100 * got) / x.episodes.length}%"></span></span>
	{/if}
{/snippet}
{#snippet trailer()}
	<!-- played over the page (a click with Ctrl, ⌘ or the middle button: a tab, as a link) -->
	{#if extra.trailer_url}<a class="button" href={localUrl(extra.trailer_url)} target="_blank" rel="noreferrer" onclick={(e) => {
		if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0 || !youtubeId(extra.trailer_url)) return;
		e.preventDefault();
		playing = extra.trailers?.length ? extra.trailers : [{ url: extra.trailer_url!, name: null, type: 'Trailer', official: true }];
	}}>{tx.trailer}</a>{/if}
{/snippet}

<main class="title-page">
	<!-- the page couldn't load: say so here (once it has, notices float: see the end) -->
	{#if error && title === null}<p class="notice error">{error}</p>{/if}

	{#if gone}
		<div class="card stack gone">
			<p>{tx.title_not_in_library}</p>
			<p><a href="/">{tx.back_to_the_library}</a></p>
		</div>
	{:else if title === null}
		{#if !error}<p class="muted">{tx.loading}</p>{/if}
	{:else}
		<div class="head hero" class:backdrop={!!behind} style:--backdrop={behind}>
			<!-- the poster opens it in Plex when you have it, else on TMDB; every title has
			     one: its name on its colour until the picture loads (or when there's none) -->
			{#if posterHref}
				{@const where = watchAt ? 'Plex' : 'TMDB'}
				<a class="poster-link" href={posterHref} target="_blank" rel="noreferrer" title={tx.in_4(title.name, where)}>
					<span class="poster" class:square={title.kind === 'music'} style:--info-height={posterHeight ? `${posterHeight}px` : null}><Cover src={local?.poster_url ?? shownPoster(title)} fallback={titlePoster(title)} name={title.name} alt={tx.in_4(title.name, where)} fill eager /></span>
				</a>
			{:else}
				<span class="poster" class:square={title.kind === 'music'} style:--info-height={posterHeight ? `${posterHeight}px` : null}><Cover src={local?.poster_url ?? shownPoster(title)} fallback={titlePoster(title)} name={title.name} fill eager /></span>
			{/if}
			<div class="stack info" bind:clientHeight={infoHeight}>
				<div>
					<h1>{local?.name ?? titleName(title)} <span class="muted year">{title.year ?? ''}</span></h1>
					<!-- who made it and facts about it (a series' creators and publisher, a book's
					     author and subjects), as its kind says -->
					{#if title.byline || title.facts?.length}<p class="byline">{#if title.byline}<strong>{title.byline}</strong>{/if}{#if title.facts?.length}<span class="muted">{(title.byline ? ' · ' : '') + title.facts.join(' · ')}</span>{/if}</p>{/if}
					{#if local?.tagline ?? extra.tagline}<p class="tagline">{local?.tagline ?? extra.tagline}</p>{/if}
					<!-- certification, rating, runtime, TMDB: spaced apart, no dots between -->
					<div class="row muted small facts">
						{#if extra.certification}<span><span class="cert">{extra.certification}</span></span>{/if}
						{#if extra.rating}<span class="rating" title={tx.viewers_rating}>★ {extra.rating.toFixed(1)}</span>{/if}
						{#if title.runtime}<span>{tx.min(title.runtime)}</span>{/if}
						{#if title.background_url ? title.background_url.includes("fanart.tv") : fanartBehind}<span><a href="https://fanart.tv" target="_blank" rel="noreferrer" >{tx.fanart_credit}</a></span>{/if}
						{#if title.tmdb_id && !title.gone}
							<span><a href={localUrl(`https://www.themoviedb.org/${series ? 'tv' : 'movie'}/${title.tmdb_id}`)} target="_blank" rel="noreferrer">{tx.tmdb}</a></span>
						{/if}
					</div>
					{#if title.genres.length}
						<div class="pills">{#each local?.genres.length ? local.genres : title.genres as g (g)}<span class="pill">{g}</span>{/each}</div>
					{/if}
					<!-- where it came from, without a TMDB key (their licences ask for credit) -->
					{#if extra.credits?.length}
						<div class="muted small credits">
							{tx.info_from} {#each extra.credits as cr, i (cr.url)}{i ? ' · ' : ''}<a href={localUrl(cr.url)} target="_blank" rel="noreferrer" title={cr.what}>{cr.name}</a>{/each}
						</div>
					{/if}
				</div>
				{#if strip.length}
					<div class="strip" aria-label={tx.tone_in_library}>
						{#each strip as [icon, text], i (i)}
							<span class="strip-item" class:ok={icon === 'check'}>
								<svg viewBox="0 0 16 16" aria-hidden="true">
									{#if icon === 'check'}<path d="M3 8.5l3 3 7-7" />
									{:else if icon === 'film'}<rect x="2" y="3" width="12" height="10" rx="1.5" /><path d="M5 3v10M11 3v10M2 8h3M11 8h3" />
									{:else if icon === 'disk'}<ellipse cx="8" cy="4" rx="5.5" ry="2" /><path d="M2.5 4v8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2V4M2.5 8c0 1.1 2.5 2 5.5 2s5.5-.9 5.5-2" />
									{:else if icon === 'sun'}<circle cx="8" cy="8" r="3" /><path d="M8 1v2M8 13v2M1 8h2M13 8h2M3 3l1.4 1.4M11.6 11.6L13 13M3 13l1.4-1.4M11.6 4.4L13 3" />
									{:else}<path d="M2 6h3l4-3v10l-4-3H2zM11.5 5.5a3.5 3.5 0 010 5M13.5 3.5a6.5 6.5 0 010 9" />{/if}
								</svg>
								{text}
							</span>
						{/each}
					</div>
				{/if}
				<!-- what it's about, under its name: an artist's from Wikipedia (its licence asks
				     for the link); every kind's alike, its first lines and More -->
				{#if about}<Blurb text={about.text} url={about.url} lines={4} />
				{:else if local?.overview ?? title.overview}<Blurb text={local?.overview ?? title.overview} lines={4} />{/if}
				{#if wanted}
					<div class="row">
						{#if wanted.state !== 'acquired' && keptGone(wanted.id)}
							<span class="muted small">{keptGone(wanted.id)}</span>
						{:else if wanted.state === 'missing' && wanted.monitored && (title.no_release_date || (title.available_from && title.available_from > todayIso()))}
							<span class="muted small with-icon"><StatusIcon tone="upcoming" />{notOut(title.available_from)}</span>
						{:else if !(wanted.state === 'acquired' && strip.length)}<Badge state={wanted.state} monitored={wanted.monitored} why={title.gone ? goneWhy(title) : ''} askedOnly={wanted.asked_only || !!title.gone} onServer={wanted.held && onServer(title.kind, title.tmdb_id)} />{/if}
						{#if wanted.lock === 'manual'}<span class="badge" title={tx.automatic_search_leaves_it_alone}>{tx.locked}</span>{/if}
						{#if goalNote(wanted)}<span class="muted small goal">{extrasFor(null).length ? `${mainRes}: ` : ''}{goalNote(wanted)}</span>{/if}
						{#each extrasFor(null) as w (w.id)}{#if goalNote(w)}<span class="muted small goal">{resOf(w.version_id)}: {goalNote(w)}</span>{/if}{/each}
						<span class="muted small">
							{wanted.last_search_at ? tx.searched_ago(ago(wanted.last_search_at)) : tx.never_searched}{wanted.next_search_at && new Date(wanted.next_search_at).getUTCFullYear() >= 9999 ? tx.held_by_server : wanted.next_search_at && wanted.state !== 'acquired' ? tx.next_ago(ago(wanted.next_search_at)) : ''}
						</span>
					</div>
					<!-- when it's out where (what searching waits for): beside its status -->
					{#if title.theatrical_date || title.digital_date || title.physical_date}
						<div class="row small muted dots">
							{#if title.theatrical_date}<span>{tx.cinemas(dayText(title.theatrical_date))}</span>{/if}
							{#if title.digital_date}<span>{tx.digital(dayText(title.digital_date))}</span>{/if}
							{#if title.physical_date}<span>{tx.disc(dayText(title.physical_date))}</span>{/if}
						</div>
					{/if}
					{@render refusedNote()}
					{@const watching = wanted.state === 'acquired' && !!watchAt}
					<div class="row actions">
						{#if watching}{@render plex()}{/if}
						{@render trailer()}
						<!-- searching: a button of its own, in front of the menu (every title page) -->
						<span class="search-and-menu"><button type="button" class="search-btn" onclick={searchNow} disabled={!!busy || wanted.state === 'acquired'} title={wanted.state === 'acquired' ? tx.nothing_missing : undefined}>{tx.search_missing}</button>
						<details class="more" bind:open={menuOpen}>
							<summary class="button" aria-label={tx.more_actions} title={tx.more_actions}>⋯</summary>
							<!-- only while open: a closed one still widens the page in Safari -->
							{#if menuOpen}
							<div class="menu" role="menu">
								<button role="menuitem" onclick={pick(interactive)} disabled={!!busy}>{tx.choose_a_release}</button>
								{#if wanted.state === 'acquired'}<button role="menuitem" onclick={pick(redownload)} disabled={!!busy}>{extraVersions.length ? tx.different_release_of(mainRes) : tx.download_a_different_release}</button>{/if}
								{#each extrasFor(null).filter((w) => w.state === 'acquired') as w (w.id)}<button role="menuitem" onclick={pick(() => differentRelease(`${title!.name} (${resOf(w.version_id)})`, `/wanted/${w.id}/redownload`))} disabled={!!busy}>{tx.different_release_of(resOf(w.version_id))}</button>{/each}
								{#if wanted.lock === 'manual'}<button role="menuitem" onclick={pick(unlock)} disabled={!!busy}>{tx.unlock}</button>{/if}
								<hr />
								{#if files.length || busyItem(wanted.state)}<button role="menuitem" onclick={pick(infoMovie)}>{tx.file_info}</button>{/if}
								{#if !sizeShown}<button role="menuitem" onclick={pick(() => (showSizes = true))}>{tx.show_file_sizes}</button>{/if}
								{@render saveCopy()}
								<button role="menuitem" onclick={pick(rescan)} disabled={!!busy} title={tx.count_files_already_in_its_folder}>{tx.rescan_folder}</button>
								<hr />
								<button role="menuitem" onclick={pick(refreshTitle)} disabled={!!busy} title={tx.read_again_from_tmdb}>{tx.refresh_info}</button>
								<button role="menuitem" onclick={pick(() => (picking = true))}>{tx.change_poster}</button>
								<button role="menuitem" onclick={pick(() => (pickingWide = true))}>{tx.change_background}</button>
								<hr />
								<button role="menuitem" class="danger" onclick={pick(remove)} disabled={!!busy}>{tx.remove_from_fetchbox}</button>
							</div>
							{/if}
						</details></span>
					</div>
					<div class="settings">
						<div class="set">
							<span class="set-label">{tx.quality}</span>
							<div class="set-value">
								<select aria-label={tx.quality} value={title.profile_id} onchange={(e) => setProfile(e.currentTarget.value)} disabled={!!busy}>
									{#each ownProfiles(title?.kind ?? '', profiles).filter((p) => !extraVersions.some((v) => v.profile_id === p.id)) as p (p.id)}<option value={p.id} selected={p.id === title.profile_id}>{p.name}</option>{/each}
								</select>
								<label class="inline">
									<input type="checkbox" checked={wanted.monitored} onchange={(e) => monitor(e.currentTarget.checked)} disabled={!!busy} />
									{tx.monitored}
								</label>
							</div>
						</div>
						<div class="set">
							<span class="set-label">{tx.start_searching}</span>
							<div class="set-value">
								<select aria-label={tx.start_searching} value={title.minimum_availability} onchange={(e) => setAvailability(e.currentTarget.value)} disabled={!!busy}>
									{#each AVAIL as [v, l] (v)}<option value={v} selected={v === title.minimum_availability}>{l}</option>{/each}
								</select>
								{#if title.no_release_date && wanted.state !== 'acquired'}
									<span class="muted small">{tx.no_release_date_waits}</span>
								{:else if title.available_from && wanted.state !== 'acquired'}
									<span class="muted small">{noHomeDate(title) ? tx.automatic_search_starts_no_date(dayText(title.available_from)) : tx.automatic_search_waits_until(dayText(title.available_from))}</span>
								{/if}
							</div>
						</div>
					</div>
				{:else if music}
					{#if title.albums}
						<div class="row small">
							<span class="badge ok with-icon"><StatusIcon tone="acquired" />{tx.downloaded(title.albums.acquired)}</span>
							{@render notHere(title.albums)}
							<span class="muted">{tx.of_albums_monitored(title.albums.monitored, title.albums.albums)}</span>
						</div>
					{/if}
					{@render refusedNote()}
					{@const watching = !!watchAt && !!title.albums && title.albums.acquired > 0 && !title.albums.missing}
					<div class="row actions">
						{#if watching}{@render plex()}{/if}
						{#if youtube?.id === title.id}<a class="button" href={localUrl(youtube.url)} target="_blank" rel="noreferrer">YouTube ↗</a>{/if}
						{#if filmPerson?.id === title.id}<a class="button" href="/add?person={filmPerson.tmdb}" title={tx.artist_movies_shows_hint}>{tx.artist_movies_shows}</a>{/if}
						<!-- searching: a button of its own, in front of the menu (every title page) -->
						<span class="search-and-menu"><button type="button" class="search-btn" onclick={searchNow} disabled={!!busy || !title.albums?.missing} title={title.albums?.missing ? tx.every_monitored_released_album_still_to : tx.nothing_missing}>{tx.search_missing}</button>
						<details class="more" bind:open={menuOpen}>
							<summary class="button" aria-label={tx.more_actions} title={tx.more_actions}>⋯</summary>
							<!-- only while open: a closed one still widens the page in Safari -->
							{#if menuOpen}
							<div class="menu" role="menu">
								{#if !watching && watchAt}<a role="menuitem" href={watchAt.url} target="_blank" rel="noreferrer">{tx.open_in_2(watchAt.app || 'Plex')}</a>{/if}
								{#if title.mbid && !title.gone}<a role="menuitem" href="https://musicbrainz.org/artist/{title.mbid}" target="_blank" rel="noreferrer">{tx.open_in_musicbrainz}</a>{/if}
								<hr />
								{#if files.length}<button role="menuitem" onclick={pick(infoTitle)}>{tx.file_info}</button>{/if}
								{#if !sizeShown}<button role="menuitem" onclick={pick(() => (showSizes = true))}>{tx.show_file_sizes}</button>{/if}
								{@render saveCopy()}
								<hr />
								<button role="menuitem" onclick={pick(() => (picking = true))}>{tx.change_picture}</button>
								<button role="menuitem" onclick={pick(() => (pickingWide = true))}>{tx.change_background}</button>
								<hr />
								<button role="menuitem" class="danger" onclick={pick(remove)} disabled={!!busy}>{tx.remove_from_fetchbox}</button>
							</div>
							{/if}
						</details></span>
					</div>
					<div class="settings">
						<div class="set">
							<span class="set-label">{tx.quality}</span>
							<div class="set-value">
								<select aria-label={tx.quality} value={title.profile_id} onchange={(e) => setProfile(e.currentTarget.value)} disabled={!!busy}>
									{#each ownProfiles('music', profiles) as p (p.id)}<option value={p.id} selected={p.id === title.profile_id}>{p.name}</option>{/each}
								</select>
							</div>
						</div>
						<div class="set">
							<span class="set-label">{tx.download}</span>
							<div class="set-value">
								<select aria-label={tx.download} value={title.monitor_mode} onchange={(e) => setMode(e.currentTarget.value)} disabled={!!busy}>
									{#each ARTIST_MODES as [v, l] (v)}<option value={v} selected={v === title.monitor_mode}>{l}</option>{/each}
								</select>
							</div>
						</div>
					</div>
				{:else if series}
					{#if title.episodes}
						<div class="row small">
							<span class="badge ok with-icon"><StatusIcon tone="acquired" />{tx.downloaded(title.episodes.acquired)}</span>
							{@render notHere(title.episodes)}
							<span class="muted">{tx.of_episodes_monitored(title.episodes.monitored, title.episodes.episodes)}</span>
						</div>
					{/if}
					{@render refusedNote()}
					{@const watching = !!watchAt && !!title.episodes && title.episodes.acquired > 0 && !title.episodes.missing}
					<div class="row actions">
						{#if watching}{@render plex()}{/if}
						{@render trailer()}
						<!-- searching: a button of its own, in front of the menu (every title page) -->
						<span class="search-and-menu"><button type="button" class="search-btn" onclick={searchNow} disabled={!!busy || !title.episodes?.missing} title={title.episodes?.missing ? tx.every_season_with_aired_episodes_still : tx.nothing_missing}>{tx.search_missing}</button>
						<details class="more" bind:open={menuOpen}>
							<summary class="button" aria-label={tx.more_actions} title={tx.more_actions}>⋯</summary>
							<!-- only while open: a closed one still widens the page in Safari -->
							{#if menuOpen}
							<div class="menu" role="menu">
								<button role="menuitem" onclick={pick(chooseTitle)} disabled={!!busy}>{tx.choose_a_release}</button>
								<hr />
								{#if !watching && watchAt}<a role="menuitem" href={watchAt.url} target="_blank" rel="noreferrer">{tx.open_in_2(watchAt.app || 'Plex')}</a>{/if}
								<hr />
								{#if files.length}<button role="menuitem" onclick={pick(infoTitle)}>{tx.file_info}</button>{/if}
								{#if !sizeShown}<button role="menuitem" onclick={pick(() => (showSizes = true))}>{tx.show_file_sizes}</button>{/if}
								{@render saveCopy()}
								<button role="menuitem" onclick={pick(rescan)} disabled={!!busy} title={tx.count_files_already_in_its_folder}>{tx.rescan_folder}</button>
								<hr />
								<button role="menuitem" onclick={pick(refreshTitle)} disabled={!!busy} title={tx.read_again_from_tmdb}>{tx.refresh_info}</button>
								<button role="menuitem" onclick={pick(() => (picking = true))}>{tx.change_poster}</button>
								<button role="menuitem" onclick={pick(() => (pickingWide = true))}>{tx.change_background}</button>
								<hr />
								<button role="menuitem" class="danger" onclick={pick(remove)} disabled={!!busy}>{tx.remove_from_fetchbox}</button>
							</div>
							{/if}
						</details></span>
					</div>
					<div class="settings">
						<div class="set">
							<span class="set-label">{tx.quality}</span>
							<div class="set-value">
								<select aria-label={tx.quality} value={title.profile_id} onchange={(e) => setProfile(e.currentTarget.value)} disabled={!!busy}>
									{#each ownProfiles(title?.kind ?? '', profiles).filter((p) => !extraVersions.some((v) => v.profile_id === p.id)) as p (p.id)}<option value={p.id} selected={p.id === title.profile_id}>{p.name}</option>{/each}
								</select>
							</div>
						</div>
						<div class="set">
							<span class="set-label">{tx.download}</span>
							<div class="set-value">
								<select aria-label={tx.download} value={title.monitor_mode} onchange={(e) => setMode(e.currentTarget.value)} disabled={!!busy}>
									{#each MODES as [v, l] (v)}<option value={v} selected={v === title.monitor_mode}>{l}</option>{/each}
								</select>
							</div>
						</div>
					</div>
				{:else if pluginTitle}
					{#if pluginItems.length}
						<div class="row small">
							<span class="badge ok with-icon"><StatusIcon tone="acquired" />{tx.downloaded(pluginItems.filter((i) => i.state === 'acquired').length)}</span>
							<span class="muted">{tx.of_monitored(pluginItems.filter((i) => i.monitored).length, pluginItems.length)}</span>
						</div>
					{/if}
					{@render refusedNote()}
					<div class="row actions">
						<!-- searching: a button of its own, in front of the menu (every title page) -->
						<span class="search-and-menu"><button type="button" class="search-btn" onclick={() => searchPlugin()} disabled={!!busy || !pluginItems.some((i) => i.monitored && i.state === 'missing')} title={pluginItems.some((i) => i.monitored && i.state === 'missing') ? tx.every_monitored_released_item_still_to : tx.nothing_missing}>{tx.search_missing}</button>
						<details class="more" bind:open={menuOpen}>
							<summary class="button" aria-label={tx.more_actions} title={tx.more_actions}>⋯</summary>
							<!-- only while open: a closed one still widens the page in Safari -->
							{#if menuOpen}
							<div class="menu" role="menu">
								{#if files.length}<button role="menuitem" onclick={pick(infoTitle)}>{tx.file_info}</button>{/if}
								{#if !sizeShown}<button role="menuitem" onclick={pick(() => (showSizes = true))}>{tx.show_file_sizes}</button>{/if}
								{@render saveCopy()}
								<button role="menuitem" onclick={pick(rescan)} disabled={!!busy} title={tx.count_files_already_in_its_folder}>{tx.rescan_folder}</button>
								<hr />
								<button role="menuitem" onclick={pick(refreshPlugin)} disabled={!!busy} title={tx.ask_the_plugin_again_for_its}>{tx.refresh_info}</button>
								<button role="menuitem" onclick={pick(() => (picking = true))}>{tx.change_picture}</button>
								<button role="menuitem" onclick={pick(() => (pickingWide = true))}>{tx.change_background}</button>
								<hr />
								<button role="menuitem" class="danger" onclick={pick(remove)} disabled={!!busy}>{tx.remove_from_fetchbox}</button>
							</div>
							{/if}
						</details></span>
					</div>
					{#if busy === 'search'}<p class="muted small">{tx.searching_your_indexers_for_each_this(itemWord)}</p>{:else if searchNote}<p class="small">{searchNote}</p>{/if}
					{#if pq || sizeShown || keep}
						<div class="settings">
							{#if pq}
								<div class="set">
									<span class="set-label">{tx.quality}</span>
									<div class="set-value">
										{#each pq.available as q (q)}
											<label class="inline"><input type="checkbox" checked={pq.qualities.includes(q)} onchange={(e) => togglePq(q, e.currentTarget.checked)} disabled={!!busy || (pq.qualities.length === 1 && pq.qualities.includes(q))} /> {q}</label>
										{/each}
										<label class="inline">{tx.good_enough_at_4}
											<select bind:value={pq.cutoff} disabled={!!busy}>{#each pq.qualities as q (q)}<option value={q}>{q}</option>{/each}</select>
										</label>
										<button class="small" onclick={savePq} disabled={!!busy}>{tx.save}</button>
									</div>
								</div>
							{/if}
							{@render sizes()}
							{@render keepSet()}
						</div>
					{/if}
				{/if}
				<!-- the set-once settings (other versions, file sizes, how long it's kept, its
				     folder): one line saying what they are, opening to change them; open by itself
				     when something there needs a look (on its way to being deleted, a move) -->
				{#if !pluginTitle || folder}
				<details class="once" open={onTheWay.length > 0 || editingFolder || undefined}>
					<summary><span class="set-label">{tx.keep_and_folder}</span><span class="once-sum"><span class="muted small">{onceSummary}</span></span></summary>
					{#if !pluginTitle}
						<div class="settings">
							{#if title.kind === 'movie'}{@render alsoKeep('movie')}{:else if series}{@render alsoKeep('show')}{/if}
							{@render sizes()}
							{@render keepSet()}
						</div>
					{/if}
				{#if folder}
					<!-- the title's folder, as this system sees it; Change moves it -->
					<div class="small where">
						<div class="where-head muted">
							<span>{tx.folder}{#if title.kind === 'music' && folder.path === folder.library_folder_path} {tx.one_folder_per_album}{/if}</span>
							{#if !(title.kind === 'music' && folder.path === folder.library_folder_path) && !editingFolder}
								<button class="change" onclick={() => ((newFolder = folder!.path), (moveFiles = true), (editingFolder = true))}>{tx.change_2}</button>
							{/if}
						</div>
						<div><Path path={folder.path} /></div>
					</div>
					{#if editingFolder}
						<form class="card stack small" onsubmit={saveFolder}>
							<label class="stack">
								<span>{tx.full_path(series ? tx.show_folder : music ? tx.artist_folder : pluginTitle ? tx.folder_word : tx.movie_folder)}</span>
								<input bind:value={newFolder} required spellcheck="false" aria-label={tx.new_folder} />
							</label>
							<label>
								<input type="checkbox" bind:checked={moveFiles} /> {tx.move_what_s_in} <Path path={folder.path} /> {tx.there}
							</label>
							<span class="muted">
								{tx.new_files_go_there_whatever_the(moveFiles
									? tx.move_everything
									: tx.files_stay)}
							</span>
							<div class="row">
								<button class="primary" disabled={busy === 'folder' || !newFolder.trim()}>{busy === 'folder' ? tx.moving_ellipsis : tx.save}</button>
								<button type="button" onclick={() => (editingFolder = false)}>{tx.cancel}</button>
							</div>
						</form>
					{/if}
				{/if}
				</details>
				{/if}
			</div>
		</div>

		{#if asks.length}
			<!-- friends and family asked for it: it's kept as long as they asked (the longest wins) -->
			<h2>{tx.requested}</h2>
			<ul class="asks">
				{#each asks as r (r.id)}
					<li class="card">
						<div>
							<strong>{r.user}</strong>
							<span class="muted small">{tx.asked(ago(r.created_at), r.source === 'watchlist' ? ' (Plex watchlist)' : '', keptText(r))}</span>
							{#if r.keep_asked}<span class="small warn-text">{tx.asks_to_keep_it}</span>{/if}
							{#if r.note}<div class="small muted">“{r.note}”</div>{/if}
						</div>
						<div class="row">
							{#if r.keep !== 'forever'}<button class="small" onclick={() => keepAsk(r, 'forever')}>{tx.keep_for_good}</button>{/if}
							{#if r.expires_at}
								<button class="small" onclick={() => keepAsk(r, 'extend')}>{tx.extend}</button>
								<button class="small" onclick={() => keepAsk(r, 'shorten')}>{tx.shorten}</button>
							{/if}
							<button class="small danger" onclick={() => keepAsk(r, 'remove')}>{tx.remove_now}</button>
						</div>
					</li>
				{/each}
			</ul>
		{/if}

		{#if pictureRow.length >= 2}
			<!-- four of its pictures; each opens them all as slides -->
			<div class="pics" class:wide={scenes.length > 0} class:square={title.kind === 'music' && !scenes.length}>
				{#each pictureRow.slice(0, 4) as p, i (p.url)}
					<button type="button" class="pic" onclick={() => (viewingPic = i)} aria-label={tx.show_picture_n_larger(i + 1, pictureRow.length)}>
						<img use:loads src={scenes.length ? fitting(p.url, 800) : smallPicture(p.url)} alt="" loading="lazy" />
					</button>
				{/each}
			</div>
			<Slides slides={pictureRow} bind:at={viewingPic} />
		{/if}
		{#if extra.trailer_url || Object.keys(seasonTrailers).length}
			<TrailerViewer bind:trailers={playing} />
		{/if}

		{#if extra.cast.length}
			<h2>{tx.cast}</h2>
			<CastList cast={extra.cast} />
		{/if}
		<!-- an artist's members (a band's), or the bands they're in: where a film's cast is -->
		{#if title.kind === 'music' && title.mbid && !title.gone}<BandPeople mbid={title.mbid} />{/if}
		<!-- related: a movie's after its cast; a show's, an artist's, a plugin kind's after its
		     own list (seasons, albums, issues), below -->
		{#if title.kind === 'movie'}
			<div class="related-wrap">
				<Related kind="movie" tmdbId={title.tmdb_id} again={relatedAgain} onpick={pickRelated} />
			</div>
		{/if}

		{#if music}
			{#each albumKinds as g (g.kind)}
				<h2>
					<button class="link" onclick={() => (showKinds = { ...showKinds, [g.kind]: !kindOpen(g.kind, g.items) })} aria-expanded={kindOpen(g.kind, g.items)}>
						{kindOpen(g.kind, g.items) ? '▾' : '▸'} {g.label} <span class="muted small">{g.items.length}</span>
					</button>
				</h2>
				{#if kindOpen(g.kind, g.items)}
					<!-- a list: each album with its details and what Wikipedia says; one opens in place -->
					<ul class="album-list">
						{#each g.items as a (a.id)}
							{@const ab = a.about?.[i18n.lang] ?? a.about?.en ?? null}
							{@const isOpen = !!openAlbum[a.id]}
							{@const disc = albumArt[a.mbid]?.disc}
							<li class="album-row" class:unmonitored={!a.wanted.monitored} class:selected={isOpen}>
								<div class="album-line">
									<button class="album-main" onclick={() => toggleAlbum(a)} aria-expanded={isOpen}>
										<!-- the name on its colour first; the cover fades in over it (see Cover) -->
										<!-- the disc sliding out from behind it, where fanart.tv has one (the user's key) -->
										<span class="art-wrap" class:with-disc={!!disc}>
											{#if disc}<img use:loads class="disc" src={disc} alt="" title={tx.fanart_credit} loading="lazy" />{/if}
											<span class="art"><Cover src={a.cover_url ?? albumArt[a.mbid]?.cover ?? null} name={a.name} fill radius="0" /></span>
										</span>
										<span class="a-text">
											<span class="a-name">{a.name}</span>
											<span class="small muted">
												<!-- some songs wanted, not all of it: that, beside its year -->
												{a.release_date?.slice(0, 4) ?? tx.no_date}{#if a.songs && a.wanted.monitored} · <span title={tx.only(a.songs.join(', '), a.release_date?.slice(0, 4) ?? '')}>{a.songs.length === 1 ? '1 song' : `${a.songs.length} songs`}</span>{/if}{a.tracks.length ? tx.tracks_len(a.tracks.length, albumLen(a)) : ''}
											</span>
											{#if ab && !isOpen}<span class="a-about small">{ab.text}</span>{/if}
										</span>
									</button>
									<span class="a-state small">
										{#if a.wanted.state === 'missing' && !a.wanted.monitored}{@render stateIcon(tx.not_monitored, 'unmonitored', '')}{:else if a.wanted.state === 'missing' && !released(a)}{@render stateIcon(notOut(a.release_date), 'upcoming', '')}{:else}<Badge state={a.wanted.state} why={title.gone ? goneWhy(title) : ''} askedOnly={a.wanted.asked_only || !!title.gone} iconOnly />{/if}
										<label class="monitor" title={tx.want_every_song}><input type="checkbox" aria-label={tx.monitored_2(a.name)} checked={albumWhole(a)} indeterminate={albumSome(a)} onchange={(e) => tickAlbum(a, e.currentTarget)} disabled={!!busy} /><span class="mon-word">{tx.monitored}</span></label>
										<RowMenu
											disabled={!!busy}
											items={[
												(a.wanted.state === 'acquired' || busyItem(a.wanted.state)) && { label: tx.file_info, run: () => infoAlbum(a) },
												{ label: tx.choose_a_release, run: () => chooseAlbum(a), disabled: !released(a) },
												a.wanted.state === 'acquired' && { label: tx.download_a_different_release, run: () => differentRelease(a.name, `/wanted/${a.wanted.id}/redownload`) },
												mine(a) && { label: tx.remove_from_fetchbox, run: () => removeAlbum(a), danger: true }
											]}
										/>
									</span>
								</div>
								{#if isOpen}
									<div class="album-open">
										{#if ab}<Blurb text={ab.text} url={ab.url} lines={6} small />{/if}
										{#if a.songs && a.wanted.monitored}
											<div class="small">
												{tx.only_the_rest_isn_t_downloaded(a.songs.join(', '))}
												<button class="link small" onclick={() => wantWhole(a)} disabled={!!busy}>{tx.get_the_whole(a.kind === 'single' ? 'single' : 'album')}</button>
											</div>
										{/if}
										<div class="row">
											{#if editions[a.id]?.length}
												<label class="inline small edition">
													{tx.edition}
													<select value={a.edition_mbid ?? ''} onchange={(e) => chooseEdition(a, e.currentTarget.value)} disabled={!!busy}>
														{#each editions[a.id] as e (e.mbid)}<option value={e.mbid} selected={e.mbid === a.edition_mbid}>{editionLabel(e)}</option>{/each}
													</select>
												</label>
											{/if}
										</div>
										{#if a.tracks.length}
											<table class="tracks">
												<tbody>
													{#each a.tracks as t, i (t.id)}
														{#if multiDisc(a) && (i === 0 || a.tracks[i - 1].disc !== t.disc)}
															<!-- a disc's own box over its songs' (all, none, or some: –) -->
															{@const on = a.tracks.filter((x) => x.disc === t.disc)}
															{@const n = on.filter((x) => songWanted(a, x)).length}
															<tr class="disc-head">
																<td class="tick"><input type="checkbox" aria-label={tx.disc_of(t.disc, a.name)} checked={n === on.length} indeterminate={n > 0 && n < on.length} onchange={(e) => tickDisc(a, t.disc, e.currentTarget)} disabled={!!busy || on.some((x) => !x.recording)} /></td>
																<td colspan="4"><strong>{tx.disc_n(t.disc)}</strong></td>
															</tr>
														{/if}
														<tr class:other={!songWanted(a, t)}>
															<!-- wanted or not: ticked here (unticking one you have asks about its file) -->
															<td class="tick"><input type="checkbox" aria-label={tx.monitored_2(t.name)} checked={songWanted(a, t)} onchange={(e) => tickSong(a, t, e.currentTarget)} disabled={!!busy || !t.recording} /></td>
															<td class="num muted">{multiDisc(a) ? `${t.disc}-` : ''}{t.number}</td>
															<td>{t.name}{#if t.here}<span class="track-here" title={tx.chip_in_library.replace('✓ ', '')}><Badge state="acquired" iconOnly /></span>{:else if songWanted(a, t) && a.wanted.monitored && a.wanted.state === 'missing' && released(a)}<span class="track-here"><Badge state="missing" askedOnly={a.wanted.asked_only || !!title.gone} iconOnly /></span>{/if}</td>
															<td class="muted small">{fmtLen(t.length_ms)}</td>
															<td class="act">
																<RowMenu
																	disabled={!!busy || !t.recording}
																	label={tx.more_for(t.name)}
																	items={[
																		{ label: tx.choose_a_release, run: () => chooseSong(a, t), disabled: !released(a) },
																		songWanted(a, t) && { label: tx.remove_from_fetchbox, run: () => removeSong(a, t), danger: true }
																	]}
																/>
															</td>
														</tr>
													{/each}
												</tbody>
											</table>
										{:else}
											<p class="muted small">{tx.the_track_list_is_fetched_from}</p>
										{/if}
									</div>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
			{/each}
		{/if}

		{#snippet itemState(i: (typeof pluginItems)[number])}{#if i.state !== 'acquired' && keptGone(i.id)}{@render stateIcon(keptGone(i.id), 'unmonitored', '')}{:else if i.state === 'missing' && i.monitored && (!i.released || i.released > todayIso())}{@render stateIcon(notOut(i.released), 'upcoming', '')}{:else}<Badge state={i.state} monitored={i.monitored} iconOnly />{/if}{#if i.quality}<span class="muted small"> {i.quality}</span>{/if}{#if keptLabel(i.id)}<span class="muted small kept"> {keptLabel(i.id)}</span>{/if}{/snippet}
		{#if pluginTitle && pluginItems.length}
			<h2>{pluginItems.length} {itemWord}{pluginItems.length === 1 ? '' : 's'}</h2>
			<div class="table-wrap">
				<table class="episodes">
					<colgroup>
						<col class="c-num" /><col class="c-name" /><col class="c-date" /><col class="c-state" /><col class="c-mon" /><col class="c-act" /><col class="c-rest" />
					</colgroup>
					<thead>
						<!-- every item at once, lined up with theirs: wanted, and Search for all missing -->
						<tr class="season-head">
							<td colspan="4"><strong>{tx.all_s(itemWord)}</strong> <span class="muted small">{tx.of_monitored(pluginItems.filter((i) => i.monitored).length, pluginItems.length)}</span></td>
							<td class="mon">
								<label class="monitor" title={tx.every_monitored_or_none(itemWord)}><input type="checkbox" aria-label={tx.all_s_monitored(itemWord)} checked={pluginItems.every((i) => i.monitored)} indeterminate={pluginItems.some((i) => i.monitored) && !pluginItems.every((i) => i.monitored)} onchange={(e) => monitorAll(e.currentTarget.checked)} disabled={!!busy} /><span class="mon-word">{tx.monitored}</span></label>
							</td>
							<td class="act"></td>
							<td class="rest"></td>
						</tr>
					</thead>
					<tbody>
						{#each pluginItems as i (i.id)}
							<tr class:unmonitored={!i.monitored}>
								<td class="num muted">{i.number ?? ''}</td>
								<td>
									<!-- its cover and what it's about, when its kind says (an issue's) -->
									{#if i.poster_url || i.overview}
										<div class="item-line">
											{#if i.poster_url}<span class="item-art"><Cover src={i.poster_url} name={i.name ?? `#${i.number ?? ''}`} fill radius="3px" /></span>{/if}
											<span class="a-text">
												<span>{i.name ?? `#${i.number ?? ''}`}</span>
												{#if i.overview}<span class="item-about"><Blurb text={i.overview} lines={2} small /></span>{/if}
												
											</span>
										</div>
									{:else}{i.name ?? `#${i.number ?? ''}`}{/if}
								</td>
								<td class="muted small date">{i.released ?? ''}</td>
								<td class="state">{@render itemState(i)}</td>
								<td class="mon"><label class="monitor"><input type="checkbox" aria-label={tx.monitored_2(itemLabel(i))} checked={i.monitored} onchange={(ev) => monitorItem(i, ev.currentTarget.checked)} disabled={!!busy} /><span class="mon-word">{tx.monitored}</span></label></td>
								<td class="act">
									<RowMenu
										disabled={!!busy}
										items={[
											(i.state === 'acquired' || busyItem(i.state)) && { label: tx.file_info, run: () => infoItem(i) },
											{ label: tx.choose_a_release, run: () => chooseItem(i) },
											'-',
											...itemActionsHere.filter((a) => !a.needs_file || i.state === 'acquired').map((a) => ({ label: srv(a.label), run: () => runItem(a, i.id) }))
										]}
									/>
								</td>
								<td class="rest"></td>
							</tr>
							<!-- phones: what it's about on its own line under it, the full width -->
							{#if i.overview}<tr class="phone-about" class:unmonitored={!i.monitored}><td colspan="7"><Blurb text={i.overview} lines={3} small /></td></tr>{/if}
						{/each}
					</tbody>
				</table>
			</div>
		{/if}

		{#if series}
			<h2>{tx.seasons}</h2>
			{#each [...seasons].sort((a, b) => (a.number === 0 ? 1 : b.number === 0 ? -1 : b.number - a.number)) as x (x.number)}
				{@const seasonPlugins = groupActionsHere.filter((a) => !a.needs_file || x.episodes.some((e) => e.wanted.state === 'acquired'))}
				<div class="card season">
					<!-- the season's line shares the episodes' columns: its checkbox above theirs, its Search above theirs -->
					<div class="table-wrap">
						<table class="episodes">
							<colgroup>
								<col class="c-num" /><col class="c-name" /><col class="c-date" /><col class="c-state" /><col class="c-mon" /><col class="c-act" /><col class="c-rest" />
							</colgroup>
							<thead>
								<tr class="season-head" class:stacked={stacked[x.number]}>
									<td colspan="4">
										<div class="season-name" use:lineUp={x.number}>
											<!-- every season's line alike: a placeholder where TMDB has no poster (yet);
											     the poster opens the season in Plex when Plex has it -->
											{#if seasonPosters[x.number]}
												{@const plexSeason = watchAt?.seasons?.[String(x.number)]}
												{#if plexSeason}
													<a class="season-poster-link" href={plexSeason} target="_blank" rel="noreferrer" title={tx.in_4(seasonName(x.number), serverApp)}><span class="season-poster"><Cover src={seasonPosters[x.number]} name={seasonName(x.number)} alt={tx.in_4(seasonName(x.number), serverApp)} fill radius="4px" /></span></a>
												{:else}<span class="season-poster"><Cover src={seasonPosters[x.number]} name={seasonName(x.number)} fill radius="4px" /></span>{/if}
											{:else if Object.keys(seasonPosters).length}<span class="season-poster"><Cover name={seasonName(x.number)} fill radius="4px" /></span>{/if}
											<button class="link season-btn" onclick={() => (open = { ...open, [x.number]: !open[x.number] })} aria-expanded={!!open[x.number]}>
												<!-- computers: the name and its count on one line, the line the season's
												     buttons, tick box and Search are on; the note and bar under it, with an
												     unseen copy over it so the line stays the row's middle. Phones: stacked -->
												<span class="season-label">
													<span class="season-under ghost" aria-hidden="true">{@render seasonUnder(x)}</span>
													<span class="season-line">
														<span>{open[x.number] ? '▾' : '▸'} <strong>{seasonName(x.number)}</strong></span>
														<span class="muted small">{seasonCount(x)}</span>
														{#each seasonVersions(x) as sv (sv.v.id)}<span class="ver-chip" class:done={sv.have === sv.n}>{tx.version_count(sv.v.resolution, sv.have, sv.n)}</span>{/each}
													</span>
													<span class="season-under">{@render seasonUnder(x)}</span>
												</span>
											</button>
											<!-- the season's trailers (▶; the title's are at the top), beside its name;
											     everything else it can do is in its ⋯ menu -->
											<span class="season-acts">
												{#if seasonTrailers[x.number]}
													{@const vids = seasonTrailers[x.number]}
													<a class="button small season-trailer" href={localUrl(vids[0].url)} target="_blank" rel="noreferrer" title={tx.trailer} aria-label={tx.trailer} onclick={(e) => {
														if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0 || !youtubeId(vids[0].url)) return;
														e.preventDefault();
														playing = vids;
													}}><svg viewBox="0 0 10 12" aria-hidden="true"><path d="M0 0l10 6-10 6z" /></svg></a>
												{/if}
												<!-- phones: the season's Monitored here, under its name (its column is
												     only as wide as a tick box there) -->
												<label class="monitor phone-mon" title={x.episodes.length ? tx.want_every_episode : tx.want_season_listed}>
													<input
														type="checkbox"
														aria-label={tx.whole_season_monitored}
														checked={x.episodes.length ? ticked(x) === x.episodes.length : x.monitored}
														indeterminate={ticked(x) > 0 && ticked(x) < x.episodes.length}
														onchange={(e) => tickSeason(x, e.currentTarget)}
														disabled={!!busy}
													/><span class="mon-word">{tx.monitored}</span>
												</label>
											</span>
										</div>
									</td>
									<!-- the whole season's Monitored, over its episodes' own -->
									<td class="mon">
										<!-- what its episodes are: all ticked, none, or some (–); clicking ticks or
										     unticks them all (a season with none listed yet: its own setting) -->
										<label class="monitor" title={x.episodes.length ? tx.want_every_episode : tx.want_season_listed}>
											<input
												type="checkbox"
												aria-label={tx.whole_season_monitored}
												checked={x.episodes.length ? ticked(x) === x.episodes.length : x.monitored}
												indeterminate={ticked(x) > 0 && ticked(x) < x.episodes.length}
												onchange={(e) => tickSeason(x, e.currentTarget)}
												disabled={!!busy}
											/><span class="mon-word">{tx.monitored}</span>
										</label>
									</td>
									<td class="act">
										<RowMenu
											disabled={!!busy}
											items={[
												x.episodes.some((e) => e.wanted.state === 'acquired' || busyItem(e.wanted.state)) && { label: tx.file_info, run: () => infoSeason(x) },
												{ label: tx.choose_a_release, run: () => chooseSeason(x.number) },
												x.episodes.some((e) => e.wanted.state === 'acquired') && {
													label: seasonVersions(x).length ? tx.different_release_of(mainRes) : tx.download_a_different_release,
													run: () => differentRelease(`${title!.name} ${seasonName(x.number)}`, `/titles/${id}/seasons/${x.number}/redownload`)
												},
												'-',
												(canVersion || seasonVersions(x).length > 0) && x.episodes.length > 0 && { label: tx.versions_menu, run: () => addVersion({ season: x.number }, seasonName(x.number), 'season') },
												ticked(x) > 0 && { label: tx.remove_from_fetchbox, run: () => removeSeason(x), danger: true },
												'-',
												...seasonPlugins.map((a) => ({ label: srv(a.label), run: () => runItem(a, `${title!.id}:${x.number}`) }))
											]}
										/>
									</td>
									<td class="rest"></td>
								</tr>
							</thead>
							{#if open[x.number]}
								<tbody>
									{#each x.episodes as e (e.id)}
										<tr class:unmonitored={!e.wanted.monitored} class="ep {haveAny(e) ? 'got' : !aired(e) ? 'upcoming' : e.wanted.monitored && e.wanted.state === 'missing' ? (e.wanted.held && onServer('series', title.tmdb_id) ? 'got' : looksFor(e.wanted.asked_only || !!title.gone) ? 'wanting' : 'waiting') : ''}">
											<td class="num muted">{e.number}</td>
											<td>
												<span class="ep-name">
													{#if stills[`${x.number}:${e.number}`]}
														{#if plexEp(x.number, e)}<a class="still-link" href={plexEp(x.number, e)} target="_blank" rel="noreferrer" title={tx.watch_in(serverApp)}><span class="still"><img use:loads src={stills[`${x.number}:${e.number}`]} alt={tx.watch_in(serverApp)} loading="lazy" /></span></a>
														{:else}<span class="still"><img use:loads src={stills[`${x.number}:${e.number}`]} alt="" loading="lazy" /></span>{/if}
													{/if}
													<span class="ep-text">{#if plexEp(x.number, e)}<a class="ep-link" href={plexEp(x.number, e)} target="_blank" rel="noreferrer" title={tx.watch_in(serverApp)}>{epName(x.number, e) ?? tx.episode_n(e.number)}</a>{:else}{epName(x.number, e) ?? tx.episode_n(e.number)}{/if}
														<!-- what happens in it: its first lines, More for the rest -->
														{#if e.overview}<span class="item-about"><Blurb text={e.overview} lines={2} small /></span>{/if}
														{#each lookingNotes(e) as note (note)}<span class="muted small goal">{note}</span>{/each}
														{#if keptLabel(e.wanted.id)}<span class="phone-state"><span class="muted small kept">{keptLabel(e.wanted.id)}</span></span>{/if}
														{#if extrasFor(e.id).length}{@const vs = versionsOf(e.wanted, extrasFor(e.id))}{#if vs.have.length || vs.coming.length}<span class="ver-phone">{@render versionLine(e.wanted, extrasFor(e.id))}</span>{/if}{/if}
													</span>
												</span>
											</td>
											<td class="muted small date">{e.air_date ? dayText(e.air_date) : ''}</td>
											<td class="state">
												{#if extrasFor(e.id).length && versionsOf(e.wanted, extrasFor(e.id)).have.length}
													<span class="ver-desk">{@render versionLine(e.wanted, extrasFor(e.id))}</span>
													<span class="ver-mob"><Badge state="acquired" iconOnly /></span>
												{:else}
													{@render stateIcon(epState(e), e.wanted.state === 'missing' && e.wanted.monitored && !aired(e) ? 'upcoming' : 'unmonitored', e.wanted.state, e.wanted.asked_only, e.wanted.held)}
													{#if extrasFor(e.id).length && versionsOf(e.wanted, extrasFor(e.id)).coming.length}<span class="ver-desk">{@render versionLine(e.wanted, extrasFor(e.id))}</span>{/if}
												{/if}
												{#if keptLabel(e.wanted.id)}<span class="muted small kept">{keptLabel(e.wanted.id)}</span>{/if}
											</td>
											<td class="mon">
												<label class="monitor"><input type="checkbox" aria-label={tx.monitored_2(epCode(x.number, e))} checked={e.wanted.monitored} onchange={(ev) => tickEpisode(x, e, ev.currentTarget)} disabled={!!busy} /><span class="mon-word">{tx.monitored}</span></label>
											</td>
											<td class="act">
												<RowMenu
													disabled={!!busy}
													items={[
														(e.wanted.state === 'acquired' || busyItem(e.wanted.state)) && { label: tx.file_info, run: () => infoEpisode(x.number, e) },
														{ label: tx.choose_a_release, run: () => chooseEpisode(x.number, e), disabled: !aired(e) },
														e.wanted.state === 'acquired' && {
															label: extrasFor(e.id).length ? tx.different_release_of(mainRes) : tx.download_a_different_release,
															run: () => differentRelease(`${title!.name} ${epCode(x.number, e)}`, `/wanted/${e.wanted.id}/redownload`)
														},
														...extrasFor(e.id)
															.filter((w) => w.state === 'acquired')
															.map((w) => ({
																label: tx.different_release_of(resOf(w.version_id)),
																run: () => differentRelease(`${title!.name} ${epCode(x.number, e)} (${resOf(w.version_id)})`, `/wanted/${w.id}/redownload`)
															})),
														'-',
														(canVersion || extrasFor(e.id).length > 0) && { label: tx.versions_menu, run: () => addVersion({ itemIds: [e.wanted.id] }, epCode(x.number, e), 'episode') },
														e.wanted.monitored && { label: tx.remove_from_fetchbox, run: () => removeEpisode(x, e), danger: true },
														'-',
														...itemActionsHere.filter((a) => !a.needs_file || e.wanted.state === 'acquired').map((a) => ({ label: srv(a.label), run: () => runItem(a, e.wanted.id) }))
													]}
												/>
											</td>
											<td class="rest"></td>
										</tr>
										<!-- phones: what happens in it on its own line under it, the full width -->
										{#if e.overview}<tr class:unmonitored={!e.wanted.monitored} class="phone-about ep {e.wanted.state === 'acquired' ? 'got' : !aired(e) ? 'upcoming' : e.wanted.monitored && e.wanted.state === 'missing' ? (e.wanted.held && onServer('series', title.tmdb_id) ? 'got' : looksFor(e.wanted.asked_only || !!title.gone) ? 'wanting' : 'waiting') : ''}"><td colspan="7"><Blurb text={e.overview} lines={3} small /></td></tr>{/if}
									{/each}
								</tbody>
							{/if}
						</table>
					</div>
				</div>
			{/each}
		{/if}

		{#if title.kind !== 'movie'}
			<div class="related-wrap">
				<Related kind={title.kind} tmdbId={title.kind === 'movie' || title.kind === 'series' ? title.tmdb_id : null} titleId={pluginTitle ? title.id : null} artist={title.kind === 'music' ? title.name : null} artistMbid={title.kind === 'music' ? title.mbid : null} noun={kindWord} again={relatedAgain} onpick={pickRelated} />
			</div>
		{/if}

		<ReleasesDialog ask={choosing} busy={!!busy} onGrab={grab} onclose={() => (choosing = null)} />
		<FileInfoDialog
			info={fileInfo}
			busy={!!busy}
			paths={(f) => fullPath(f)}
			linkWords={LINK}
			onDelete={(f) => {
				fileInfo = null;
				deleteFile(f);
			}}
			onclose={() => (fileInfo = null)}
		/>
		<VersionDialog ask={versionAsk} busy={!!busy} onclose={() => (versionAsk = null)} />

		<PluginBits onchanged={load} titleId={title.id} kind={title.kind} itemId={title.kind === 'movie' ? (title.wanted[0]?.id ?? null) : null} hasFile={files.length > 0} />


		<Section id="history" title={tx.history} summary={historyLine()}>
		{#if history.length === 0}
			<p class="muted">{tx.nothing_yet}</p>
		{:else}
			<ol class="timeline">
				{#each grouped as { h, n } (h.id)}
					{@const [icon, tone] = MARK[h.type] ?? ['dot', 'muted']}
					<li>
						<span class="mark {tone}" aria-hidden="true">
							{#if icon === 'down'}<StatusIcon tone="downloading" />
							{:else if icon === 'check'}<StatusIcon tone="acquired" />
							{:else}
								<svg class="ev" viewBox="0 0 16 16">
									{#if icon === 'up'}<path d="M8 12.8V5.6M4.9 8.5L8 5.4l3.1 3.1M4.2 2.7h7.6" />
									{:else if icon === 'cross'}<path d="M4.6 4.6l6.8 6.8M11.4 4.6l-6.8 6.8" />
									{:else if icon === 'minus'}<path d="M4 8h8" />
									{:else if icon === 'plus'}<path d="M8 4v8M4 8h8" />
									{:else if icon === 'ring'}<circle cx="8" cy="8" r="4.6" stroke-dasharray="2.4 1.9" />
									{:else if icon === 'diamond'}<path class="solid" d="M8 3.2l4.8 4.8L8 12.8 3.2 8z" />
									{:else}<circle class="solid" cx="8" cy="8" r="1.8" />{/if}
								</svg>
							{/if}
						</span>
						<div class="event">
							<div class="spread">
								<span><strong>{EVENTS[h.type] ?? h.type}</strong>{#if n > 1}<span class="muted small count">{tx.episodes_2(n)}</span>{/if}</span>
								<span class="muted small when" title={new Date(h.created_at).toLocaleString(i18n.locale)}>{ago(h.created_at)}</span>
							</div>
							{#if describe(h)}<div class="small what">{describe(h)}</div>{/if}
						</div>
					</li>
				{/each}
			</ol>
		{/if}
		</Section>
	{/if}
	<PictureChooser
		title={picking && title ? title : null}
		onclose={() => (picking = false)}
		onchanged={(t) => {
			title = t;
			if (local) local = { ...local, poster_url: null }; // (the one chosen, in every language)
		}}
	/>
	<PictureChooser
		wide
		title={pickingWide && title ? title : null}
		onclose={() => (pickingWide = false)}
		onchanged={(t) => (title = t)}
	/>
</main>

{#if saving && title}<SaveFiles titleId={title.id} name={title.name} onclose={() => (saving = false)} />{/if}

<!-- Notices float at the bottom, over the page, without moving it: what an action did
     (gone after a few seconds), an error (until closed), a plugin's answer -->
<div class="toasts">
	{#if error && title !== null}
		<p class="notice error" role="alert">{error}<button class="dismiss" onclick={() => (error = '')} aria-label={tx.dismiss}>×</button></p>
	{/if}
	{#if message}
		<p class="notice" role="status">{message}<button class="dismiss" onclick={() => (message = '')} aria-label={tx.dismiss}>×</button></p>
	{/if}
	{#if toast}<p class="notice" role="status">{toast}{#if addedLink} <a href={addedLink} onclick={() => (toast = '')}>{tx.explore_open}</a>{/if}</p>{/if}
</div>
<!-- a related title's Add dialog, here (not inside the notices: they let clicks through) -->
{#if addEmbed}<AddPage embedded={addEmbed} />{/if}
{#if pluginEmbed && pluginKind}<PluginKindAdd kind={pluginKind} embedded={pluginEmbed} />{/if}

<style>
	/* its series: headed as the cast is */
	.related-wrap :global(.related h3) {
		font-size: 1.25rem;
		margin-top: 1rem;
	}
	/* "Search missing" and the ⋯ menu: kept side by side (a narrow row wraps them together) */
	.search-and-menu {
		display: inline-flex;
		align-items: center;
		gap: inherit;
		flex-wrap: nowrap;
	}
	.nowrap {
		white-space: nowrap;
	}
	/* (not its ⋯: a dimmed cell would draw its menu under the rows after it) */
	tr.other td:not(.act):not(.tick) {
		opacity: 0.5;
	}
	.toasts {
		position: fixed;
		left: 50%;
		bottom: 1rem;
		transform: translateX(-50%);
		z-index: 20;
		width: max-content;
		max-width: min(36rem, calc(100vw - 2rem));
		display: grid;
		gap: 0.5rem;
		pointer-events: none;
	}
	.toasts > .notice {
		margin: 0;
		display: flex;
		align-items: flex-start;
		gap: 0.75rem;
		box-shadow: 0 4px 16px rgb(0 0 0 / 0.35);
		pointer-events: auto;
		animation: toast-in 0.2s ease;
	}
	@keyframes toast-in {
		from {
			opacity: 0;
			transform: translateY(0.5rem);
		}
	}
	.dismiss {
		margin-left: auto;
		border: 0;
		background: none;
		padding: 0 0.15rem;
		font-size: 1.15rem;
		line-height: 1;
		color: inherit;
		opacity: 0.7;
		cursor: pointer;
	}
	.dismiss:hover:not(:disabled) {
		opacity: 1;
		background: none;
	}
	.head {
		display: flex;
		gap: 1.5rem;
		align-items: flex-start;
	}
	/* A scene from the title behind the whole header, evenly toned down so the text on it
	   stays readable in every theme; the poster sits on top of it */
	/* The hero: the scene runs the page's full width, taller, and fades into the page */
	.head.backdrop {
		/* the page's full width (edge to edge, never past it: Safari on phones would let the
		   page pan sideways), from right under the top bar */
		padding: 3.5rem max(1.25rem, calc((var(--page-width, 100%) - 100%) / 2)) 1.5rem;
		margin: calc(-1 * var(--main-top, 1.5rem)) calc((100% - var(--page-width, 100%)) / 2) 0;
		min-height: 22rem;
	}
	/* the page: the layer the picture behind its header is drawn in (under what follows),
	   and what it's measured against */
	.title-page {
		position: relative;
		isolation: isolate;
	}
	/* the whole picture: the page's width at the picture's own shape (TMDB's and fanart's
	   scenes are 16:9), behind the header and on under it, but never past the page's
	   content (cut off there, faded); evenly dimmed so any text on it reads, in every
	   theme. Nothing on the page moves for it */
	.head.backdrop::before {
		content: '';
		position: absolute;
		top: 0;
		left: calc((100% - var(--page-width, 100%)) / 2);
		width: var(--page-width, 100%);
		height: min(calc(var(--page-width, 100vw) * 9 / 16), 100%);
		z-index: -1;
		pointer-events: none;
		background-image:
			linear-gradient(
				to bottom,
				color-mix(in srgb, var(--bg) 72%, transparent) 0%,
				color-mix(in srgb, var(--bg) 72%, transparent) 80%,
				var(--bg) 100%
			),
			var(--backdrop);
		background-size: cover;
		background-position: center top;
	}
	.hero h1 {
		font-size: clamp(1.75rem, 3.2vw, 2.6rem);
		line-height: 1.1;
		letter-spacing: -0.01em;
	}
	.hero h1 .year {
		font-weight: 400;
	}
	.tagline {
		margin: 0.2rem 0 0.4rem;
		font-style: italic;
		font-size: 1.05rem;
		color: var(--muted);
	}
	.cert {
		border: 1px solid currentColor;
		border-radius: 3px;
		padding: 0 0.3rem;
		font-weight: 600;
		font-size: 0.8em;
	}
	.rating {
		color: var(--warn);
		font-weight: 600;
	}
	.facts {
		column-gap: 0.75rem;
	}
	.credits {
		margin-top: 0.4rem;
	}
	.pills {
		display: flex;
		flex-wrap: wrap;
		gap: 0.35rem;
		margin-top: 0.5rem;
	}
	.pill {
		font-size: 0.8rem;
		padding: 0.15rem 0.6rem;
		border-radius: 999px;
		border: 1px solid var(--border);
		background: color-mix(in srgb, var(--surface) 75%, transparent);
	}
	.strip {
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem 1rem;
		padding: 0.5rem 0.75rem;
		border-radius: var(--radius);
		background: color-mix(in srgb, var(--surface) 94%, transparent);
		border: 1px solid var(--border);
		font-size: 0.9rem;
		width: fit-content;
		max-width: 100%;
	}
	.strip-item {
		display: inline-flex;
		align-items: center;
		gap: 0.35rem;
	}
	.strip-item.ok {
		color: var(--ok);
		font-weight: 600;
	}
	.strip svg {
		width: 1rem;
		height: 1rem;
		fill: none;
		stroke: currentColor;
		stroke-width: 1.5;
		stroke-linecap: round;
		stroke-linejoin: round;
		opacity: 0.85;
	}
	/* one main button, the rest in ⋯ */
	.actions {
		align-items: center;
	}
	.more {
		position: relative;
	}
	.more summary {
		list-style: none;
		cursor: pointer;
		font-weight: 700;
		letter-spacing: 0.05em;
	}
	.more summary::-webkit-details-marker {
		display: none;
	}
	.menu {
		position: absolute;
		z-index: 15;
		top: calc(100% + 0.3rem);
		left: 0;
		min-width: 12rem;
		max-width: 20rem;
		display: grid;
		padding: 0.3rem;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: var(--radius);
		box-shadow: var(--shadow, 0 6px 20px rgb(0 0 0 / 0.3));
	}
	.refused {
		margin: 0.6rem 0;
		padding: 0.6rem 0.8rem;
		border-radius: var(--radius);
		background: var(--warn-bg, var(--surface-2));
		overflow-wrap: anywhere;
	}
	.refused p {
		margin: 0 0 0.5rem;
	}
	.menu:global(.flip) {
		left: auto;
		right: 0;
	}
	.menu > button,
	.menu > a {
		text-align: left;
		border: 0;
		background: none;
		padding: 0.45rem 0.6rem;
		border-radius: calc(var(--radius) - 2px);
		color: var(--text);
		font: inherit;
		cursor: pointer;
	}
	.menu > button:hover:not(:disabled),
	.menu > a:hover {
		background: var(--surface-2);
		text-decoration: none;
	}
	.menu > button.danger {
		color: var(--error);
	}
	/* the link takes no room of its own: the poster sizes as before */
	.poster-link {
		display: contents;
	}
	.poster-link:hover .poster,
	.poster-link:focus-visible .poster {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	/* seasons */
	/* the poster beside the season's name, centred on it (button.link lines things up by
	   their text, which left the poster sitting high) */
	.season-poster-link {
		display: flex;
		flex: none;
		border-radius: 4px;
	}
	.season-poster-link:hover .season-poster,
	.season-poster-link:focus-visible .season-poster,
	.still-link:hover .still,
	.still-link:focus-visible .still {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	.still-link {
		display: flex;
		flex: none;
		position: relative;
	}
	/* a play mark on an episode Plex has */
	.still-link::after {
		content: '▶';
		position: absolute;
		inset: 0;
		display: grid;
		place-items: center;
		color: #fff;
		font-size: 1.1rem;
		text-shadow: 0 1px 4px rgb(0 0 0 / 0.7);
		opacity: 0;
		transition: opacity 0.15s ease;
	}
	.still-link:hover::after,
	.still-link:focus-visible::after {
		opacity: 1;
	}
	.ep-link {
		color: inherit;
	}
	.ep-link:hover {
		color: var(--accent);
	}
	button.link.season-btn {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		text-align: left;
	}
	.season-poster {
		position: relative;
		display: block;
		width: 46px;
		aspect-ratio: 2 / 3;
		border-radius: 4px;
		overflow: hidden;
		flex: none;
		background: var(--surface-2);
	}
	.season-label {
		display: grid;
		gap: 0.2rem;
		min-width: 10rem; /* as wide as the bar: every season's buttons line up */
	}
	.season-line,
	.season-under {
		display: grid;
		gap: 0.2rem;
	}
	.season-under:empty {
		display: none;
	}
	.season-under.ghost {
		visibility: hidden;
	}
	/* computers: the name and its count on one line, wide enough that every season's
	   buttons start in the same place */
	@media (min-width: 641px) {
		.season-line {
			display: flex;
			align-items: baseline;
			gap: 0.75rem;
			white-space: nowrap;
			min-width: 17rem;
		}
	}
	@media (max-width: 640px) {
		.season-under.ghost {
			display: none;
		}
	}
	.season-bar {
		display: block;
		width: 10rem;
		max-width: 100%;
		height: 4px;
		border-radius: 2px;
		background: var(--surface-2);
		overflow: hidden;
	}
	.season-bar span {
		display: block;
		height: 100%;
		background: var(--ok);
	}
	tr.ep td:first-child {
		border-left: 3px solid transparent;
	}
	tr.ep.got td:first-child {
		border-left-color: var(--ok);
	}
	tr.ep.wanting td:first-child {
		border-left-color: var(--accent); /* (looking for it: Fetchbox is on it) */
	}
	tr.ep.waiting td:first-child {
		border-left-color: var(--warn); /* (still to get: your move) */
	}
	tr.ep.upcoming td {
		font-style: italic;
	}
	tr.ep.upcoming .still {
		opacity: 0.5;
	}
	/* albums: a list, each with its cover, details and what Wikipedia says; one opens in
	   place (its description in full, actions, edition and tracks) */
	.album-list {
		list-style: none;
		margin: 0 0 0.75rem;
		padding: 0;
		display: grid;
		gap: 0.4rem;
	}
	.album-row {
		border: 1px solid var(--border);
		border-radius: var(--radius);
		background: var(--surface);
		min-width: 0;
	}
	.album-row.selected {
		border-color: var(--accent);
	}
	.album-row.unmonitored .art,
	.album-row.unmonitored .a-name {
		opacity: 0.6;
	}
	.album-line {
		display: flex;
		align-items: flex-start; /* the cover at the top, as in every other list */
		gap: 0.5rem;
		padding: 0.45rem 0.6rem 0.45rem 0.45rem;
	}
	.album-main {
		display: flex;
		align-items: flex-start;
		gap: 0.75rem;
		flex: 1;
		min-width: 0;
		padding: 0;
		border: 0;
		background: none;
		color: var(--text);
		text-align: left;
		white-space: normal;
	}
	.album-main:hover:not(:disabled),
	.album-main:active {
		background: none;
	}
	.album-main:hover .a-name,
	.album-main:focus-visible .a-name {
		color: var(--accent);
	}
	/* an album's disc (fanart.tv's, cut out) peeking from behind its cover; it slides
	   further out under the pointer */
	.art-wrap {
		position: relative;
		display: block;
		flex: none;
	}
	.art-wrap.with-disc {
		margin-right: 22px;
	}
	.disc {
		position: absolute;
		top: 3px;
		left: 24px;
		width: 50px;
		height: 50px;
		transition: transform 0.35s ease;
	}
	.album-main:hover .disc,
	.album-main:focus-visible .disc {
		transform: translateX(6px) rotate(25deg);
	}
	@media (prefers-reduced-motion: reduce) {
		.disc {
			transition: none;
		}
	}
	.album-main .art {
		position: relative;
		display: block;
		flex: none;
		width: 56px;
		height: 56px;
		border-radius: 4px;
		overflow: hidden;
		background-color: var(--surface-2);
		border: 1px solid var(--border);
	}
	.a-text {
		display: grid;
		gap: 0.1rem;
		min-width: 0;
	}
	.a-name {
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	/* its description's first two lines */
	.a-about {
		color: var(--muted);
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	.a-state {
		display: flex;
		align-items: center;
		gap: 0.4rem;
		flex: none;
	}
	/* phones: an item's name and cover only (its words would be a word a line there) */
	.phone-about {
		display: none;
	}
	/* phones: an item's words on their own line under it (beside its name they'd be a word
	   a line), the row above it without its line */
	@media (max-width: 480px) {
		.item-about {
			display: none;
		}
		.phone-about {
			display: table-row;
		}
		.phone-about td {
			padding-top: 0;
			color: var(--muted);
		}
		tr:has(+ .phone-about) > td {
			border-bottom: none;
		}
	}
	/* a plugin kind's item: its cover at the top, beside its name and what it's about */
	.item-line {
		display: flex;
		align-items: flex-start;
		gap: 0.6rem;
		min-width: 0;
	}
	.item-art {
		position: relative;
		display: block;
		flex: none;
		width: 40px;
		aspect-ratio: 2 / 3;
		border-radius: 3px;
		overflow: hidden;
		background-color: var(--surface-2);
	}
	.album-open {
		display: grid;
		grid-template-columns: minmax(0, 1fr); /* (a long edition or track never widens it) */
		gap: 0.6rem;
		padding: 0 0.75rem 0.75rem;
		min-width: 0;
	}
	/* phones: the state goes under the name, so the name keeps the width */
	@media (max-width: 480px) {
		.album-line {
			flex-wrap: wrap;
		}
		.album-main {
			flex-basis: 100%;
		}
		.a-state {
			margin-left: calc(56px + 0.75rem);
		}
	}
	/* history: a timeline */
	.timeline {
		list-style: none;
		margin: 0;
		padding: 0;
		position: relative;
	}
	/* the line joins one event to the next (none after the last) */
	.timeline li:not(:last-child)::before {
		content: '';
		position: absolute;
		left: calc(0.875rem - 1px);
		top: 2.1rem;
		bottom: -0.35rem;
		width: 2px;
		background: var(--border);
	}
	.timeline li {
		position: relative;
		display: flex;
		gap: 0.8rem;
		padding: 0.35rem 0;
	}
	.mark {
		position: relative;
		flex: none;
		width: 1.75rem;
		height: 1.75rem;
		border-radius: 50%;
		display: grid;
		place-items: center;
		font-size: 0.85rem;
		font-weight: 800;
		background: var(--surface);
		border: 2px solid currentColor;
	}
	.mark :global(svg.status-icon),
	.mark svg.ev {
		width: 0.95rem;
		height: 0.95rem;
	}
	.mark svg.ev {
		fill: none;
		stroke: currentColor;
		stroke-width: 1.9;
		stroke-linecap: round;
		stroke-linejoin: round;
	}
	.mark svg.ev .solid {
		fill: currentColor;
		stroke: none;
	}
	.mark.ok {
		color: var(--ok);
	}
	.mark.accent {
		color: var(--accent);
	}
	.mark.error {
		color: var(--error);
	}
	.mark.warn {
		color: var(--warn);
	}
	.mark.muted {
		color: var(--muted);
	}
	.event {
		flex: 1;
		min-width: 0;
		padding: 0.15rem 0 0.35rem;
	}
	.event .what {
		overflow-wrap: anywhere;
		color: var(--muted);
	}
	.phone-state {
		display: none;
	}
	.ep-name {
		display: flex;
		align-items: flex-start; /* the still at the top, as every list's picture */
		gap: 0.6rem;
	}
	.ep-text {
		display: grid;
		gap: 0.15rem;
		min-width: 0;
	}
	.item-about {
		color: var(--muted);
	}
	/* its box: a tint until its picture has loaded (or for good, when it won't) */
	.still {
		display: block;
		overflow: hidden;
		width: 136px;
		aspect-ratio: 16 / 9;
		border-radius: 4px;
		flex: none;
		background: var(--surface-2);
	}
	.still img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	@media (max-width: 560px) {
		.still {
			width: 84px;
		}
	}
	/* Beside the text and as tall as it, as wide as that makes a 2:3 poster: the whole
	   poster, never cropped; between 270px and 540px tall */
	.poster {
		position: relative;
		display: block;
		overflow: hidden;
		flex: none;
		height: clamp(270px, var(--info-height, 270px), 540px);
		width: auto;
		aspect-ratio: 2 / 3;
		border-radius: var(--radius);
		background: var(--surface-2);
	}
	/* An artist's picture is an album cover: square, and capped lower so it isn't huge */
	.poster.square {
		aspect-ratio: 1;
		height: clamp(200px, var(--info-height, 200px), 360px);
	}
	/* (the column beside the poster; not a blue .badge.info, which has the class too) */
	.head > .info {
		flex: 1;
		min-width: 18rem;
		align-content: start;
	}
	/* Phones: the poster above the title, the full width (whole, never cropped) */
	@media (max-width: 760px) {
		.head {
			flex-direction: column;
			gap: 1rem;
		}
		/* phones: the text runs the full width, under the poster: shaded evenly */
		.head.backdrop {
			padding-top: 1.25rem;
			min-height: 0;
		}
		.poster,
		.poster.square {
			height: auto;
			width: 100%;
		}
		.head > .info {
			min-width: 0;
			align-self: stretch;
		}
	}
	.where {
		display: grid;
		gap: 0.2rem;
	}
	.where-head {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0.6rem;
	}
	button.change {
		background: none;
		border: 0;
		padding: 0;
		font: inherit;
		color: var(--accent);
		cursor: pointer;
	}
	button.change:hover {
		text-decoration: underline;
	}
	h1 {
		margin: 0 0 0.25rem;
	}
	.byline {
		margin: 0 0 0.5rem;
	}
	.inline {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		max-width: 100%; /* phones: the select shrinks instead of running off the edge */
	}
	.inline > select {
		min-width: 0;
	}
	.edition {
		margin: 0;
	}
	.tracks {
		width: 100%;
		margin-top: 0.4rem;
	}
	.tracks td.tick {
		width: 1.75rem;
	}
	.tracks td.tick input {
		margin: 0;
	}
	.track-here {
		display: inline-flex;
		vertical-align: middle;
		margin-left: 0.4rem;
	}
	.tracks td.num {
		width: 3rem;
		text-align: right;
		padding-right: 0.75rem;
	}
	h2 .link {
		font: inherit;
	}
	.season {
		padding: 0.5rem 0.75rem;
		margin-bottom: 0.5rem;
	}
	.season-name {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.4rem 1rem;
	}
	/* the poster sits as close to the name as it did inside the button */
	.season-name > .season-poster,
	.season-name > .season-poster-link {
		margin-right: -0.25rem;
	}
	.season-head td {
		padding-top: 0.15rem;
		padding-bottom: 0.15rem;
	}
	.season-acts {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.4rem 0.5rem;
		align-self: flex-end; /* the row's bottom line, where its tick box and Search are */
	}
	.season-acts > :global(*) {
		white-space: nowrap; /* one line each: a two-line button would sit off the line */
	}
	/* the buttons beside the name: everything on the name's line, the row's middle */
	.episodes .season-head td {
		vertical-align: middle;
	}
	.season-acts {
		align-self: center;
	}
	/* the buttons under the name (phones, narrow windows): an open season's tick box and
	   Search on their line, the row's last */
	.episodes .season-head.stacked td {
		vertical-align: bottom;
	}
	.stacked .season-acts {
		align-self: flex-end;
	}
	.stacked .season-under.ghost {
		display: none;
	}
	.episodes .season-head.stacked .monitor,
	.episodes .season-head.stacked :global(.dots) {
		position: relative;
		top: -1px; /* its middle on ▶'s */
	}
	/* Monitored: the tick box and its word, one line */
	.monitor {
		display: inline-flex;
		align-items: center;
		gap: 0.35rem;
		white-space: nowrap;
		cursor: pointer;
	}
	.mon-word {
		font-size: 0.82rem;
		color: var(--muted);
	}
	.phone-mon {
		display: none;
	}
	.also {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.35rem 0.5rem;
	}
	.ver-pick {
		display: inline-flex;
		align-items: center;
		gap: 0.2rem;
		padding: 0.1rem 0.25rem 0.1rem 0.6rem;
		border-radius: 999px;
		border: 1px solid color-mix(in srgb, var(--accent) 50%, transparent);
		color: var(--accent);
		font-size: 0.85rem;
		white-space: nowrap;
	}
	.ver-x {
		border: 0;
		background: none;
		padding: 0 0.3rem;
		min-height: 0;
		color: inherit;
		line-height: 1;
	}
	/* versions: what's there (green), what's on its way (blue) */
	.ver {
		font-size: 0.85rem;
		white-space: nowrap;
	}
	.ver-have {
		color: var(--ok);
	}
	.ver-coming {
		color: var(--accent);
	}
	.ver-mob,
	.ver-phone {
		display: none;
	}
	.ver-chip {
		display: inline-flex;
		align-items: center;
		font-size: 0.74rem;
		padding: 0.05rem 0.45rem;
		border-radius: 999px;
		border: 1px solid color-mix(in srgb, var(--accent) 50%, transparent);
		color: var(--accent);
		white-space: nowrap;
	}
	.ver-chip.done {
		border-color: color-mix(in srgb, var(--ok) 50%, transparent);
		color: var(--ok);
	}
	.menu hr {
		border: 0;
		border-top: 1px solid var(--border);
		margin: 0.25rem 0.2rem;
	}
	/* a section with nothing in it now (no Open in, say): no line for it */
	.menu hr:first-child,
	.menu hr:last-child,
	.menu hr + hr {
		display: none;
	}
	/* a round ▶: the season's trailers */
	.season-trailer {
		width: 2rem;
		height: 2rem;
		min-height: 0;
		padding: 0;
		border-radius: 50%;
		display: inline-grid;
		place-items: center;
		line-height: 1;
	}
	.season-trailer svg {
		width: 0.8rem;
		height: 0.8rem;
		margin-left: 2px; /* a triangle looks centred a little right of the middle */
		fill: currentColor;
	}
	button.link {
		background: none;
		border: none;
		padding: 0.25rem 0;
		cursor: pointer;
		color: inherit;
		display: flex;
		gap: 0.5rem;
		align-items: baseline;
	}
	.episodes {
		table-layout: fixed;
		width: 100%;
	}
	/* the box the columns must fit in (cqw, for the name's width below) */
	:global(.table-wrap):has(> .episodes) {
		container-type: inline-size;
	}
	/* The columns, for the season's line and its episodes alike */
	.episodes .c-num {
		width: 3.5rem;
	}
	/* the name as wide as it needs, up to a point; the spare room after the buttons */
	/* (never so wide that the columns overflow the season's box: then it gives way) */
	.episodes .c-name {
		width: max(
			8rem,
			min(26rem, 40vw, calc(100cqw - 3.75rem - 7rem - 10rem - 7.5rem - 3.25rem))
		);
	}
	.episodes td.rest {
		padding: 0;
	}
	.episodes .c-date {
		width: 7rem;
	}
	.episodes .c-state {
		width: 10rem;
	}
	.episodes .c-mon {
		width: 7.5rem; /* the tick box and "Monitored" */
	}
	.episodes .c-act {
		width: 3.25rem; /* ⋯ */
	}
	.episodes td.act {
		white-space: nowrap;
		text-align: right;
	}
	/* No line under the last row: a collapsed season's own line, or its last episode */
	.episodes thead:last-child tr td,
	.episodes tbody tr:last-child td {
		border-bottom: none;
	}
	.episodes td {
		vertical-align: middle;
	}
	/* Phones: no date column, a narrower number: the names get the room */
	@media (max-width: 640px) {
		.episodes .c-act {
			width: 2.75rem;
		}
		/* phones: rows show just the tick box (its name is still read out); the heading's
		   own "Monitored" sits to the left of its box, over the name cell's empty end */
		.episodes .c-mon {
			width: 2.25rem;
		}
		.episodes tbody .mon-word,
		.episodes td.mon .mon-word {
			display: none;
		}
		/* versions: the icon in its narrow column, the line under the name */
		.ver-desk {
			display: none;
		}
		.ver-mob {
			display: inline;
		}
		.ver-phone {
			display: block;
			margin-top: 0.2rem;
		}
		.episodes .season-head:has(.phone-mon) td.mon .monitor {
			display: none;
		}
		.phone-mon {
			display: inline-flex !important;
		}
		.episodes .season-head td {
			vertical-align: bottom;
		}
		.episodes .c-name {
			width: auto; /* phones: the name takes the room, none left over */
		}
		.episodes .c-rest {
			width: 0;
		}
		.episodes .c-num {
			width: 2rem;
		}
		.episodes .c-date {
			width: 1px; /* not 0: Safari shares out a 0-wide column with the name */
		}
		.episodes td.date {
			padding: 0;
			overflow: hidden;
			font-size: 0;
		}
		/* the state is just its icon, in a narrow column of its own; the still goes: the name
		   gets the row (a watch-once note goes under the name) */
		.episodes .c-state {
			width: 1.9rem;
		}
		.episodes td.state {
			padding-left: 0;
			padding-right: 0;
			text-align: center;
		}
		.episodes td.state .kept {
			display: none;
		}
		.phone-state {
			display: block !important;
			margin-top: 0.2rem;
		}
		.still {
			display: none;
		}
		.episodes .c-num {
			width: 1.75rem;
		}
	}
	.episodes td {
		padding: 0.3rem 0.5rem;
	}
	.num {
		width: 2.5rem;
		text-align: right;
	}
	.date {
		white-space: nowrap;
	}
	tr.unmonitored td:not(.act) {
		opacity: 0.55;
	}
	.count {
		margin-left: 0.4rem;
	}
	.when {
		white-space: nowrap;
	}
	.asks {
		list-style: none;
		margin: 0 0 1rem;
		padding: 0;
		display: grid;
		gap: 0.5rem;
	}
	.asks li {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		align-items: center;
		gap: 0.5rem 1rem;
		padding: 0.65rem 0.8rem;
	}
	.asks li > div:first-child {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.warn-text {
		color: var(--warn);
	}
	/* its pictures above the cast: four, as the Add dialog's scenes */
	.pics {
		display: grid;
		grid-template-columns: repeat(4, minmax(0, 7rem));
		gap: 0.4rem;
		margin: 1.25rem 0 0.25rem;
	}
	/* scenes: the four across the content's whole width; covers stay their size */
	.pics.wide {
		grid-template-columns: repeat(4, minmax(0, 1fr));
	}
	.pic {
		padding: 0;
		border: 0;
		background: var(--surface-2); /* (until its picture has loaded) */
		cursor: zoom-in;
		border-radius: 6px;
		overflow: hidden;
		display: block;
		min-width: 0;
	}
	.pic:hover img,
	.pic:focus-visible img {
		filter: brightness(1.12);
	}
	.pics img {
		display: block;
		width: 100%;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: 6px;
		background: var(--surface-2, rgb(128 128 128 / 0.15));
	}
	.pics.wide img {
		aspect-ratio: 16 / 9;
	}
	.pics.square img {
		aspect-ratio: 1;
	}
	@media (max-width: 560px) {
		.pics.wide {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
	}
	/* a title's settings: their names in one column, what's set in the next */
	.settings {
		display: grid;
		/* (the same name column as the Keep & folder line under it, so they line up) */
		grid-template-columns: minmax(8rem, max-content) minmax(0, 1fr);
		gap: 0.55rem 0.9rem;
		align-items: center;
	}
	.set {
		display: contents;
	}
	/* the name level with its choice's first line (a choice may have a second: Keep's
	   leaving status and buttons) */
	/* the set-once settings: folded to one line */
	.once {
		margin-top: 0.25rem;
	}
	.once > summary {
		cursor: pointer;
		list-style: none;
		display: grid;
		grid-template-columns: minmax(8rem, max-content) minmax(0, 1fr);
		gap: 0 0.9rem;
		align-items: center;
		min-width: 0;
	}
	.once > summary::-webkit-details-marker {
		display: none;
	}
	.once-sum::after {
		content: ' ▸';
		color: var(--muted);
	}
	.once[open] .once-sum::after {
		content: ' ▾';
	}
	.once-sum {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.once > .settings {
		margin-top: 0.5rem;
	}
	.set-label {
		color: var(--muted);
		align-self: start;
		line-height: var(--set-row, 2.3rem);
	}
	.set-value {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.4rem 0.75rem;
		min-width: 0;
	}
	.set-value select {
		max-width: 100%;
	}
	/* phones: each name above what's set (a long choice then fits) */
	@media (max-width: 520px) {
		.settings {
			grid-template-columns: minmax(0, 1fr);
			gap: 0.25rem;
		}
		.set-value {
			margin-bottom: 0.4rem;
		}
		.set-label {
			line-height: inherit;
		}
	}
	/* under the Keep choice, the whole width of its column */
	.keep-leaving {
		flex-basis: 100%;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.4rem 0.6rem;
	}
	.keep-actions {
		display: inline-flex;
		flex-wrap: wrap;
		gap: 0.35rem;
	}
	.kept {
		display: block;
	}
	/* a status with its icon (the same everywhere) before its words */
	.with-icon {
		display: inline-flex;
		align-items: center;
		gap: 0.3em;
	}
</style>
