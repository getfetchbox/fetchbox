<script lang="ts" module>
	// the last search's answer (movies, shows, music), so coming back to Add (Back from a
	// title's page) shows it again at once, where it was, without asking again
	type Found = { kind: string; q: string; results: unknown; people: unknown; episodes?: unknown; artists: unknown; songs: unknown; records: unknown; first: unknown; problem: unknown };
	let lastFound: Found | null = null;
	// the Add dialog on another page (a title's page, its related row): just the dialog
	export type AddEmbed = {
		open: ({ kind: 'movie' | 'series'; tmdbId: number } | { kind: 'music'; artist: string; mbid?: string | null }) & { folder?: string | null }; // (folder: the library folder to add it to: where it is already)
		onclose: () => void;
		onadded: (titleId: string | null, name: string) => void; // (null: still being added)
	};
</script>

<script lang="ts">
	import StatusMark from '#lib/StatusMark.svelte';
	import { looksFor } from '#lib/serverWatch.svelte.ts';
	import { modalHistory } from '#lib/modalHistory.svelte.ts';
	import { untrack } from 'svelte';
	import { sceneOrder } from '#lib/sceneOrder.ts';
	import { movieWhen, wantMovieDates } from '#lib/movieDates.svelte.ts';
	import { loadFound, local } from '#lib/i18n/found.svelte.ts';
	import { localUrl } from '#lib/i18n/links.ts';
	import { localKind } from '#lib/i18n/serverText.ts';
	import { i18n, tx } from '#lib/i18n/index.svelte.ts';
	import { goto, pushState, replaceState } from '$app/navigation';
	import { keepHits } from '#lib/PluginKindAdd.svelte';
	import { searchNow as searchTop, topSearch, type Pick } from '#lib/topSearch.svelte.ts';
	import { GROUP_SHOWN, SETTLE_MS, bestOf, listOf, matchOf, musicOf, rankGroups, settledOrder } from '#lib/searchEverything.ts';
	import { ApiError, get, post, type S, type Title } from '#lib/api.ts';
	import FolderTest from '#lib/FolderTest.svelte';
	import Cover from '#lib/Cover.svelte';
	import Slides, { type Slide } from '#lib/Slides.svelte';
	import TrailerViewer, { youtubeId } from '#lib/TrailerViewer.svelte';
	import { small as smallPicture } from '#lib/imageSizes.ts';
	import { loads } from '#lib/loads.ts';
	import KeepField, { keepBody, type KeepChoice } from '#lib/KeepField.svelte';
	import VersionDialog, { type VersionAsk } from '#lib/VersionDialog.svelte';
	import Blurb from '#lib/Blurb.svelte';
	import { addInBackground, follow, type Added } from '#lib/addInBackground.ts';
	import PluginKindAdd from '#lib/PluginKindAdd.svelte';
	import { page } from '$app/state';
	import { statusOf } from '#lib/PosterCard.svelte';
	import Related, { type RelatedPick } from '#lib/Related.svelte';
	import { loadTitles } from '#lib/libraryIndex.ts';
	import { loadAsked, loadLeaving, sortTitles, storedSort, timeLeftOf } from '#lib/librarySort.ts';

	let { embedded = null }: { embedded?: AddEmbed | null } = $props();
	// Back closes the dialog (not the page); going to a title's page from it replaces it
	const mh = modalHistory('add');
	import Trending from '#lib/Trending.svelte';
	import { rememberSearch } from '#lib/searchHistory.svelte.ts';
	import ResultCard from '#lib/ResultCard.svelte';
	import PickList from '#lib/PickList.svelte';
	import { dayText } from '#lib/days.ts';
	import { albumMark, artistMark, checkReady, loadReady, nameKey, readyDetail, videoMark } from '#lib/ready.svelte.ts';
	import { albumStatus } from '#lib/albumStatus.svelte.ts';
	import OtherDownload, { type OtherPick } from '#lib/OtherDownload.svelte';
	import ChooseTitle, { type ChoosePick } from '#lib/ChooseTitle.svelte';
	import CastList from '#lib/CastList.svelte';
	import BandPeople from '#lib/BandPeople.svelte';
	import { artistPhoto, loadArtistPhotos, takeArtistPhotos } from '#lib/artistPhotos.svelte.ts';
	import { sameSearch } from '#lib/sameSearch.ts';
	import ExploreRows from '#lib/ExploreRows.svelte';
	import CollectionsRow from '#lib/CollectionsRow.svelte';
	import ReleaseDates from '#lib/ReleaseDates.svelte';
	import { CORE_KINDS, defaultProfileId, kindOf, ownProfiles, type CoreKind } from '#lib/kinds.ts';

	let results = $state<S['TitleSummary'][] | null>(null);
	// What's about the words ("food": Chef, The Menu), beside the names that match
	let subject = $state<S['SubjectOut'] | null>(null);
	let aboutAlbums = $state<S['MusicSubjectOut'] | null>(null);
	const aboutItems = $derived(
		(subject?.items ?? []).filter((a) => !(results ?? []).some((r) => r.tmdb_id === a.tmdb_id))
	);
	const aboutRecords = $derived(
		(aboutAlbums?.albums ?? []).filter((a) => !records.some((r) => r.title === a.title && r.artist === a.artist))
	);
	// people whose name was searched for (actors, directors: a TMDB key's), above the titles;
	// each opens their page
	let persons = $state<S['PersonHit'][]>([]);
	// a show's episodes by their name (Wikidata's: "Ozymandias", Breaking Bad's S5 E14), asked
	// alongside the shows (never in their way): each adds its show for just that episode
	let episodes = $state<S['EpisodeHitOut'][]>([]);
	// movies' digital dates, for their cards (in the background)
	$effect(() => {
		const ids = [...(results ?? []), ...((fromIndexers?.items ?? []).map((i) => i.summary).filter((s) => !!s) as S['TitleSummary'][])]
			.filter((s) => s.kind === 'movie')
			.map((s) => s.tmdb_id);
		if (ids.length) wantMovieDates(ids);
	});
	let profiles = $state<S['ProfileOut'][]>([]);
	let profile = $state('');
	// extra versions to keep it in too (another of its type's profiles: 2160p beside 1080p)
	let versionsPicked = $state<string[]>([]);
	// picked from ⋯ → Add a version… (as on a title's page): kept beside the main one
	let versionAsk = $state<VersionAsk | null>(null);
	const profileName = (id: string) => profiles.find((p) => p.id === id)?.name ?? '';
	const versionChoices = (k: string) => profiles.filter((p) => p.kind === k && p.id !== profile && !versionsPicked.includes(p.id));
	function pickVersion(k: string, name: string) {
		versionAsk = {
			mode: 'add',
			heading: tx.versions_for(name),
			what: k === 'series' ? tx.version_what_show(profileName(profile)) : tx.version_what_movie(profileName(profile)),
			note: k === 'series' ? tx.version_later_show : tx.version_note_one,
			choices: profiles.filter((p) => p.kind === k && p.id !== profile).map((p) => ({ profileId: p.id, name: p.name, size: null })),
			have: versionsPicked.filter((v) => v !== profile),
			add: (ids: string[]) => (versionsPicked = [...versionsPicked, ...ids.filter((i) => !versionsPicked.includes(i))]),
			drop: (ids: string[]) => (versionsPicked = versionsPicked.filter((v) => !ids.includes(v)))
		};
	}
	let searchNow = $state(true);
	// how long it's kept: for good, until it's watched (movies, shows), or some days
	let keepFor = $state<KeepChoice>('forever');
	let kind = $state<CoreKind>('movie');
	// Media kinds running plugins add (a button each, beside Music; none without one)
	let pluginKinds = $state<S['MediaKindOut'][]>([]);
	let plugin = $state<string | null>(null);
	// opened from a title page's related row: ?add=movie:603 opens Add's dialog for it;
	// ?plugin=comics&q=Name, that kind's search for it (its dialog, if it's the one found)
	const startSearch = page.url.searchParams.get('q') ?? '';
	$effect(() => {
		if (embedded) return;
		const want = page.url.searchParams.get('add');
		const p = page.url.searchParams.get('plugin');
		if (p) plugin = p;
		// ?kind=music&q=Name (a title page's related artist): Add's music search for it
		const k0 = page.url.searchParams.get('kind');
		if (!p && k0 === 'music' && startSearch) {
			searchFor('music', startSearch);
			replaceState('/add', {});
			return;
		}
		const m = /^(movie|series):(\d+)$/.exec(want ?? '');
		if (!m) return;
		const k = m[1] as 'movie' | 'series';
		kind = k;
		get<S['TitleSummary']>(`/discovery/${k === 'movie' ? 'movies' : 'series'}/${m[2]}`)
			.then((r) => ask({ kind: k, r: { ...r, kind: k } }))
			.catch(() => {});
		replaceState('/add', {}); // (once: back here is Add itself)
	});
	const pluginKind = $derived(pluginKinds.find((k) => k.id === plugin) ?? null);
	// ?person=<TMDB id> (a title's cast or crew): that person's page, their movies and shows
	// to add from, in Trending's place
	const personId = $derived(embedded ? null : Number(page.url.searchParams.get('person')) || null);
	// ?artist=<MusicBrainz id> (a band's member, a solo artist): that musician's page, their
	// music (on TMDB too: their person page; in the library: their page there)
	const artistId = $derived(embedded || personId ? null : /^[0-9a-f-]{36}$/.exec(page.url.searchParams.get('artist') ?? '')?.[0] ?? null);
	$effect(() => {
		if (!personId && !artistId) return;
		// (a face in Add's dialog's cast or members: the dialog closes)
		untrack(() => {
			if (dialog?.open) dialog.close();
			pending = null;
		});
	});
	$effect(() => {
		get<S['MediaKindOut'][]>('/plugins/kinds')
			.then((k) => (pluginKinds = k.map(localKind)))
			.catch(() => (pluginKinds = []));
	});
	let artists = $state<S['ArtistFound'][] | null>(null);
	// music: songs and albums too (Deezer's search), and which group answers it best
	let songs = $state<S['SongHit'][]>([]);
	let records = $state<S['RecordHit'][]>([]);
	let musicFirst = $state<'songs' | 'albums' | 'artists'>('songs');
	let musicProblem = $state<string | null>(null);
	let artistMode = $state('future');
	let albumKinds = $state<string[]>(['album']);
	let addingArtist = $state<string | null>(null);
	const ARTIST_MODES: [string, string][] = $derived([
		['all', tx.artist_all_albums],
		['future', tx.artist_new_albums],
		['latest', tx.artist_latest_album],
		['none', tx.nothing_for_now]
	]);
	const KINDS: [string, string][] = $derived([
		['album', tx.albums_album],
		['ep', tx.albums_ep],
		['single', tx.albums_single],
		['live', tx.albums_live],
		['compilation', tx.albums_compilation],
		['other', tx.remixes_soundtracks]
	]);
	let monitorMode = $state('future');
	// a show's episodes ticked (Download: Choose episodes), "season:episode"; from a card or
	// a search naming one, just it; chosen from a show, all of them to start with
	let epChosen = $state<Set<string>>(new Set());
	const epKey = (season: number, episode: number) => `${season}:${episode}`;
	let availability = $state('released');
	const MODES: [string, string][] = $derived([
		['all', tx.import_mode_all],
		['future', tx.import_mode_future],
		['missing', tx.import_mode_missing],
		['first_season', tx.first_season],
		['latest_season', tx.latest_season_opt],
		['none', tx.nothing_for_now]
	]);
	const AVAIL: [string, string][] = $derived([
		['released', tx.when_released],
		['in_cinemas', tx.when_in_cinemas],
		['announced', tx.right_away]
	]);
	const info = $derived(kindOf(kind));
	// what someone found is known for: their line of work, then a title of theirs
	const DEPTS: Record<string, () => string> = {
		Acting: () => tx.dept_acting,
		Directing: () => tx.dept_directing,
		Writing: () => tx.dept_writing,
		Production: () => tx.dept_production,
		Creator: () => tx.cast_creator
	};
	const personRole = (p: S['PersonHit']) => [DEPTS[p.known_for ?? '']?.() ?? '', p.known_titles[0] ?? ''].filter(Boolean).join(' · ');
	const noun = $derived(info.noun);
	let error = $state<ApiError | null>(null);
	let busy = $state(false);
	let adding = $state<number | null>(null);
	// what's in the library already, by "movie:438631" / "series:95396" (TMDB numbers movies
	// and shows separately: the same number can be both)
	let owned = $state(new Map<string, string>());
	loadReady(); // (Downloadable marks for the posters)
	// each one's state, for its card (In library, Missing, Downloading, Not monitored)
	let titles = $state(new Map<string, Title>());
	let titlesRead = $state(false);
	// "In your library", the first of Popular's rows: this type's titles as the Library page
	// lists them (its Sort, this device's; leaving soonest: by when each is deleted)
	const sortNow = storedSort();
	let leaveTimes = $state<((t: Title) => number) | null>(null);
	$effect(() => {
		if (sortNow !== 'left') return;
		Promise.all([loadAsked(), loadLeaving()]).then(([a, m]) => (leaveTimes = timeLeftOf(a, m)));
	});
	const libraryOf = (k: string) =>
		sortNow === 'left' && !leaveTimes
			? []
			: sortTitles([...titles.values()].filter((t) => t.kind === k), sortNow, leaveTimes ?? (() => 0));
	const status = (id: string) => {
		const t = titles.get(id);
		return t ? statusOf(t) : { label: tx.chip_in_library, tone: 'acquired' as const, detail: '' };
	};
	// for cards whose list says a title's in the library (Explore's rows, Trending, the related
	// row): its status; null once the library's read and it isn't in it (removed since: the
	// list was read before); undefined: not read yet (trust the list)
	// a music artist in the library, by name (an album found: its own status, albumStatus)
	const artistIdOf = (name: string) => {
		const key = nameKey(name);
		for (const t of titles.values()) if (t.kind === 'music' && nameKey(t.name) === key) return t.id;
		return null;
	};
	const statusHere = (id: string) => {
		const t = titles.get(id);
		return t ? statusOf(t) : titlesRead ? null : undefined;
	};
	// what Plex (or Jellyfin, Emby) has, by "movie:438631": marked "In Plex", and adding one
	// leaves "Search now" off (nothing downloads that the server already has)
	let server = $state<{ app: string; ids: Set<string> }>({ app: '', ids: new Set() });
	$effect(() => {
		Promise.all(
			(['movie', 'series'] as const).map((k) =>
				get<S['HaveOut']>('/media-servers/have', { kind: k }).then((h) => ({ k, h })).catch(() => null)
			)
		).then((all) => {
			const ids = new Set<string>();
			let app = '';
			for (const got of all) {
				if (!got) continue;
				app ||= got.h.app;
				for (const id of got.h.tmdb_ids) ids.add(`${got.k}:${id}`);
			}
			server = { app, ids };
		});
	});
	const inServer = (k: string, tmdbId: number | null | undefined) => !!tmdbId && server.ids.has(`${k}:${tmdbId}`);
	// the second check, when the media server doesn't say: the folder chosen for it is already
	// in the library folder with video files in it
	const onDisk = $derived.by(() => {
		const p = pending;
		if (!p || p.kind === 'music' || inServer(p.kind, p.r.tmdb_id) || !own) return null;
		return own.choices.find((c) => c.files > 0 && ownPick === `use:${c.name}`) ?? null;
	});
	// What "Add" was clicked on: the dialog asks how before anything is added or downloaded.
	// A song or an album on its own (music): what was clicked, then where MusicBrainz says it
	// comes from (its single, else its album: what downloads)
	type Release = {
		what: 'song' | 'album';
		name: string;
		artist: string;
		cover: string | null;
		find: Record<string, string>; // what /music/song or /music/album is asked with
		pick: S['PickOut'] | null;
		problem: string | null;
		missing?: boolean; // MusicBrainz answered: it doesn't have it (else busy: added later)
		token: number; // which click (a lookup answering late is for an earlier one)
		// its track list, to choose songs from (null: still coming, or MusicBrainz busy: then
		// a song is just that song, an album all of it, as before)
		tracks?: S['AlbumTrackOut'][] | null;
		chosen?: Set<string>; // the songs ticked (their recordings)
		yours?: Map<string, boolean>; // songs yours already (wanted: here or not), ticked for good
	};
	let pending = $state<
		| { kind: 'movie' | 'series'; r: S['TitleSummary']; episode?: string | null; picked?: boolean } // (from a card naming one: "S03E10"; picked: an episode found by its name)
		| { kind: 'music'; a: S['ArtistHit']; release?: Release }
		| null
	>(null);
	const someone = (name: string): S['ArtistHit'] => ({
		mbid: '',
		name,
		sort_name: name,
		type: null,
		country: null,
		disambiguation: '',
		begin_year: null,
		in_library: null
	});
	let clicks = 0;
	function askRelease(release: Omit<Release, 'pick' | 'problem' | 'token'>) {
		const token = ++clicks;
		const r: Release = { ...release, pick: null, problem: null, token };
		ask({ kind: 'music', a: someone(release.artist), release: r });
		searchNow = true; // (picked to download: now)
		get<S['PickOut']>(release.what === 'song' ? '/music/song' : '/music/album', release.find)
			.then((pick) => {
				const p = pending;
				if (p?.kind !== 'music' || p.release?.token !== token) return;
				p.release.pick = pick;
				p.a.mbid = pick.artist_mbid;
				p.a.name = pick.artist;
				loadTracks(token, pick);
			})
			.catch((err) => {
				const p = pending;
				if (p?.kind !== 'music' || p.release?.token !== token) return;
				p.release.problem = err instanceof ApiError ? err.message : String(err);
				p.release.missing = err instanceof ApiError && err.status === 404;
			});
	}
	// The album's songs, ticked as what was searched for says: a song, just it (on the
	// edition it's on); an album, all of it. Untick or tick any; all ticked is the album.
	function loadTracks(token: number, pick: S['PickOut']) {
		get<S['AlbumTrackOut'][]>('/music/album-tracks', { album_mbid: pick.album_mbid, ...(pick.recording ? { recording: pick.recording } : {}) })
			.then((tracks) => {
				const p = pending;
				if (p?.kind !== 'music' || p.release?.token !== token || !tracks.length) return;
				const song = p.release.what === 'song' ? (tracks.find((t) => t.recording === pick.recording) ?? tracks.find((t) => sameSong(t.title, pick.title ?? p.release!.name))) : null;
				// (a song not on its track list after all: none chosen for it, nothing offered)
				if (p.release.what === 'song' && !song) return;
				// what of it is yours already (wanted, or here): ticked, and can't be unticked here
				const m = pick.mine;
				const yours = new Map<string, boolean>();
				const among = (t: S['AlbumTrackOut'], xs: S['SongIn'][]) => xs.some((x) => x.recording === t.recording || sameSong(x.title, t.title));
				for (const t of tracks) {
					const here = !!m && among(t, m.here);
					if (here || (m && (m.whole || among(t, m.wanted)))) yours.set(t.recording, here);
				}
				p.release.tracks = tracks;
				p.release.yours = yours;
				p.release.chosen = new Set([...yours.keys(), ...(song ? [song.recording] : tracks.map((t) => t.recording))]);
			})
			.catch(() => {}); // (MusicBrainz busy: the song alone, or the whole album, as before)
	}
	// the songs newly ticked (not yours already)
	const newlyTicked = (r: Release) => (r.tracks ?? []).filter((t) => r.chosen?.has(t.recording) && !r.yours?.has(t.recording));
	const songsPicked = (r: Release) => newlyTicked(r).length;
	// what's ticked comes to: no song new, one, some, or the whole album (its track list not
	// had: a song is that song, an album all of it)
	function pickShape(r: Release): 'none' | 'one' | 'some' | 'all' {
		if (!r.tracks || !r.chosen) return r.what === 'song' ? 'one' : 'all';
		const n = songsPicked(r);
		if (n === 0) return 'none';
		return r.tracks.every((t) => r.chosen!.has(t.recording)) ? 'all' : n === 1 ? 'one' : 'some';
	}
	// nothing new ticked: why (all of it yours, the ticked ones yours, or none ticked)
	function noneWords(r: Release) {
		const mine = r.yours?.size ?? 0;
		return mine && mine === r.tracks?.length ? tx.all_of_it_is_yours : mine ? tx.ticked_songs_are_yours : tx.tick_a_song;
	}
	const sameSong = (a: string, b: string) => a.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '') === b.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
	// what a release's choice sends: just the songs ticked, or (all of them) the whole album
	function songChoice(r: Release, pick: S['PickOut']) {
		const song = pick.recording && pick.title ? { recording: pick.recording, title: pick.title } : null;
		if (!r.tracks || !r.chosen) return { song, songs: null };
		if (r.tracks.every((t) => r.chosen!.has(t.recording))) return { song: null, songs: null }; // (the album)
		return { song: null, songs: newlyTicked(r).map((t) => ({ recording: t.recording, title: t.title })) }; // (added to what's yours)
	}
	// Added while MusicBrainz is busy or still looking: done in the background (it appears
	// under its artist once found; the bell says if it can't be)
	async function addLater(r: Release, pick: S['PickOut'] | null) {
		const name = `${r.name} · ${pick?.artist ?? r.artist}`;
		const { job_id } = await post<S['WantLaterOut']>('/music/want-later', {
			what: r.what,
			find: r.find,
			pick: pick ? { artist_mbid: pick.artist_mbid, album_mbid: pick.album_mbid, ...songChoice(r, pick) } : null,
			profile_id: profile,
			search: searchNow,
			...folderChoice('music'),
			...ownChoice(),
			...keepBody(keepFor)
		});
		await finish(await follow(job_id, open), name);
	}
	const open = () => !!dialog?.open; // (closed: the add carries on, unwatched)
	// How a background add went: added (its page), still going (said; the dialog closes),
	// or refused by its source (why, in the dialog)
	async function finish(done: Added, name: string, then?: (id: string) => Promise<unknown>) {
		if ('titleId' in done) {
			await then?.(done.titleId);
			// on another page (a title's): stay there, told; here: its page
			if (embedded) embedded.onadded(done.titleId, name);
			else await mh.leave(`/title/${done.titleId}`);
		} else if ('failed' in done) error = new ApiError(0, done.failed || tx.couldnt_add(name));
		else if (embedded) embedded.onadded(null, name);
	}
	const KIND_WORD: Record<string, string> = $derived({ album: tx.kw_album, ep: tx.kw_ep, single: tx.kw_single, live: tx.kw_live, compilation: tx.kw_compilation, other: tx.kw_release });
	const minutes = (s: number | null | undefined) => (s ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}` : '');
	let dialog = $state<HTMLDialogElement | null>(null);
	// Library folders from Settings: the dialog's Folder starts at the default for the kind.
	let folders = $state<S['DestinationOut'][]>([]);
	let folder = $state('');
	const foldersFor = (k: string) => folders.filter((d) => d.media_kind === k);
	const defaultFolder = (k: string) => foldersFor(k).find((d) => d.is_default) ?? foldersFor(k)[0];
	// only sent when changed: left as is, the title follows Settings
	// the box shows the kind's folder (Settings) until you change it: a folder list arriving
	// after the window opened (or changed in Settings meanwhile) fills it in too
	let followed = '';
	$effect(() => {
		const d = pending ? (defaultFolder(pending.kind)?.path ?? '') : '';
		untrack(() => {
			if (pending && folder === followed) folder = d;
			followed = d;
		});
	});
	const folderChoice = (k: string) => {
		const f = folder.trim();
		return f && f !== defaultFolder(k)?.path ? { folder: f } : {};
	};
	$effect(() => {
		if (pending && dialog && !dialog.open) {
			mh.opened();
			dialog.showModal();
		}
	});
	// Back pressed while it's open: closed
	$effect(() => mh.onBack(close));
	// embedded (a title's page): the dialog for what it was opened with, at once
	$effect(() => {
		const e = embedded;
		if (!e) return;
		untrack(() => {
			const o = e.open;
			if (o.kind === 'music') {
				kind = 'music';
				void askArtist(o.artist, o.mbid);
				return;
			}
			kind = o.kind;
			get<S['TitleSummary']>(`/discovery/${o.kind === 'movie' ? 'movies' : 'series'}/${o.tmdbId}`)
				.then((r) => ask({ kind: o.kind, r: { ...r, kind: o.kind } }))
				.catch(() => e.onclose());
		});
	});
	// A few scenes from the movie or show (TMDB backdrops), and its cast (as on its page),
	// to tell it apart from others with the same name. Shown when TMDB has them; the dialog
	// never waits for them.
	let shots = $state<string[]>([]);
	let cast = $state<S['CastMember'][]>([]);
	let detail = $state<S['MovieDetail'] | S['SeriesDetail'] | null>(null);
	// (a show's episodes, from its details: what Choose episodes lists)
	const showEps = $derived(
		detail && 'seasons' in detail ? detail.seasons.flatMap((x) => x.episodes.map((e) => ({ ...e, season: x.number }))) : []
	);
	const epsPicked = $derived(showEps.filter((e) => epChosen.has(epKey(e.season, e.number))).length);
	let playing = $state<S['Video'][] | null>(null); // its trailers, shown over the dialog
	$effect(() => {
		const p = pending;
		shots = [];
		cast = [];
		detail = null;
		if (!p || p.kind === 'music') return;
		const path = p.kind === 'movie' ? `/discovery/movies/${p.r.tmdb_id}` : `/discovery/series/${p.r.tmdb_id}`;
		get<S['MovieDetail'] | S['SeriesDetail']>(path, i18n.lang === 'en' ? undefined : { language: i18n.lang })
			.then((d) => {
				if (pending !== p) return;
				detail = d;
				shots = sceneOrder(d.backdrop_urls).slice(0, 4);
				cast = d.cast ?? [];
			})
			.catch(() => {});
	});
	// Music: what Wikipedia says about the artist and the album (or the song's release),
	// once MusicBrainz has them; never waited for
	let musicAbout = $state<S['AboutOut'] | null>(null);
	// an artist's large photo, asked for before their words (the photo first: their About
	// waits for Wikipedia too); at once when their search found it
	let musicPhoto = $state<string | null>(null);
	const aboutKey = $derived.by(() => {
		const p = pending;
		if (p?.kind !== 'music') return '';
		if (p.release) return p.release.pick ? `${p.release.pick.artist_mbid}|${p.release.pick.album_mbid}` : '';
		return p.a.mbid ? `${p.a.mbid}|` : '';
	});
	$effect(() => {
		const key = aboutKey;
		musicAbout = null;
		musicPhoto = null;
		if (!key) return;
		const [artist, album] = key.split('|');
		const about = () =>
			get<S['AboutOut']>('/music/about', album ? { artist, album } : { artist })
				.then((a) => aboutKey === key && (musicAbout = a))
				.catch(() => {});
		if (album) return void about(); // (an album's or song's: its cover is the release's)
		get<S['PhotoOut']>('/music/artist-photo', { artist, big: true })
			.then((p) => aboutKey === key && (musicPhoto = p.photo))
			.catch(() => {})
			.finally(() => aboutKey === key && about());
	});
	const inLang = (m: Record<string, S['AboutText']> | undefined | null) => m?.[i18n.lang] ?? m?.en ?? null;
	// Its pictures large, as slides (Slides.svelte): its poster or cover first, then its
	// scenes (movies, TV), then its other posters (TMDB's) or the artist's photo (music)
	let viewing = $state<number | null>(null);
	$effect(() => {
		if (!pending) viewing = null; // the Add dialog closed: so do the slides
	});
	const rel = $derived(pending?.kind === 'music' ? pending.release : undefined);
	// Music's YouTube link (beside MusicBrainz's): the artist's channel, the album's playlist
	// on YouTube, a song's search; a YouTube search for it until the server says (or when
	// there's none known)
	const youtubeAsk = $derived.by((): Record<string, string> | null => {
		const p = pending;
		if (p?.kind !== 'music') return null;
		const r = p.release;
		if (r) {
			if (!r.pick) return null;
			if (r.what === 'song') return { artist: r.pick.artist, album: r.pick.title ?? r.name };
			return { artist: r.pick.artist, artist_mbid: r.pick.artist_mbid, album: r.pick.album, album_mbid: r.pick.album_mbid };
		}
		return p.a.mbid ? { artist: p.a.name, artist_mbid: p.a.mbid } : null;
	});
	let youtubeFound = $state<{ ask: string; url: string } | null>(null);
	$effect(() => {
		const ask = youtubeAsk;
		if (!ask) return;
		const key = JSON.stringify(ask);
		get<S['YouTubeOut']>('/music/youtube', { what: 'page', ...ask })
			.then((r) => (youtubeFound = { ask: key, url: r.page ?? r.search }))
			.catch(() => {});
	});
	const youtubeLink = $derived.by(() => {
		const ask = youtubeAsk;
		if (!ask) return null;
		if (youtubeFound?.ask === JSON.stringify(ask)) return youtubeFound.url;
		return 'https://www.youtube.com/results?search_query=' + encodeURIComponent([ask.artist, ask.album].filter(Boolean).join(' ')).replace(/%20/g, '+');
	});
	const headPicture = $derived.by((): string | null => {
		if (!pending) return null;
		if (pending.kind !== 'music') return local(pending.r)?.poster_url || pending.r.poster_url || null;
		return rel ? (rel.cover ?? rel.pick?.cover ?? null) : musicPhoto || musicAbout?.photo || artistPhoto(pending.a.mbid) || null;
	});
	const slides = $derived.by((): Slide[] => {
		if (!pending) return [];
		const out: Slide[] = [];
		const add = (url: string | null | undefined, alt: string) => {
			if (url && !out.some((o) => o.url === url)) out.push({ url, alt });
		};
		const name = rel ? rel.name : pending.kind === 'music' ? pending.a.name : local(pending.r)?.name || pending.r.name;
		// every scene first, then its posters (its own first): all of them
		const scenes = sceneOrder(detail?.backdrop_urls);
		scenes.forEach((u, i) => add(u, tx.scene_of(i + 1, scenes.length)));
		add(headPicture, name);
		if (pending.kind === 'music') add(musicPhoto || musicAbout?.photo || artistPhoto(pending.a.mbid), pending.a.name);
		for (const u of detail?.poster_urls ?? []) add(u, name);
		return out;
	});
	const sceneSlide = (i: number) => slides.findIndex((x) => x.url === shots[i]);
	// the cover opens the slides at itself (they start with the scenes)
	const coverSlide = () => Math.max(0, slides.findIndex((x) => x.url === headPicture));
	// A search result is one big button: a click, Enter or Space opens the Add dialog
	// (not while an add is running). One already in the library links to its page instead.
	// (a search's result chosen: the search remembered, as Enter does; typed and searched
	// as you go, only the words that found what was chosen)
	const pickIf = (ok: boolean, open: () => void) => {
		if (!ok) return;
		if (searched) rememberSearch(all ? EVERY : kind, searched);
		open();
	};
	const pickKey = (e: KeyboardEvent, ok: boolean, open: () => void) => {
		if (e.key === 'Enter' || e.key === ' ') {
			e.preventDefault();
			pickIf(ok, open);
		}
	};
	// The title's own folder in the library folder: one already there (its id or title in
	// the name) is offered first, so new files join it; else the naming's new folder.
	let own = $state<S['FolderChoicesOut'] | null>(null);
	let ownPick = $state('new'); // 'new' | 'other' | 'use:<name>'
	let ownOther = $state('');
	$effect(() => {
		const p = pending;
		const f = folder.trim();
		if (!p) return;
		const lib = f && f !== defaultFolder(p.kind)?.path ? { folder: f } : {};
		const who =
			p.kind === 'music'
				? { kind: 'music', name: p.a.name }
				: { kind: p.kind, name: p.r.name, year: p.r.year, tmdb_id: p.r.tmdb_id };
		const t = setTimeout(async () => {
			try {
				const r = await get<S['FolderChoicesOut']>('/library/folder-choices', { ...who, ...lib });
				if (pending !== p) return;
				own = r;
				ownPick = r.choices.length ? `use:${r.choices[0].name}` : 'new';
				// the second check (the media server didn't say it has it): its folder is already
				// there with files in it: not searched for now either
				// (music too: an artist's folder with their albums in it)
				if ((p.kind === 'music' || !inServer(p.kind, p.r.tmdb_id)) && r.choices.some((c) => c.files > 0)) searchNow = false;
			} catch {
				if (pending === p) own = null;
			}
		}, 300);
		return () => clearTimeout(t);
	});
	const ownChoice = () =>
		ownPick.startsWith('use:')
			? { title_folder: ownPick.slice(4) }
			: ownPick === 'other' && ownOther.trim()
				? { title_folder: ownOther.trim() }
				: {};
	const found = (k: string, c: S['FolderChoiceOut']) => {
		if (k === 'series') return c.seasons ? `${tx.n_seasons(c.seasons)}, ${tx.n_episodes(c.files)}` : tx.n_episodes(c.files);
		return k === 'music' ? tx.n_tracks(c.files) : tx.n_video_files(c.files);
	};

	// Settings > Download rules: what a new title of each type gets (changeable per title)
	type KindRules = { default_profile_id: string | null; series_mode: string; minimum_availability: string; album_kinds: string[]; search_on_add: boolean };
	let rules = $state<Record<string, KindRules> | null>(null);
	let tmdbKey = $state(true); // a TMDB key set (else TVmaze and Wikidata are searched)
	$effect(() => {
		get<S['ConfigOut']>('/system/config')
			.then((c) => {
				rules = c.config.rules as Record<string, KindRules>;
				tmdbKey = !!(c.config.tmdb as { api_key?: string | null } | undefined)?.api_key;
			})
			.catch(() => {});
	});

	// what opened the dialog: with the keyboard's focus (a poster moved to with the keys), it
	// has the focus again once the dialog closes, so the keys go on from there; with a click,
	// it doesn't (no highlight left on it)
	let opener: { el: HTMLElement; keys: boolean } | null = null;
	function ask(p: NonNullable<typeof pending>) {
		const was = document.activeElement;
		if (!pending) opener = was instanceof HTMLElement && was !== document.body ? { el: was, keys: was.matches(':focus-visible') } : null;
		// (a click's: let go now, so closing hands the focus back to nothing, not to it)
		if (opener && !opener.keys) opener.el.blur();
		error = null;
		// each time: the Download rules' defaults for its type, unless you change them here
		const r = rules?.[p.kind];
		monitorMode = p.kind === 'series' && p.episode ? 'choose' : (r?.series_mode ?? 'all');
		const named = p.kind === 'series' && p.episode ? /^S(\d+)E(\d+)$/.exec(p.episode) : null;
		epChosen = new Set(named ? [epKey(Number(named[1]), Number(named[2]))] : []);
		artistMode = 'future';
		availability = r?.minimum_availability ?? 'released';
		albumKinds = r?.album_kinds ? [...r.album_kinds] : ['album'];
		searchNow = r?.search_on_add ?? p.kind !== 'music';
		keepFor = 'forever';
		if (p.kind !== 'music' && inServer(p.kind, p.r.tmdb_id)) searchNow = false; // in Plex already
		profile = defaultProfileId(p.kind, profiles, rules);
		versionsPicked = [];
		folder = followed = defaultFolder(p.kind)?.path ?? '';
		if (embedded?.open.folder) folder = embedded.open.folder; // (where it is already: its folder there is found)
		own = null;
		ownPick = 'new';
		ownOther = '';
		pending = p;
		// downloadable now? (an admin's: checked as it opens, its poster says so after)
		if (p.kind !== 'music' && !owned.get(`${p.kind}:${p.r.tmdb_id}`)) checkReady(p.kind, { tmdbId: p.r.tmdb_id });
		else if (p.kind === 'music' && p.release?.what === 'album') checkReady('music', { artist: p.release.artist, album: p.release.name });
		// fresh, in case Settings changed since the page opened
		get<S['DestinationOut'][]>('/destinations').then((d) => (folders = d));
	}

	function close() {
		dialog?.close();
		pending = null;
	}
	// Esc is Cancel: the same close (while it's adding too: the add carries on without it)
	function cancelKey(e: Event) {
		e.preventDefault();
		close();
	}
	// Closing gives the focus back to the result box that opened the dialog, which then
	// shows as highlighted (after a key, the browser shows focus): let it go
	function closed() {
		pending = null;
		const settled = mh.closed(); // (its Back entry off)
		embedded?.onclose();
		const back = opener;
		opener = null;
		// (a key pressed meanwhile moves on from the poster: that's where the focus goes back to)
		let last = back?.el ?? null;
		const seen = (e: FocusEvent) => {
			if (e.target instanceof HTMLElement && e.target !== document.body) last = e.target;
		};
		document.addEventListener('focusin', seen);
		// (once the history step's done: the router can move the focus while it goes)
		void settled.then(() => {
			document.removeEventListener('focusin', seen);
			const el = document.activeElement;
			// (handed back by the browser without the keyboard's mark: given again, with it)
			const lost = !el || el === document.body || (el === last && !el.matches(':focus-visible'));
			if (back?.keys && last?.isConnected && lost) {
				if (el === last) last.blur();
				last.focus({ preventScroll: true, focusVisible: true } as FocusOptions);
				return;
			}
			if (el instanceof HTMLElement && (el.classList.contains('pick') || (back && !back.keys && el === back.el))) el.blur();
		});
	}

	async function confirmAdd(e: SubmitEvent) {
		e.preventDefault();
		const p = pending;
		if (!p) return;
		if (p.kind === 'music' && p.release) await addRelease(p.release);
		else if (p.kind === 'music') await addArtist(p.a);
		else await add(p.r);
		if (!error) close();
	}

	$effect(() => {
		const { profileMedia: media } = info;
		const key = kind;
		get<S['ProfileOut'][]>('/quality-profiles', { media }).then((p) => {
			profiles = ownProfiles(key, p); // best first; the type's own
			profile = defaultProfileId(key, p, rules);
		});
	});
	$effect(() => {
		get<S['DestinationOut'][]>('/destinations').then((d) => (folders = d));
	});
	$effect(() => {
		// every title (all its pages), by id and by "movie:438631"
		loadTitles()
			.then((byId) => {
				const all = new Map<string, string>();
				for (const t of byId.values()) if (t.tmdb_id) all.set(`${t.kind}:${t.tmdb_id}`, t.id);
				owned = all;
				titles = byId;
				titlesRead = true;
			})
			.catch(() => {});
	});

	// A search: on Enter (the box above the tabs searches everything; "See all" opens one type). Only the latest shows.
	let seq = 0;
	let searched = $state(''); // the query the results on screen are for

	// where Add is (its tab, its search), kept in its history entry: Back from a title's page
	// opened from here comes back to it, its results shown again at once (the last search's)
	function remember() {
		if (embedded) return;
		// (a genre page of another type than the one shown now: closed)
		const tile = page.state.tile?.kind === (plugin ?? kind) ? page.state.tile : undefined;
		// (a search of everything: so, and the tab to go back to once it's emptied)
		const tab = all ? tabBefore : null;
		replaceState('', { ...page.state, tile, add: { kind, plugin, q: searched, all: !!all, tabKind: tab?.kind, tabPlugin: tab?.plugin ?? null } });
	}
	$effect(() => {
		if (embedded) return;
		const st = untrack(() => page.state.add);
		if (!st) return;
		untrack(() => {
			plugin = st.plugin;
			if (st.kind === 'movie' || st.kind === 'series' || st.kind === 'music') kind = st.kind;
			if (st.plugin) {
				pluginStart = st.q;
				return;
			}
			if (!st.q) return;
			topSearch.q = st.q;
			topSearch.done = topSearch.go; // (not searched again by the box's count)
			if (st.all) {
				// the search of everything shown again, as it was: its groups, "See all" if open
				kind = (st.tabKind as CoreKind | undefined) ?? kind;
				plugin = st.tabPlugin ?? null;
				const open = page.state.seeAll;
				searchEverything(st.q);
				if (open) reopen = open;
				return;
			}
			const f = lastFound;
			if (f && f.kind === st.kind && f.q === st.q) {
				results = f.results as typeof results;
				persons = (f.people as typeof persons) ?? [];
				artists = f.artists as typeof artists;
				if (artists) loadArtistPhotos(st.q, artists.map((a) => a.mbid));
				songs = f.songs as typeof songs;
				records = f.records as typeof records;
				episodes = (f.episodes as typeof episodes) ?? [];
				musicFirst = f.first as typeof musicFirst;
				musicProblem = f.problem as typeof musicProblem;
				searched = st.q;
			} else void run(st.q, kind);
		});
	});
	// a plugin type's search to show again (coming back), and what it searched for
	let pluginStart = $state('');
	function pluginSearched(text: string) {
		searched = text;
		remember();
	}
	// a search started for someone (a related artist): its tab, its words, run
	function searchFor(k: typeof kind, text: string) {
		plugin = null;
		kind = k;
		topSearch.q = text;
		void run(text, k);
		window.scrollTo({ top: 0 });
	}
	async function run(query: string, k: typeof kind) {
		const mine = ++seq;
		busy = true;
		error = null;
		forgetFound();
		// other words: the last search's results go at once (the same words: they stay)
		if (!sameSearch(query, searched)) {
			results = null;
			persons = [];
			artists = null;
			songs = [];
			records = [];
			episodes = [];
			subject = null;
			aboutAlbums = null;
			searched = '';
		}
		try {
			// (subjects alongside: never in the names' way, nothing said if they can't be had)
			if (k === 'music')
				void get<S['MusicSubjectOut']>('/music/subject', { q: query })
					.catch(() => null)
					.then((a) => {
						if (mine === seq) aboutAlbums = a;
					});
			else
				void get<S['SubjectOut']>('/discovery/about', { q: query, kind: k })
					.catch(() => null)
					.then((a) => {
						if (mine !== seq) return;
						subject = a;
						if (a?.items.length) void loadFound(a.items);
					});
			if (k === 'music') {
				const f = await get<S['MusicFound']>('/music/find', { q: query });
				if (mine === seq) {
					takeArtistPhotos(query, f);
					artists = f.artists;
					songs = f.songs;
					records = f.albums;
					musicFirst = f.first;
					musicProblem = f.problem;
				}
			} else {
				// (people alongside: never in the titles' way, nothing said if they can't be had)
				const found = get<S['PersonHit'][]>('/discovery/people', { q: query }).catch(() => []);
				if (k === 'series')
					void get<S['EpisodeHitOut'][]>('/discovery/episodes', { q: query })
						.catch(() => [])
						.then((e) => {
							if (mine !== seq) return;
							episodes = e;
							if (lastFound?.q === query) lastFound = { ...lastFound, episodes: e };
						});
				const r = await get<S['TitleSummary'][]>('/discovery/search', { q: query, kind: k });
				if (mine === seq) results = r;
				const who = await found;
				if (mine === seq) persons = who;
				if (mine === seq) void loadFound(r);
			}
			if (mine === seq) {
				searched = query;
				lastFound = { kind: k, q: query, results, people: persons, episodes, artists, songs, records, first: musicFirst, problem: musicProblem };
				remember();
			}
		} catch (err) {
			if (mine !== seq) return;
			error = err instanceof ApiError ? err : new ApiError(0, String(err));
			results = null;
		} finally {
			if (mine === seq) busy = false;
		}
	}

	// What the indexers have for the text (when the search finds nothing, or not the one):
	// as titles; one Fetchbox recognises is added as usual, one it doesn't is downloaded as
	// it is (the Other downloads dialog).
	let fromIndexers = $state<S['FoundOut'] | null>(null);
	let finding = $state(false);
	let findError = $state('');
	let otherPick = $state<OtherPick | null>(null);
	let choosing = $state<ChoosePick | null>(null);
	async function findIndexers(query: string) {
		const k = kind;
		const mine = ++findSeq;
		finding = true;
		findError = '';
		fromIndexers = null;
		try {
			const r = await get<S['FoundOut']>('/releases/find', { q: query, kind: k });
			if (mine === findSeq && kind === k) {
				fromIndexers = r;
				if (k !== 'music') void loadFound(r.items.map((i) => i.summary));
			}
		} catch (err) {
			if (mine === findSeq) findError = err instanceof ApiError ? err.message : String(err);
		} finally {
			if (mine === findSeq) finding = false;
		}
	}
	let findSeq = 0;
	function forgetFound() {
		findSeq++;
		fromIndexers = null;
		finding = false;
		findError = '';
	}
	// a Trending card or an indexer result with a title: Add's usual dialog
	function pickTitle(i: { summary?: S['TitleSummary'] | null; artist?: S['TrendingArtist'] | null; album?: S['TrendingAlbum'] | null; song?: S['TrendingSong'] | null; episode?: string | null; cover?: string | null }) {
		// a song on its own (a musician's most played): that song, as Add's search finds one
		if (i.song) return askRelease({ what: 'song', name: i.song.name, artist: i.song.artist, cover: i.cover ?? null, find: { title: i.song.name, artist: i.song.artist, ...(i.song.isrc ? { isrc: i.song.isrc } : {}) } });
		// an album (or single): that, not all of the artist's music
		if (i.artist && i.album?.mbid)
			askRelease({ what: 'album', name: i.album.name, artist: i.artist.name, cover: `https://coverartarchive.org/release-group/${i.album.mbid}/front-250`, find: { mbid: i.album.mbid } });
		// (Explore's charts: an album by its name and artist, found on MusicBrainz as a search's)
		else if (i.artist && i.album) askRelease({ what: 'album', name: i.album.name, artist: i.artist.name, cover: i.cover ?? null, find: { title: i.album.name, artist: i.artist.name } });
		else if (i.artist) ask({ kind: 'music', a: i.artist });
		else if (i.summary) ask({ kind: i.summary.kind === 'series' ? 'series' : 'movie', r: i.summary, episode: i.summary.kind === 'series' ? i.episode : null }); // (a show found searching movies: a show)
	}
	const people = (i: S['FoundItem']) =>
		[i.downloading ? tx.n_downloading(i.downloading) : i.sharing ? tx.n_sharing(i.sharing) : '', [...new Set(i.qualities.map((t) => t.split('-').pop()))].slice(0, 2).join(' · ')]
			.filter(Boolean)
			.join(' · ');

	// the box emptied: back to Trending (a search still on its way is dropped)
	$effect(() => {
		if (embedded || topSearch.q.trim()) return;
		seq++;
		results = null;
		persons = [];
		artists = null;
		songs = [];
		records = [];
		episodes = [];
		searched = '';
		busy = false;
		error = null;
		forgetFound();
		// (a search of everything: gone, the tabs back as they were)
		untrack(() => {
			if (!all) return;
			allSeq++;
			all = null;
			placed = null;
			clearTimeout(settling);
			if (seeAll) {
				seeAll = null;
				if (page.state.seeAll) history.back();
			}
			pluginStart = '';
			if (tabBefore) ({ kind, plugin } = tabBefore);
			tabBefore = null;
		});
		// (emptied: coming back shows the rows, not the last search; a plugin type's box is
		// its own, and says so itself)
		if (!untrack(() => plugin)) untrack(remember);
	});

	// A search made in the top bar's box (here, or "See all results" from another page):
	// searched here, once; a result chosen on another page: its dialog open, the search behind
	$effect(() => {
		const g = topSearch.go;
		if (embedded) return;
		untrack(() => {
			if (g === topSearch.done) return;
			topSearch.done = g;
			const text = topSearch.q.trim();
			if (text) searchEverything(text);
			const p = topSearch.pick;
			topSearch.pick = null;
			if (p) openPick(p);
		});
	});
	function openPick(p: Pick) {
		if (p.what === 'title') ask({ kind: p.r.kind === 'series' ? 'series' : 'movie', r: p.r });
		else if (p.what === 'episode') {
			const code = `S${String(p.e.season).padStart(2, '0')}E${String(p.e.episode).padStart(2, '0')}`;
			ask({ kind: 'series', r: p.e.show, episode: code, picked: true });
		} else if (p.what === 'artist') ask({ kind: 'music', a: p.a });
		else if (p.what === 'song')
			askRelease({ what: 'song', name: p.s.title, artist: p.s.artist, cover: p.s.cover, find: { title: p.s.title, artist: p.s.artist, ...(p.s.isrc ? { isrc: p.s.isrc } : {}) } });
		else if (p.what === 'album') askRelease({ what: 'album', name: p.a.title, artist: p.a.artist, cover: p.a.cover, find: { title: p.a.title, artist: p.a.artist } });
		else if (p.what === 'plugin') {
			const k = pluginKinds.find((x) => x.id === p.kind);
			if (k) pluginPick = { kind: k, hit: p.hit };
			else pickPlugin = p; // (the plugins' types not read yet: once they are)
		}
	}
	let pickPlugin = $state<Extract<Pick, { what: 'plugin' }> | null>(null);
	$effect(() => {
		const p = pickPlugin;
		const k = p && pluginKinds.find((x) => x.id === p.kind);
		if (p && k) untrack(() => ((pluginPick = { kind: k, hit: p.hit }), (pickPlugin = null)));
	});
	// (Back to a group opened in place: opened again once its search is in)
	let reopen = $state<string | null>(null);
	$effect(() => {
		const g = reopen;
		if (!g || !all || !quickIn || !placed) return;
		untrack(() => {
			reopen = null;
			openGroup(g, false);
		});
	});

	// Search everything (the box above the tabs, on Enter): every type at once, and people,
	// shown grouped in the tabs' place until the box is emptied. Each group fills in as its
	// answer arrives; one that can't be had is left out, nothing said.
	type Everything = {
		q: string;
		movie: S['TitleSummary'][] | null;
		series: S['TitleSummary'][] | null;
		music: S['MusicFound'] | null; // (its songs and albums: Deezer, quick)
		musicArtists: S['MusicFound'] | null; // (its artists: MusicBrainz, can take seconds)
		people: S['PersonHit'][] | null;
		episodes: S['EpisodeHitOut'][] | null; // (shows' episodes by their name: "Ozymandias")
		about: (S['SubjectOut'] | null)[] | null; // (movies and shows about the words: "heist")
		plugins: Record<string, S['HitOut'][] | null>;
	};
	let all = $state<Everything | null>(null);
	// a group opened in place ("See all"): 'movie', 'series', 'music' or a plugin type's id
	let seeAll = $state<string | null>(null);
	// the tab shown before the search, shown again once the box is emptied
	let tabBefore: { kind: CoreKind; plugin: string | null } | null = null;
	let allSeq = 0;
	let libraryOpen = $state(false); // (In your library: all of them shown)
	let pluginPick = $state<{ kind: S['MediaKindOut']; hit: S['HitOut'] } | null>(null); // a plugin type's found one: its Add dialog
	const EVERY = 'all'; // (the box's past searches: one list for every type)
	const NO_MUSIC: S['MusicFound'] = { artists: [], songs: [], albums: [], first: 'artists', photos: false, problem: null };
	function searchEverything(query: string) {
		const mine = ++allSeq;
		seq++; // (a single type's search on its way: dropped)
		busy = false;
		forgetFound();
		if (!all) tabBefore = { kind, plugin };
		// the same words again (capitals and spaces aside): what's shown stays while it's
		// asked again, each part replaced as it answers; other words: cleared at once
		const again = !!all && sameSearch(query, all.q);
		if (seeAll) closeGroup();
		const kinds = pluginKinds;
		if (!again) {
			libraryOpen = false;
			all = { q: query, movie: null, series: null, music: null, musicArtists: null, people: null, episodes: null, about: null, plugins: Object.fromEntries(kinds.map((k) => [k.id, null])) };
			placed = null;
			artistsLate = false;
			clearTimeout(settling);
			settling = setTimeout(() => {
				if (mine === allSeq && all && !placed) placed = untrack(() => ranked);
			}, SETTLE_MS);
		}
		searched = query;
		remember(); // (Back from a title's page: this search shown again)
		const now = () => mine === allSeq && all !== null;
		for (const k of ['movie', 'series'] as const)
			get<S['TitleSummary'][]>('/discovery/search', { q: query, kind: k })
				.catch(() => [])
				.then((got) => {
					if (!now()) return;
					const r = listOf<S['TitleSummary']>(got);
					all![k] = r;
					void loadFound(r);
				});
		// (music in two parts side by side: its songs and albums don't wait on its artists)
		get<S['MusicFound']>('/music/find', { q: query, part: 'songs' })
			.catch(() => NO_MUSIC)
			.then((f) => now() && (all!.music = musicOf(f, NO_MUSIC)));
		get<S['MusicFound']>('/music/find', { q: query, part: 'artists' })
			.catch(() => NO_MUSIC)
			.then((got) => {
				if (!now()) return;
				const f = musicOf(got, NO_MUSIC);
				takeArtistPhotos(query, f);
				artistsLate = placed !== null && placed.includes('music');
				all!.musicArtists = f;
				if (seeAll === 'music') {
					artists = f.artists;
					musicProblem = f.problem;
				}
			});
		get<S['PersonHit'][]>('/discovery/people', { q: query })
			.catch(() => [])
			.then((p) => now() && (all!.people = listOf(p)));
		get<S['EpisodeHitOut'][]>('/discovery/episodes', { q: query })
			.catch(() => [])
			.then((e) => now() && (all!.episodes = listOf(e)));
		Promise.all(
			(['movie', 'series'] as const).map((k) =>
				get<S['SubjectOut']>('/discovery/about', { q: query, kind: k }).catch(() => null)
			)
		).then((got) => {
			if (!now()) return;
			const about = got.map((a) => (a && Array.isArray(a.items) ? a : null));
			all!.about = about;
			void loadFound(about.flatMap((a) => a?.items ?? []));
		});
		for (const k of kinds)
			get<S['HitOut'][]>(`/plugins/kinds/${k.id}/search`, { q: query })
				.catch(() => [])
				.then((got) => {
					if (!now()) return;
					const h = listOf<S['HitOut']>(got);
					all!.plugins[k.id] = h;
					keepHits(k.id, query, h);
				});
	}
	// what's here already whose name has every word searched: its page
	const inLibrary = $derived.by(() => {
		if (!all) return [];
		const q = all.q;
		return [...titles.values()].filter((t) => matchOf(q, t.name, t.original_name, ...(t.alt_titles ?? [])) > 0).slice(0, 24);
	});
	// what's still being searched (its group's place: below what's shown), and whether
	// anything has answered yet
	const stillOut = $derived.by(() => {
		if (!all) return [];
		const out: string[] = [];
		if (all.movie === null) out.push(kindOf('movie').plural);
		if (all.series === null) out.push(kindOf('series').plural);
		if (all.music === null || all.musicArtists === null) out.push(kindOf('music').tab.toLowerCase());
		for (const k of pluginKinds) if (all.plugins[k.id] === null) out.push(k.name.toLowerCase());
		return out;
	});
	const allBusy = $derived(!!all && (stillOut.length > 0 || all.people === null || all.episodes === null || all.about === null));
	// Music's two parts as one answer: its songs and albums, its artists, and which first
	const musicNow = $derived.by((): S['MusicFound'] | null => {
		const f = all?.music;
		const a = all?.musicArtists;
		if (!f && !a) return null;
		return {
			songs: f?.songs ?? [],
			albums: f?.albums ?? [],
			artists: a?.artists ?? [],
			first: a?.first === 'artists' ? 'artists' : (f?.first ?? 'songs'),
			photos: a?.photos ?? false,
			problem: [f?.problem, a?.problem].filter(Boolean).join('; ') || null
		};
	});
	// (each type's group: what isn't here yet; a title that is, is under In your library)
	// (and only what answers the words: a loose match isn't shown here, "See all" has it)
	const titleMatch = (r: S['TitleSummary']) => matchOf(all?.q ?? '', r.name, r.original_name, local(r)?.name);
	const newMovies = $derived((all?.movie ?? []).filter((r) => !owned.has(`movie:${r.tmdb_id}`) && titleMatch(r) > 0));
	const newShows = $derived((all?.series ?? []).filter((r) => !owned.has(`series:${r.tmdb_id}`) && titleMatch(r) > 0));
	const newArtists = $derived((musicNow?.artists ?? []).filter((a) => !a.in_library && matchOf(all?.q ?? '', a.name) > 0));
	const musicAlbums = $derived((musicNow?.albums ?? []).filter((r) => matchOf(all?.q ?? '', r.title, r.artist) > 0));
	const musicSongs = $derived((musicNow?.songs ?? []).filter((r) => matchOf(all?.q ?? '', r.title, r.artist) > 0));
	const pluginHits = (id: string) => (all?.plugins[id] ?? []).filter((h) => !h.title_id && matchOf(all?.q ?? '', h.name) > 0);
	const foundEpisodes = $derived((all?.episodes ?? []).filter((e) => matchOf(all?.q ?? '', e.name) > 0));
	// movies and shows about the words, not already in a group (or here already)
	const aboutFound = $derived.by(() => {
		const seen = new Set([...newMovies, ...newShows].map((r) => `${r.kind}:${r.tmdb_id}`));
		const out: S['TitleSummary'][] = [];
		const lists = (all?.about ?? []).map((a) => a?.items ?? []);
		for (let i = 0; i < Math.max(0, ...lists.map((l) => l.length)); i++)
			for (const l of lists) {
				const r = l[i];
				if (r && !seen.has(`${r.kind}:${r.tmdb_id}`) && !owned.has(`${r.kind}:${r.tmdb_id}`)) {
					seen.add(`${r.kind}:${r.tmdb_id}`);
					out.push(r);
				}
			}
		return out;
	});
	const aboutSubjects = $derived([...new Set((all?.about ?? []).flatMap((a) => a?.subjects ?? []))]);
	const foundPeople = $derived((all?.people ?? []).filter((p) => matchOf(all?.q ?? '', p.name) > 0));
	// the groups in order: the one that answers the words best first (a film's exact name:
	// Movies; a band's: Music), else Movies, TV shows, Music, then each plugin type
	const ranked = $derived.by(() => {
		if (!all || !musicNow) return rankOrder(null);
		return rankOrder(musicNow);
	});
	function rankOrder(m: S['MusicFound'] | null): string[] {
		if (!all) return [];
		const q = all.q;
		const g: { key: string; score: number }[] = [
			// (what's here already counts for its type's place: "The Matrix" had, Movies first)
			{ key: 'movie', score: newMovies.length ? bestOf((all.movie ?? []).map(titleMatch)) : -1 },
			{ key: 'series', score: newShows.length ? bestOf((all.series ?? []).map(titleMatch)) : -1 },
			{
				key: 'music',
				score:
					newArtists.length || musicAlbums.length || musicSongs.length
						? Math.max(bestOf((m?.artists ?? []).map((a) => matchOf(q, a.name))), bestOf((m?.albums ?? []).map((r) => matchOf(q, r.title, r.artist))), bestOf((m?.songs ?? []).map((r) => matchOf(q, r.title, r.artist))))
						: -1
			},
			...pluginKinds.map((k) => {
				const h = pluginHits(k.id);
				return { key: k.id, score: h.length ? bestOf(h.map((x) => matchOf(q, x.name))) : -1 };
			}),
			{ key: 'episodes', score: foundEpisodes.length ? bestOf(foundEpisodes.map((e) => matchOf(q, e.name))) : -1 },
			// (what's about the words: after every name that answers them)
			{ key: 'about', score: aboutFound.length ? 0 : -1 }
		];
		return rankGroups(g);
	}
	// What's on screen never moves: the groups' order is settled a moment after the first
	// answers (those arriving by then take their place by how well they match); one that
	// answers later goes below what's shown, never above it.
	let placed = $state<string[] | null>(null);
	let artistsLate = $state(false); // (Music shown before its artists answered: they go below)
	let settling: ReturnType<typeof setTimeout> | undefined;
	// (the quick ones in: movies, shows, music's songs; or nothing left to wait for)
	const quickIn = $derived(!!all && all.movie !== null && all.series !== null && all.music !== null);
	$effect(() => {
		if (all && !placed && (quickIn || !allBusy)) {
			clearTimeout(settling);
			placed = untrack(() => ranked);
		}
	});
	// (once settled, each group answering later joins the end, in the order they come)
	$effect(() => {
		const now = ranked;
		untrack(() => {
			if (placed && now.some((g) => !placed!.includes(g))) placed = [...placed, ...now.filter((g) => !placed!.includes(g))];
		});
	});
	const groupOrder = $derived(settledOrder(placed, ranked));
	const musicCount = $derived(musicNow ? musicNow.artists.length + musicNow.albums.length + musicNow.songs.length : 0);
	const foundNothing = $derived(
		!!all &&
			!allBusy &&
			!inLibrary.length &&
			!ranked.length &&
			!foundPeople.length
	);
	// "See all": that type's whole search, in the groups' place (Back: the groups again)
	function openGroup(k: string, push = true) {
		const a = all;
		if (!a) return;
		if (push) pushState('', { ...page.state, seeAll: k });
		seeAll = k;
		window.scrollTo({ top: 0 });
		if (pluginKinds.some((p) => p.id === k)) {
			plugin = k;
			pluginStart = a.q;
			return;
		}
		plugin = null;
		kind = k as CoreKind;
		error = null;
		if (k === 'music') {
			const f = musicNow ?? NO_MUSIC;
			results = null;
			artists = f.artists;
			songs = f.songs;
			records = f.albums;
			musicFirst = f.first as typeof musicFirst;
			musicProblem = f.problem;
			searched = a.q;
			void get<S['MusicSubjectOut']>('/music/subject', { q: a.q })
				.catch(() => null)
				.then((s) => seeAll === 'music' && (aboutAlbums = s));
		} else {
			// (shown at once, then its episodes and what it's about added)
			results = a[k as 'movie' | 'series'];
			artists = null;
			searched = a.q;
			void run(a.q, k as CoreKind);
		}
	}
	function clearOne() {
		seq++;
		busy = false;
		results = null;
		persons = [];
		artists = null;
		songs = [];
		records = [];
		episodes = [];
		subject = null;
		aboutAlbums = null;
		forgetFound();
	}
	function closeGroup() {
		seeAll = null;
		pluginStart = '';
		if (plugin) plugin = null;
		clearOne();
		if (all) searched = all.q;
	}
	// Back from a group opened in place: the groups again
	$effect(() => {
		const open = page.state.seeAll;
		untrack(() => {
			if (!open && seeAll) closeGroup();
		});
	});

	async function addArtist(a: S['ArtistHit']) {
		addingArtist = a.mbid;
		error = null;
		try {
			const body = {
				mbid: a.mbid,
				profile_id: profile,
				monitor_mode: artistMode,
				album_kinds: albumKinds,
				search: searchNow,
				...folderChoice('music'),
				...ownChoice(),
				...keepBody(keepFor)
			};
			await finish(await addInBackground('/music/artists', body, a.name, open), a.name);
		} catch (err) {
			error = err instanceof ApiError ? err : new ApiError(0, String(err));
		} finally {
			addingArtist = null;
		}
	}

	async function addRelease(r: Release) {
		addingArtist = r.pick?.artist_mbid ?? r.name;
		error = null;
		try {
			// always through the background (followed a moment): the button never waits on
			// MusicBrainz (an artist's whole catalogue is many of its requests)
			await addLater(r, r.pick);
		} catch (err) {
			error = err instanceof ApiError ? err : new ApiError(0, String(err));
		} finally {
			addingArtist = null;
		}
	}

	// what adding a movie or show sends: the dialog's choices (Add, and "Add the other N")
	function titleBody(r: S['TitleSummary'], kind: 'movie' | 'series', mine = true) {
		return {
			kind,
			tmdb_id: r.tmdb_id,
			profile_id: profile,
			search: searchNow,
			// in Plex already and not searched now: never searched for by itself either
			hold: !searchNow && (inServer(kind, r.tmdb_id) || (mine && !!onDisk)),
			...folderChoice(kind),
			...(mine ? ownChoice() : {}), // (its own folder: the title's alone)
			...keepBody(keepFor),
			...(kind === 'series' ? seriesChoice() : { minimum_availability: availability })
		};
	}
	// the Download line's words for the episodes ticked: the one named ("Just S05E14"), how
	// many, or all of them
	function episodesSummary(): string {
		const p = pending;
		if (!showEps.length) return p?.kind === 'series' && p.episode ? tx.just_episode(p.episode) : tx.choose_episodes;
		if (epsPicked === showEps.length) return tx.import_mode_all;
		if (epsPicked === 1) {
			const e = showEps.find((x) => epChosen.has(epKey(x.season, x.number)))!;
			return tx.just_episode(`S${String(e.season).padStart(2, '0')}E${String(e.number).padStart(2, '0')}`);
		}
		return tx.n_episodes_chosen(epsPicked);
	}
	// a show's Download: its mode, or the episodes ticked (every one of them: the whole show,
	// new episodes too)
	function seriesChoice() {
		if (monitorMode !== 'choose') return { monitor_mode: monitorMode };
		if (showEps.length && epsPicked === showEps.length) return { monitor_mode: 'all' };
		const ticked = showEps.length
			? showEps.filter((e) => epChosen.has(epKey(e.season, e.number))).map((e) => ({ season: e.season, episode: e.number }))
			: [...epChosen].map((k) => k.split(':').map(Number)).map(([season, episode]) => ({ season, episode })); // (its episodes not had yet: the one named)
		return { monitor_episodes: ticked };
	}
	// a title's page from the dialog: the dialog closed if it's the page it's open on (a
	// title's related row: the title itself), else that page in place of the dialog
	function goTitle(id: string) {
		if (page.url.pathname === `/title/${id}`) return close();
		void mh.leave(`/title/${id}`);
	}
	// Complete your collections: a missing one's name opens its dialog (a film; an album, as
	// Explore's does); a show's season: the show's page (the show is yours already)
	function pickMissing(c: S['CollectionOut'], m: S['MissingOut']) {
		if (c.kind === 'movie' && m.tmdb_id) {
			const id = m.tmdb_id;
			ask({ kind: 'movie', r: { kind: 'movie', tmdb_id: id, name: m.name, year: m.year ?? null, poster_url: m.poster_url ?? null, overview: '' } });
			// (its blurb and rating: filled in as they come, the dialog open meanwhile)
			get<S['MovieDetail']>(`/discovery/movies/${id}`)
				.then((d) => {
					const p = pending;
					if (p?.kind !== 'movie' || p.r.tmdb_id !== id) return;
					p.r.overview = d.overview;
					p.r.rating = d.rating ?? null;
					p.r.votes = d.votes ?? null;
					p.r.poster_url ??= d.poster_url ?? null;
				})
				.catch(() => {});
			return;
		}
		if (c.kind === 'music')
			return askRelease({
				what: 'album',
				name: m.name,
				artist: c.name,
				cover: m.poster_url ?? (m.mbid ? `https://coverartarchive.org/release-group/${m.mbid}/front-250` : null),
				find: m.mbid ? { mbid: m.mbid } : { title: m.name, artist: c.name }
			});
		if (c.title_id) goTitle(c.title_id);
	}
	function pickRelated(p: RelatedPick) {
		if (p.artist) {
			// an artist like it: in the library, its page; else its dialog
			if (p.artist.title_id) return goTitle(p.artist.title_id);
			void askArtist(p.artist.name, p.artist.mbid);
			return;
		}
		const v = p.video;
		if (!v) return;
		if (v.title_id) goTitle(v.title_id);
		else ask({ kind: v.kind === 'series' ? 'series' : 'movie', r: v });
	}
	// an artist by name (a related one): MusicBrainz's with that id where it's known (never a
	// namesake), else of that very name; its dialog (its page when it's here); not found:
	// Add's music search for it
	async function askArtist(name: string, mbid?: string | null) {
		// (MusicBrainz busy for a moment: once more, shortly)
		const find = () => get<S['ArtistHit'][]>('/music/search', { q: name });
		const hits = await find().catch(() => new Promise<S['ArtistHit'][]>((ok) => setTimeout(() => find().then(ok, () => ok([])), 2000)));
		const a = mbid ? hits.find((h) => h.mbid === mbid) : hits.find((h) => h.name.toLowerCase() === name.toLowerCase());
		if (a?.in_library) return goTitle(a.in_library);
		if (a) return ask({ kind: 'music', a });
		if (embedded) {
			embedded.onclose();
			return void goto(`/add?kind=music&q=${encodeURIComponent(name)}`);
		}
		close();
		searchFor('music', name);
	}

	async function add(r: S['TitleSummary']) {
		const kind = r.kind === 'series' ? 'series' : 'movie'; // the title's own (a show found searching movies)
		adding = r.tmdb_id;
		error = null;
		try {
			const body = titleBody(r, kind);
			const name = `${local(r)?.name || r.name}${r.year ? ` (${r.year})` : ''}`;
			// in Plex already: count the file in its folder now (if it's in one of Fetchbox's
			// library folders), rather than at the next library check
			const have = inServer(kind, r.tmdb_id) || !!onDisk;
			const extra = versionsPicked.filter((v) => v !== profile && profiles.some((p) => p.id === v && p.kind === kind));
			// its extra versions first, then its folder looked in (a copy there goes to its version)
			const then = async (id: string) => {
				// (searched now or later, as the title is: "Search for it right away")
				for (const v of extra) await post(`/titles/${id}/versions`, { profile_id: v, search: searchNow }).catch(() => {});
				if (have) await post(`/titles/${id}/rescan`, {}).catch(() => {});
			};
			await finish(await addInBackground('/titles', body, name, open), name, extra.length || have ? then : undefined);
		} catch (err) {
			error = err instanceof ApiError ? err : new ApiError(0, String(err));
		} finally {
			adding = null;
		}
	}
</script>

<!-- the Add dialog (with its versions, trailer and pictures): in Add's page, or alone on
     another page (embedded: a title's related row) -->
{#snippet addDialog()}
<dialog class="add-dialog" bind:this={dialog} onclose={closed} oncancel={cancelKey} aria-labelledby="add-title">
	{#if pending}
		<!-- close, always in reach: it stays at the top while the dialog scrolls -->
		<div class="dialog-x-row"><button type="button" class="dialog-x" tabindex="-1" onclick={close} aria-label={tx.close} title={tx.close}>✕</button></div>
		{@const isMusic = pending.kind === 'music'}
		{@const rel = pending.kind === 'music' ? pending.release : undefined}
		{@const name = rel ? rel.name : pending.kind === 'music' ? pending.a.name : `${local(pending.r)?.name || pending.r.name}${pending.r.year ? ` (${pending.r.year})` : ''}`}
		{@const sub = rel ? (rel.what === 'album' || rel.pick?.album_kind === 'single' ? inLang(musicAbout?.album) : null) : isMusic ? inLang(musicAbout?.artist) : null}
		{@const overview = pending.kind !== 'music' ? local(pending.r)?.overview || pending.r.overview || '' : ''}
		{@const artistAbout = rel ? inLang(musicAbout?.artist) : null}
		<form method="dialog" class="stack" onsubmit={confirmAdd}>
			<!-- what it is, and each description under the line it describes: the song's or
			     album's (or the title's) under "Add …", the artist's under "… by them" -->
			<div class="head">
				{#if pending.kind !== 'music'}
					<button type="button" class="head-cover enlarge" onclick={() => (viewing = coverSlide())} disabled={!slides.length} aria-label={tx.show_picture_larger}><Cover src={local(pending.r)?.poster_url || pending.r.poster_url} name={local(pending.r)?.name || pending.r.name} width="var(--add-cover, 88px)" radius="6px" eager /></button>
				{:else if rel}
					<button type="button" class="head-cover enlarge" onclick={() => (viewing = coverSlide())} disabled={!slides.length} aria-label={tx.show_picture_larger}><Cover src={rel.cover ?? rel.pick?.cover ?? null} name={rel.name} width="var(--add-cover, 88px)" ratio="1" radius="6px" eager /></button>
				{:else if musicPhoto || musicAbout?.photo || artistPhoto(pending.a.mbid)}
					<!-- the artist: Deezer's photo from the search, else Wikimedia Commons' -->
					<button type="button" class="head-cover enlarge" onclick={() => (viewing = coverSlide())} disabled={!slides.length} aria-label={tx.show_picture_larger}><Cover src={musicPhoto || musicAbout?.photo || artistPhoto(pending.a.mbid)} name={pending.a.name} width="var(--add-cover, 88px)" ratio="1" radius="6px" eager /></button>
				{/if}
				<div class="head-text">
					<h2 id="add-title">{tx.add(name)}</h2>
					{#if sub}<Blurb text={sub.text} url={sub.url} small />{:else if overview}<Blurb text={overview} small />{/if}
					{#if rel}
						<p class="muted small">
							{tx.by(rel.what === 'song' ? tx.what_song : (KIND_WORD[rel.pick?.album_kind ?? 'album'] ?? tx.kw_album).replace(/^./, (c) => c.toUpperCase()), rel.pick?.artist ?? rel.artist, rel.what === 'album' && rel.pick?.year ? tx.year_dot(rel.pick.year) : '')}
						</p>
					{/if}
					<!-- when it's out (a movie's or a show's), under what it's about -->
					<!-- (and its status at the end of that line: as the banner's, beside its facts) -->
					{#snippet videoStatus()}
						<!-- the icon (its words: hover text); what's there
						     already is added without searching -->
						{#if pending && pending.kind !== 'music'}
							{@const k = pending.kind}
							{@const id = pending.r.tmdb_id}
							{#if inServer(k, id)}
								<StatusMark tone="inplex" label={tx.in_app(server.app)} icon />
							{:else if onDisk}
								<span class="have-badge in-line" title="{onDisk.name} · {tx.in_your_library_folder_file(onDisk.files, onDisk.files === 1 ? '' : 's')}">{tx.in_library_folder}</span>
							{:else if !owned.get(`${k}:${id}`) && videoMark(k, id)}
								<StatusMark tone="ready" label={tx.ready_downloadable} detail={readyDetail(videoMark(k, id)!)} icon />
							{/if}
						{/if}
					{/snippet}
					{#if !isMusic}
						{#if detail}<ReleaseDates {detail} after={videoStatus} />{:else}<div class="small">{@render videoStatus()}</div>{/if}
					{/if}
					{#if artistAbout}<Blurb text={artistAbout.text} url={artistAbout.url} lines={2} small />{/if}
					<!-- to be sure it's the right one before anything downloads -->
					{#if rel}
						{#if rel.pick}
							<!-- its page elsewhere, then its status: the icon (its words: hover text) -->
							{@const ready = rel.what === 'album' ? albumMark(rel.artist, rel.name) : null}
							<div class="links">
								<a class="small verify" href="https://musicbrainz.org/release-group/{rel.pick.album_mbid}" target="_blank" rel="noreferrer">{tx.check_it_on_musicbrainz}</a>
								{#if youtubeLink}<a class="small youtube" href={localUrl(youtubeLink)} target="_blank" rel="noreferrer">YouTube ↗</a>{/if}
								{#if rel.pick.have === 'album' || rel.pick.have === 'song'}
									<span class="small"><StatusMark tone="acquired" label={tx.chip_in_library} icon /></span>
								{:else if rel.pick.have === 'wanted'}
									<span class="small">{#if looksFor()}<StatusMark tone="missing" label={tx.chip_missing} icon />{:else}<StatusMark tone="waiting" label={tx.chip_waiting} icon />{/if}</span>
								{:else if ready}
									<span class="small"><StatusMark tone="ready" label={tx.ready_downloadable} detail={readyDetail(ready)} icon /></span>
								{/if}
							</div>
						{/if}
					{:else if pending.kind === 'music'}
						<div class="links">
							<a class="small verify" href="https://musicbrainz.org/artist/{pending.a.mbid}" target="_blank" rel="noreferrer">{tx.check_it_on_musicbrainz}</a>
							{#if youtubeLink}<a class="small youtube" href={localUrl(youtubeLink)} target="_blank" rel="noreferrer">YouTube ↗</a>{/if}
						</div>
					{:else}
						<div class="links">
							<!-- its trailer, played over the dialog (Ctrl, ⌘ or the middle button: a tab) -->
							{#if detail?.trailer_url}
								{@const t = detail.trailer_url}
								<a class="button small" href={localUrl(t)} target="_blank" rel="noreferrer" onclick={(e) => {
									if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0 || !youtubeId(t)) return;
									e.preventDefault();
									playing = detail?.trailers?.length ? detail.trailers : [{ url: t, name: null, type: 'Trailer', official: true }];
								}}>{tx.trailer}</a>
							{/if}
							<a class="small" href={localUrl(`https://www.themoviedb.org/${pending.kind === 'movie' ? 'movie' : 'tv'}/${pending.r.tmdb_id}`)} target="_blank" rel="noreferrer">{tx.check_it_on_tmdb}</a>
						</div>
					{/if}
				</div>
			</div>
			<!-- a song or an album: what downloads (only that) -->
			{#if rel}
				{#if rel.problem}
					<!-- (MusicBrainz busy, say: asked again when wanted) -->
					{#if rel.missing}
						<!-- not on MusicBrainz: what the indexers have for it instead -->
						<p class="notice error small">{rel.problem} <button type="button" class="link small" onclick={() => { const q = `${rel.artist} ${rel.name}`; dialog?.close(); findIndexers(q); }}>{tx.search_the_indexers}</button></p>
					{:else}
						<!-- busy: Add still adds it (in the background), or ask again now -->
						<p class="notice warn small">{rel.problem} {tx.add_anyway_later} <button type="button" class="link small" onclick={() => rel && askRelease({ what: rel.what, name: rel.name, artist: rel.artist, cover: rel.cover, find: rel.find })}>{tx.try_again}</button></p>
					{/if}
				{:else if !rel.pick}
					<p class="muted small">{tx.finding_it_on_musicbrainz}</p>
				{:else if pickShape(rel) === 'none' || pickShape(rel) === 'some'}
					<!-- songs ticked: none (Add waits), or some of them (just those) -->
					<p class="small about" class:warn-text={pickShape(rel) === 'none'}>
						{pickShape(rel) === 'none' ? noneWords(rel) : tx.only_the_songs_ticked(songsPicked(rel), rel.pick.album)}
					</p>
				{:else if pickShape(rel) === 'one'}
					{@const one = newlyTicked(rel)[0]}
					<p class="small about">
						{#if one && one.recording !== rel.pick.recording}<strong>{one.title}</strong> · {/if}{tx.from_the(KIND_WORD[rel.pick.album_kind] ?? tx.kw_release)} <strong>{rel.pick.album}</strong>{tx.only_this_song_is_downloaded(rel.pick.year ? ` (${rel.pick.year})` : '', rel.pick.album_kind === 'single' ? '' : tx.not_rest_of_album)}
					</p>
					<!-- a song from an album: that album's description here, not under the song -->
					{#if rel.pick.album_kind !== 'single' && inLang(musicAbout?.album)}
						{@const al = inLang(musicAbout?.album)}
						{#if al}<Blurb text={al.text} url={al.url} lines={2} small />{/if}
					{/if}
				{:else}
					<p class="small about">{tx.only_this_is_downloaded_not_the(KIND_WORD[rel.pick.album_kind] ?? 'album', rel.pick.artist)}</p>
				{/if}
				{#if rel.pick && rel.tracks && rel.chosen && rel.tracks.length > 1}
					<!-- its songs, ticked as the search says (a song: it; an album: all); any
					     changed here, before it's added -->
					{@const discs = [...new Set(rel.tracks.map((t) => t.disc))]}
					<PickList
						label={tx.songs_of(rel.pick.album)}
						bind:chosen={rel.chosen}
						disabled={addingArtist !== null}
						groups={discs.map((d) => ({
							key: `disc${d}`,
							label: tx.disc_n(d),
							items: rel!.tracks!.filter((t) => t.disc === d).map((t) => {
								const here = rel!.yours?.get(t.recording);
								return { key: t.recording, label: `${t.number}. ${t.title}`, detail: t.length_ms ? minutes(Math.round(t.length_ms / 1000)) : '', locked: here === undefined ? undefined : { label: here ? tx.chip_in_library.replace('✓ ', '') : tx.song_wanted, here } };
							})
						}))}
					/>
				{/if}
			{/if}
			{#if shots.length}
				<div class="shots">
					{#each shots as url, i (url)}
						<button type="button" class="shot" onclick={() => (viewing = Math.max(0, sceneSlide(i)))} aria-label={tx.show_scene_of_larger(i + 1, shots.length)}>
							<img use:loads src={smallPicture(url)} alt="" loading="lazy" />
						</button>
					{/each}
				</div>
			{/if}
			{#if cast.length}
				<div class="cast-row">
					<span class="small muted">{tx.cast}</span>
					<CastList {cast} onopen={(href) => void mh.leave(href)} />
				</div>
			{/if}
			<!-- an artist's members (a band's), or the bands they're in -->
			{#if pending.kind === 'music' && !pending.release && pending.a.mbid}<BandPeople mbid={pending.a.mbid} as="small" onopen={(href) => void mh.leave(href)} />{/if}

			<div class="settings stack">
			<!-- (open by itself for an episode named on a card or found by name: its episodes
			     are the choice, in view straight away) -->
			<details class="change" open={pending.kind === 'series' && !!pending.episode}>
			<summary>
				{[profile, ...versionsPicked.filter((v) => v !== profile)].map(profileName).filter(Boolean).join(' + ')}
				{#if pending.kind === 'series'}· {monitorMode === 'choose' ? episodesSummary() : (MODES.find(([v]) => v === monitorMode)?.[1] ?? monitorMode)}{:else if pending.kind !== 'music'}· {AVAIL.find(([v]) => v === availability)?.[1] ?? availability}{/if}
				{#if pending.kind === 'series' && monitorMode === 'choose' && pending.episode}
					<span class="muted small">{pending.picked ? tx.from_the_episode : tx.from_the_card}</span>
				{:else}
					<!-- (plain words here: a link inside a summary can't be reached by keyboard) -->
					<span class="muted small">{tx.from_2} {tx.download_rules}{tx.change_for_this_title}</span>
				{/if}
			</summary>
			<!-- (its own grid: a <details>'s contents sit in one box of their own, so the
			     details' gap doesn't space them) -->
			<div class="change-body">
			{#if !(pending.kind === 'series' && monitorMode === 'choose' && pending.episode)}
				<p class="muted small rules-link"><a href="/settings/rules">{tx.download_rules}</a></p>
			{/if}
			<label class="field">
				{tx.quality}
				<select bind:value={profile} required>
					{#each profiles as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
				</select>
			</label>
			{#if (pending.kind === 'movie' || pending.kind === 'series') && profiles.some((p) => p.kind === pending!.kind && p.id !== profile)}
				{@const k = pending.kind}
				<div class="also">
					{#if versionsPicked.filter((v) => v !== profile).length}
						<span class="muted small">{tx.also_keep}</span>
						{#each versionsPicked.filter((v) => v !== profile) as v (v)}
							<span class="ver-pick">{profileName(v)}<button type="button" class="ver-x" aria-label={tx.dont_add(profileName(v))} title={tx.dont_add(profileName(v))} onclick={() => (versionsPicked = versionsPicked.filter((x) => x !== v))}>✕</button></span>
						{/each}
					{/if}
					<button type="button" class="link small" onclick={() => pickVersion(k, name)}>{tx.add_a_version}</button>
				</div>
			{/if}

			{#if pending.kind === 'series'}
				<label class="field">
					{tx.download}
					<select
						bind:value={monitorMode}
						onchange={() => {
							// chosen from the show itself: every episode ticked to start with
							if (monitorMode === 'choose' && epChosen.size === 0) epChosen = new Set(showEps.map((e) => epKey(e.season, e.number)));
						}}
					>
						{#each MODES as [v, l] (v)}<option value={v}>{l}</option>{/each}
						<!-- (its episodes not had yet: offered once they are, unless one's named) -->
						<option value="choose" disabled={!showEps.length && !pending.episode}>{tx.choose_episodes}</option>
					</select>
				</label>
				{#if monitorMode === 'choose' && showEps.length}
					<PickList
						label={tx.episodes_of(name)}
						bind:chosen={epChosen}
						disabled={adding !== null}
						groups={detail && 'seasons' in detail
							? detail.seasons
									.filter((x) => x.episodes.length)
									.map((x) => ({
										key: `s${x.number}`,
										label: x.number === 0 ? tx.specials : tx.season_n(x.number),
										items: x.episodes.map((e) => ({
											key: epKey(x.number, e.number),
											label: `${e.number}. ${e.name || tx.episode_n(e.number)}`,
											detail: e.air_date ? dayText(e.air_date) : ''
										}))
									}))
							: []}
					/>
				{/if}
			{:else if pending.kind === 'music' && !rel}
				<label class="field">
					{tx.download}
					<select bind:value={artistMode}>
						{#each ARTIST_MODES as [v, l] (v)}<option value={v}>{l}</option>{/each}
					</select>
				</label>
				<fieldset class="kinds">
					<legend class="small">{tx.which_kinds}</legend>
					{#each KINDS as [v, l] (v)}
						<label class="inline check small"><input type="checkbox" value={v} bind:group={albumKinds} /> {l}</label>
					{/each}
				</fieldset>
			{:else if pending.kind !== 'music'}
				<label class="field">
					{tx.start_searching}
					<select bind:value={availability}>
						{#each AVAIL as [v, l] (v)}<option value={v}>{l}</option>{/each}
					</select>
				</label>
			{/if}
			</div>
			</details>

			<label class="field">
				{tx.library_folder}
				<span class="folder-row">
					<input bind:value={folder} list="folder-choices" spellcheck="false" autocomplete="off" />
					<FolderTest path={folder.trim() || (defaultFolder(pending.kind)?.path ?? '')} />
				</span>
				<datalist id="folder-choices">
					{#each foldersFor(pending.kind) as d (d.id)}<option value={d.path}>{d.name}</option>{/each}
				</datalist>
				<span class="muted small">
					{#if !folder.trim() || folder.trim() === defaultFolder(pending.kind)?.path}
						{tx.the_folder_from_settings_it_follows(defaultFolder(pending.kind)?.name ?? '')}
					{:else if foldersFor(pending.kind).some((d) => d.path === folder.trim())}
						{tx.one_of_your_library_folders}
					{:else}
						{tx.a_new_folder_it_s_created}
					{/if}
				</span>
			</label>

			{#if own && own.suggested !== null}
				<fieldset class="own">
					<legend>{kindOf(pending.kind).folder}</legend>
					{#if own.own}
						{@const it = own.own}
						<div class="notice warn stack">
							<span><strong>{it.name}</strong> {tx.looks_like_the_own_folder_not(kindOf(pending.kind).possessive, found(pending.kind, it))}</span>
							<button type="button" onclick={() => (folder = it.library_folder)}>{tx.use_as_the_library_folder(it.library_folder)}</button>
						</div>
					{/if}
					{#each own.choices as ch (ch.name)}
						<label class="check">
							<input type="radio" name="own" value="use:{ch.name}" bind:group={ownPick} />
							<span>{tx.use_existing} <strong>{ch.name}</strong> <span class="muted small">{tx.found(found(pending.kind, ch))}</span></span>
						</label>
					{/each}
					<label class="check">
						<input type="radio" name="own" value="new" bind:group={ownPick} />
						<span>{own.choices.length ? tx.new_folder_colon : ''}<strong>{own.suggested}</strong> <span class="muted small">{tx.created_when_the_first_file_arrives}</span></span>
					</label>
					<label class="check">
						<input type="radio" name="own" value="other" bind:group={ownPick} />
						<span class="grow-row">{tx.other}
							<input class="grow" bind:value={ownOther} onfocus={() => (ownPick = 'other')} placeholder={tx.a_folder_name_in_there} spellcheck="false" aria-label={tx.other_folder_name} /></span>
					</label>
					<span class="muted small">{tx.new_files_go_into_this_folder}</span>
				</fieldset>
			{/if}

			{#if rel || !(pending.kind !== 'movie' && (isMusic ? artistMode : monitorMode) === 'none')}
				<label class="inline check">
					<input type="checkbox" bind:checked={searchNow} /> {tx.search_for_it_straight_away}
				</label>
			{/if}
			<KeepField kind={pending.kind} bind:value={keepFor} />
			</div>
			<p class="muted small hint">
				{#if pending.kind === 'series' && monitorMode === 'choose' && epsPicked === 0 && showEps.length}
					<span class="warn-text">{tx.tick_an_episode}</span>
				{:else if pending.kind === 'series' && monitorMode === 'choose' && showEps.length && epsPicked === showEps.length}
					{tx.every_episode_and_new_ones}
				{:else if pending.kind === 'series' && monitorMode === 'choose'}
					{tx.only_the_episodes_ticked}
				{:else if pending.kind === 'series' && monitorMode === 'future'}
					{tx.episodes_that_have_already_aired_aren}
				{:else if rel}
					{tx.you_can_change_this_later_on(rel.pick?.artist ?? rel.artist)}
				{:else if pending.kind === 'music' && artistMode === 'future'}
					{tx.albums_already_out_aren_t_downloaded}
				{:else if pending.kind === 'movie'}
					{tx.any_quality_also_accepts_releases_that}
				{:else}
					{tx.you_can_change_this_later_on_2}
				{/if}
			</p>

			<!-- related: at the bottom, before Cancel and Add -->
			{#if pending.kind !== 'music'}
				<Related kind={pending.kind} tmdbId={pending.r.tmdb_id} statusOf={statusHere} {inServer} serverApp={server.app} onpick={pickRelated} />
			{:else if !pending.release && pending.a.name}
				<Related kind="music" artist={pending.a.name} artistMbid={pending.a.mbid} statusOf={statusHere} onpick={pickRelated} />
			{/if}
			{#if error}<p class="notice error">{error.message}</p>{/if}
			<div class="row foot">
				{#if !rel}<span class="muted small confirm-note">{tx.nothing_is_added_or_downloaded_until(kindOf(pending.kind).label)}</span>{/if}
				<button type="button" onclick={close}>{adding !== null || addingArtist !== null ? tx.close : tx.cancel}</button>
				<button
					class="primary"
					disabled={adding !== null || addingArtist !== null || !profile || (isMusic && !rel && albumKinds.length === 0) || (!!rel && !!rel.missing) || (!!rel && pickShape(rel) === 'none') || (pending.kind === 'series' && monitorMode === 'choose' && showEps.length > 0 && epsPicked === 0)}
				>
					{#if adding !== null || addingArtist !== null}
						{tx.adding_ellipsis}
					{:else}
						{tx.add_4}
					{/if}
				</button>
			</div>
		</form>
	{/if}
</dialog>
<VersionDialog ask={versionAsk} onclose={() => (versionAsk = null)} />
<TrailerViewer bind:trailers={playing} />
<Slides {slides} bind:at={viewing} />
{/snippet}

{#if embedded}
	{@render addDialog()}
{:else}
<main>
	{#if artistId}
		<!-- a musician's page (from a band's members): their header and music -->
		{#key artistId}
			<ExploreRows kind="music" artist={artistId} statusOf={statusHere} onpick={pickTitle} onunavailable={() => {}} />
		{/key}
	{:else if personId}
		<!-- someone's page (from a cast): their header and rows; a card opens Add's dialog -->
		{#key personId}
			<ExploreRows
				kind="movie"
				person={personId}
				statusOf={statusHere}
				serverApp={server.app}
				inServer={(id, k) => inServer(k ?? 'movie', id)}
				onpick={pickTitle}
				onunavailable={() => {}}
			/>
		{/key}
	{:else}
	<h1>{tx.nav_add}</h1>
	{#if all && seeAll}
		<!-- one type's whole search, opened in place: back to all of them -->
		<nav class="see-bar">
			<button type="button" class="link back" onclick={() => (page.state.seeAll ? history.back() : closeGroup())}>‹ {tx.all_results_for(all.q)}</button>
			<h2 class="group">{pluginKinds.find((p) => p.id === seeAll)?.name ?? kindOf(seeAll as CoreKind).tab}</h2>
		</nav>
	{/if}
	{#if !all}
	<div class="tabs" role="tablist">
		{#each CORE_KINDS as { key: k, tab: label } (k)}
			<button
				role="tab"
				aria-selected={!pluginKind && kind === k}
				class:active={!pluginKind && kind === k}
				onclick={() => {
					plugin = null;
					kind = k;
					results = null;
					persons = [];
					artists = null;
					searched = '';
					seq++; // a search still on its way is for the other kind
					busy = false;
					forgetFound();
					remember();
				}}>{label}</button
			>
		{/each}
		{#each pluginKinds as pk (pk.id)}
			<button role="tab" aria-selected={plugin === pk.id} class:active={plugin === pk.id} onclick={() => ((plugin = pk.id), (searched = ''), remember())}>{pk.name}</button>
		{/each}
	</div>
	{/if}
	{#if pluginKind && (!all || seeAll)}
		<PluginKindAdd kind={pluginKind} nobox start={startSearch} again={pluginStart} onsearched={pluginSearched} />
	{:else}
	{#if kind === 'music' && seeAll === 'music'}
		<p class="muted small hint">{tx.a_song_or_an_album_downloads}</p>
	{/if}

	{#if error}
		<div class="notice error">
			{error.message}
			{#if error.slug === 'metadata-not-configured'}
				{tx.get_a_free_key_at}
				<a href={localUrl('https://www.themoviedb.org/settings/api')} target="_blank" rel="noreferrer"
					>{tx.themoviedb_org_settings_api}</a
				>{tx.then} <a href="/settings/metadata#tmdb">{tx.paste_it_in_settings}</a>.
			{/if}
		</div>
	{/if}

	{#snippet titleCard(r: S['TitleSummary'])}
				{@const mine = owned.get(`${r.kind}:${r.tmdb_id}`)}
				{@const open = () => ask({ kind: r.kind === 'series' ? 'series' : 'movie', r })}
				<ResultCard
					poster={local(r)?.poster_url || r.poster_url}
					name={local(r)?.name || r.name}
					year={r.year}
					released={r.released}
					dateText={r.kind === 'movie' ? movieWhen(r.tmdb_id) : null}
					rating={r.rating}
					original={r.original_name}
					status={mine ? status(mine) : inServer(r.kind, r.tmdb_id) ? { label: tx.in_app(server.app), tone: 'inplex' } : null}
					overview={local(r)?.overview || r.overview}
					link={[localUrl(`https://www.themoviedb.org/${r.kind === 'movie' ? 'movie' : 'tv'}/${r.tmdb_id}`), 'TMDB']}
					href={mine ? `/title/${mine}` : null}
					onopen={() => pickIf(adding === null && !!profile, open)}
					busy={!mine && (adding !== null || !profile)}
					chosen={pending !== null && pending.kind !== 'music' && pending.r.tmdb_id === r.tmdb_id}
					label={mine ? tx.card_open_title(local(r)?.name || r.name, status(mine).label.replace('✓ ', '')) : tx.add_name_year(local(r)?.name || r.name, r.year)}
					ready={mine || inServer(r.kind, r.tmdb_id) ? null : videoMark(r.kind, r.tmdb_id)}
					watch={mine || inServer(r.kind, r.tmdb_id) ? null : { kind: r.kind, tmdbId: r.tmdb_id }}
				/>
	{/snippet}
	{#snippet aboutRow()}
		{#if aboutItems.length && subject}
			<h2 class="group">{tx.about_subject(searched)} <span class="subjects small muted">{subject.subjects.join(' · ')}</span></h2>
			<div data-poster-grid class="results">
				{#each aboutItems as r (r.tmdb_id)}
					{@render titleCard(r)}
				{/each}
			</div>
		{/if}
	{/snippet}
	{#snippet aboutAlbumRow()}
		{#if aboutRecords.length && aboutAlbums}
			<h2 class="group">{tx.about_subject(searched)} <span class="subjects small muted">{aboutAlbums.subjects.join(' · ')}</span></h2>
			<div data-poster-grid class="results">
				{#each aboutRecords as rc (rc.mbid)}
					{@const open = () =>
						askRelease({ what: 'album', name: rc.title, artist: rc.artist, cover: rc.cover, find: { title: rc.title, artist: rc.artist } })}
					<ResultCard
						poster={rc.cover}
						square
						name={rc.title}
						detail={rc.artist}
						year={rc.year}
						onopen={() => pickIf(addingArtist === null && !!profile, open)}
						busy={addingArtist !== null || !profile}
						chosen={pending?.kind === 'music' && pending.release?.what === 'album' && pending.release.name === rc.title && pending.release.artist === rc.artist}
						label={tx.add_the_album_by(rc.title, rc.artist)}
						status={albumStatus(artistIdOf(rc.artist), rc.title)}
						ready={albumStatus(artistIdOf(rc.artist), rc.title) ? null : albumMark(rc.artist, rc.title)}
						watch={albumStatus(artistIdOf(rc.artist), rc.title) ? null : { kind: 'music', artist: rc.artist, album: rc.title }}
					/>
				{/each}
			</div>
		{/if}
	{/snippet}
	{#snippet episodeRow(list: S['EpisodeHitOut'][] = kind === 'series' ? episodes : [], heading = true)}
		{#if list.length}
			<!-- episodes by their name: each adds its show for just it (its page, when it's here) -->
			{#if heading}<h2 class="group">{tx.episodes_found}</h2>{/if}
			<div data-poster-grid class="results episodes">
				{#each list as e (e.wikidata)}
					{@const show = local(e.show)?.name || e.show.name}
					{@const mine = owned.get(`series:${e.show.tmdb_id}`)}
					{@const code = `S${String(e.season).padStart(2, '0')}E${String(e.episode).padStart(2, '0')}`}
					<ResultCard
						poster={local(e.show)?.poster_url || e.show.poster_url}
						compact
						name={e.name}
						detail={`${show} · ${tx.episode_code(e.season, e.episode)}`}
						status={mine ? status(mine) : inServer('series', e.show.tmdb_id) ? { label: tx.in_app(server.app), tone: 'inplex' } : null}
						href={mine ? `/title/${mine}` : null}
						onopen={() => pickIf(adding === null && !!profile, () => ask({ kind: 'series', r: e.show, episode: code, picked: true }))}
						busy={!mine && (adding !== null || !profile)}
						chosen={pending !== null && pending.kind === 'series' && pending.r.tmdb_id === e.show.tmdb_id && pending.episode === code}
						label={mine ? tx.card_open_title(show, status(mine).label.replace('✓ ', '')) : tx.add_episode_of(e.name, show)}
					/>
				{/each}
			</div>
		{/if}
	{/snippet}
	{#snippet songGroup(list: S['SongHit'][] = songs, inner: false | 'sub' | 'bare' = false)}
		{#if list.length}
			{#if inner === 'sub'}<h3 class="inner">{tx.songs}</h3>{:else if !inner}<h2 class="group">{tx.songs}</h2>{/if}
			<div data-poster-grid class="results">
				{#each list as sg, i (`${sg.artist}|${sg.title}|${i}`)}
					{@const open = () =>
						askRelease({ what: 'song', name: sg.title, artist: sg.artist, cover: sg.cover, find: { title: sg.title, artist: sg.artist, ...(sg.isrc ? { isrc: sg.isrc } : {}) } })}
					<ResultCard
						poster={sg.cover}
						square
						compact
						name={sg.title}
						detail={sg.artist}
						stat={minutes(sg.seconds)}
						onopen={() => pickIf(addingArtist === null && !!profile, open)}
						busy={addingArtist !== null || !profile}
						chosen={pending?.kind === 'music' && pending.release?.what === 'song' && pending.release.name === sg.title && pending.release.artist === sg.artist}
						label={tx.add_the_song_by(sg.title, sg.artist)}
					/>
				{/each}
			</div>
		{/if}
	{/snippet}
	{#snippet albumGroup(list: S['RecordHit'][] = records, inner: false | 'sub' | 'bare' = false)}
		{#if list.length}
			{#if inner === 'sub'}<h3 class="inner">{tx.albums}</h3>{:else if !inner}<h2 class="group">{tx.albums}</h2>{/if}
			<div data-poster-grid class="results">
				{#each list as rc, i (`${rc.artist}|${rc.title}|${i}`)}
					{@const open = () =>
						askRelease({ what: 'album', name: rc.title, artist: rc.artist, cover: rc.cover, find: { title: rc.title, artist: rc.artist } })}
					<ResultCard
						poster={rc.cover}
						square
						name={rc.title}
						detail={rc.artist}
						stat={[KIND_WORD[rc.kind === 'compile' ? 'compilation' : rc.kind] ?? tx.kw_album, rc.tracks ? tx.n_tracks(rc.tracks) : ''].filter(Boolean).join(' · ').replace(/^./, (c) => c.toUpperCase())}
						onopen={() => pickIf(addingArtist === null && !!profile, open)}
						busy={addingArtist !== null || !profile}
						chosen={pending?.kind === 'music' && pending.release?.what === 'album' && pending.release.name === rc.title && pending.release.artist === rc.artist}
						label={tx.add_the_album_by(rc.title, rc.artist)}
						status={albumStatus(artistIdOf(rc.artist), rc.title)}
						ready={albumStatus(artistIdOf(rc.artist), rc.title) ? null : albumMark(rc.artist, rc.title)}
						watch={albumStatus(artistIdOf(rc.artist), rc.title) ? null : { kind: 'music', artist: rc.artist, album: rc.title }}
					/>
				{/each}
			</div>
		{/if}
	{/snippet}
	{#snippet artistGroup(list: S['ArtistFound'][] = artists ?? [], inner: false | 'sub' | 'bare' = false)}
		{#if list.length}
			{#if inner === 'sub'}<h3 class="inner">{tx.artists}</h3>{:else if !inner}<h2 class="group">{tx.artists}</h2>{/if}
			<div data-poster-grid class="results">
				{#each list as a (a.mbid)}
					{@const open = () => (a.in_library ? goto(`/title/${a.in_library}`) : ask({ kind: 'music', a }))}
					{@const ready = !!a.in_library || (addingArtist === null && !!profile)}
					<!-- the whole card opens it (its page when it's here); its MusicBrainz page is a
					     link beside the name, as TMDB's is on movies and shows -->
					<div
						role="button"
						tabindex="0"
						class="card result pick"
						class:busy={!a.in_library && (addingArtist !== null || !profile)}
						class:chosen={pending?.kind === 'music' && !pending.release && pending.a.mbid === a.mbid}
						aria-label={a.in_library ? tx.card_open_title(a.name, status(a.in_library).label.replace('✓ ', '')) : tx.card_add(a.name)}
						onclick={() => pickIf(ready, open)}
						onkeydown={(e: KeyboardEvent) => pickKey(e, ready, open)}
					>
						<!-- their initial until their photo has loaded (or for good: none, or it won't) -->
						<div class="avatar" aria-hidden="true">
							{a.name.slice(0, 1)}
							{#if artistPhoto(a.mbid)}<img use:loads src={artistPhoto(a.mbid)} alt="" loading="lazy" />{/if}
						</div>
						<div class="body">
							<div class="spread">
								<span class="a-title">
									<strong>{a.name}</strong>
									<a class="away small" href="https://musicbrainz.org/artist/{a.mbid}" target="_blank" rel="noreferrer" title={tx.on_musicbrainz(a.name)} onclick={(e) => e.stopPropagation()} onkeydown={(e) => e.stopPropagation()}>{tx.musicbrainz}</a>
								</span>
								{#if a.in_library}{@const st = status(a.in_library)}<span class="owned small"><StatusMark tone={st.tone} label={st.label} detail={st.detail} icon /></span>
								{:else if artistMark(a.name, a.mbid)}{@const m = artistMark(a.name, a.mbid)!}<span class="owned small"><StatusMark tone="ready" label={tx.ready_downloadable} detail={readyDetail(m)} icon /></span>{/if}
							</div>
							<div class="muted small">
								{[a.type, a.country, a.begin_year ? tx.since_year(a.begin_year) : null]
									.filter(Boolean)
									.join(' · ')}
							</div>
							{#if a.disambiguation}<p class="muted small overview">{a.disambiguation}</p>{/if}
						</div>
					</div>
				{/each}
			</div>
		{/if}
	{/snippet}

	{#snippet groupHead(label: string, k: string | null, n: number, shown: number)}
		<div class="group-head">
			<h2 class="group">{label}</h2>
			{#if k && n > shown}<button type="button" class="link see-all" onclick={() => openGroup(k)}>{tx.see_all_n(n)} ›</button>{/if}
		</div>
	{/snippet}
	{#if all && !seeAll}
		<!-- everything found, grouped: what's here already first, then each type's new ones,
		     then people; each fills in as it's answered -->
		{@const a = all}
		<div class="everything-found">
			{#if !tmdbKey}
				<!-- (no TMDB key: where its movies and shows come from, with the search's results) -->
				<p class="muted small hint key-hint">
					{tx.no_key_needed_not_finding_it(tx.movies_from_wikidata)} <a href="/settings/metadata#tmdb">{tx.add_a_tmdb_key}</a> {tx.optional}
				</p>
			{/if}
			{#if inLibrary.length}
				{@const shown = libraryOpen ? inLibrary : inLibrary.slice(0, GROUP_SHOWN)}
				<section aria-label={tx.in_your_library}>
					<div class="group-head">
						<h2 class="group">{tx.in_your_library}</h2>
						{#if inLibrary.length > GROUP_SHOWN && !libraryOpen}<button type="button" class="link see-all" onclick={() => (libraryOpen = true)}>{tx.see_all_n(inLibrary.length)} ›</button>{/if}
					</div>
					<div data-poster-grid class="results">
						{#each shown as t (t.id)}
							{@const st = status(t.id)}
							<ResultCard
								poster={t.picture_copy || t.poster_url || (t.kind === 'music' && t.mbid ? artistPhoto(t.mbid) : null)}
								square={t.kind === 'music'}
								name={t.name}
								year={t.year}
								detail={pluginKinds.find((p) => p.id === t.kind)?.name ?? (t.kind === 'movie' || t.kind === 'series' || t.kind === 'music' ? kindOf(t.kind).tab : null)}
								status={st}
								overview={t.overview}
								href={`/title/${t.id}`}
								label={tx.card_open_title(t.name, st.label.replace('✓ ', ''))}
							/>
						{/each}
					</div>
				</section>
			{/if}
			{#each placed ? groupOrder : [] as g (g)}
				{#if g === 'movie' || g === 'series'}
					{@const list = g === 'movie' ? newMovies : newShows}
					{@const shown = list.slice(0, GROUP_SHOWN)}
					<section aria-label={kindOf(g).tab}>
						{@render groupHead(kindOf(g).tab, g, a[g]?.length ?? 0, shown.length)}
						<div data-poster-grid class="results">
							{#each shown as r (r.tmdb_id)}{@render titleCard(r)}{/each}
						</div>
					</section>
				{:else if g === 'music' && musicNow}
					<!-- one short list: the best artist, album and song, the best answer first (its
					     artists answering after it's shown: below, nothing above moved) -->
					{@const f = { first: artistsLate ? (a.music?.first ?? 'songs') : musicNow.first }}
					{@const ar = newArtists.slice(0, 1)}
					{@const al = musicAlbums.slice(0, 1)}
					{@const sg = musicSongs.slice(0, 1)}
					<section aria-label={kindOf('music').tab} class="one-list">
						{@render groupHead(kindOf('music').tab, 'music', musicCount, ar.length + al.length + sg.length)}
						{#if f.first === 'artists'}
							{@render artistGroup(ar, 'bare')}{@render albumGroup(al, 'bare')}{@render songGroup(sg, 'bare')}
						{:else if f.first === 'albums'}
							{@render albumGroup(al, 'bare')}{@render songGroup(sg, 'bare')}{@render artistGroup(ar, 'bare')}
						{:else}
							{@render songGroup(sg, 'bare')}{@render albumGroup(al, 'bare')}{@render artistGroup(ar, 'bare')}
						{/if}
						{#if a.musicArtists === null}<p class="muted small still">{tx.still_searching(tx.artists.toLowerCase())}</p>{/if}
					</section>
				{:else if g === 'episodes'}
					{@const shown = foundEpisodes.slice(0, GROUP_SHOWN)}
					<section aria-label={tx.episodes_found}>
						{@render groupHead(tx.episodes_found, 'series', foundEpisodes.length, shown.length)}
						{@render episodeRow(shown, false)}
					</section>
				{:else if g === 'about'}
					{@const shown = aboutFound.slice(0, GROUP_SHOWN)}
					<section aria-label={tx.about_subject(a.q)}>
						<div class="group-head">
							<h2 class="group">{tx.about_subject(a.q)} <span class="subjects small muted">{aboutSubjects.join(' · ')}</span></h2>
						</div>
						<div data-poster-grid class="results">
							{#each shown as r (`${r.kind}:${r.tmdb_id}`)}{@render titleCard(r)}{/each}
						</div>
					</section>
				{:else}
					{@const pk = pluginKinds.find((k) => k.id === g)}
					{@const hits = pluginHits(g)}
					{#if pk && hits.length}
						{@const shown = hits.slice(0, GROUP_SHOWN)}
						<section aria-label={pk.name}>
							{@render groupHead(pk.name, pk.id, a.plugins[pk.id]?.length ?? 0, shown.length)}
							<div data-poster-grid class="results">
								{#each shown as h (h.ref)}
									<ResultCard
										poster={h.poster_url}
										name={h.name}
										year={h.year}
										detail={[h.byline, ...(h.facts ?? [])].filter(Boolean).join(' · ') || null}
										overview={h.overview}
										onopen={() => pickIf(true, () => (pluginPick = { kind: pk, hit: h }))}
										label={tx.add(h.name)}
									/>
								{/each}
							</div>
						</section>
					{/if}
				{/if}
			{/each}
			{#if foundPeople.length}
				<section aria-label={tx.people_found}>
					{@render groupHead(tx.people_found, null, 0, 0)}
					<CastList cast={foundPeople.map((p) => ({ name: p.name, photo_url: p.photo_url, tmdb_id: p.tmdb_id, character: personRole(p) }))} />
				</section>
			{/if}
			{#if !placed && allBusy}
				<p class="muted searching">{tx.searching_ellipsis}</p>
			{:else if stillOut.length}
				<!-- (what's still being searched: its group comes here, below what's shown) -->
				<p class="muted small still">{tx.still_searching(stillOut.join(', '))}</p>
			{:else if foundNothing}
				<p class="empty">{tx.nothing_found_for(a.q)}</p>
			{/if}
			{#if !allBusy}
				<!-- every type's whole search, whatever the groups show (a show's episodes by
				     their name, what's about a subject, the indexers): one click away -->
				<p class="by-type small">
					<span class="muted">{tx.one_type}</span>
					{#each [['movie', kindOf('movie').tab, a.movie?.length ?? 0], ['series', kindOf('series').tab, a.series?.length ?? 0], ['music', kindOf('music').tab, musicCount], ...pluginKinds.map((k) => [k.id, k.name, a.plugins[k.id]?.length ?? 0])] as [k, name, n] (k)}
						<button type="button" class="link" onclick={() => openGroup(String(k))}>{tx.kind_count(name, n)}</button>
					{/each}
				</p>
			{/if}
		</div>
		{#if pluginPick}
			{@const pp = pluginPick}
			<PluginKindAdd
				kind={pp.kind}
				embedded={{
					open: pp.hit,
					onclose: () => (pluginPick = null),
					onadded: (id) => {
						pluginPick = null;
						if (id) void goto(`/title/${id}`);
					}
				}}
			/>
		{/if}
	{:else}
	{#if artists !== null}
		{#if !artists.length && !songs.length && !records.length}
			{#if !aboutRecords.length}<p class="empty">{tx.nothing_found_for(searched)}</p>{/if}
			{@render aboutAlbumRow()}
			{#if !fromIndexers && !finding}
				<p class="find"><button type="button" onclick={() => findIndexers(searched)}>{tx.search_the_indexers_for(searched)}</button></p>
			{/if}
		{:else}
			{#if musicProblem}<p class="muted small">{tx.search_again_to_try_again(musicProblem)}</p>{/if}
			<!-- the group that answers the search best first: "Blur" the band, "Song 2" the song -->
			{#if musicFirst === 'artists'}
				{@render artistGroup()}{@render albumGroup()}{@render songGroup()}
			{:else if musicFirst === 'albums'}
				{@render albumGroup()}{@render songGroup()}{@render artistGroup()}
			{:else}
				{@render songGroup()}{@render albumGroup()}{@render artistGroup()}
			{/if}
			{@render aboutAlbumRow()}
		{/if}
	{/if}

	{#if results === null && artists === null && busy && topSearch.q.trim()}
		<p class="muted searching">{tx.searching_ellipsis}</p>
	{:else if results === null && artists === null}
		<!-- before a search: what's popular, what's downloaded most (your collections to
		     complete right after "In your library"); a card opens the same dialog -->
		{#snippet collections()}<CollectionsRow {kind} onpick={pickMissing} />{/snippet}
		<Trending
			afterLibrary={collections}
			{kind}
			plural={info.plural}
			statusOf={statusHere}
			serverApp={server.app}
			inServer={(id) => inServer(kind, id)}
			library={libraryOf(kind)}
			onpick={pickTitle}
			onsearch={(text) => {
				rememberSearch(EVERY, text);
				searchTop(text); // (the box above searches it: everything)
			}}
			ondownload={(p) => (otherPick = p)}
		/>
	{/if}

	{#if results !== null && persons.length && !seeAll}
		<h2 class="group">{tx.people_found}</h2>
		<CastList cast={persons.map((p) => ({ name: p.name, photo_url: p.photo_url, tmdb_id: p.tmdb_id, character: personRole(p) }))} />
		<h2 class="group">{info.tab}</h2>
	{/if}
	{#if results !== null}
		{#if results.length === 0}
			<!-- (an episode by that name found: that's the answer, not "no shows") -->
			{#if !(kind === 'series' && episodes.length) && !aboutItems.length}<p class="empty">{tx.no_found_for(info.plural, searched)}</p>{/if}
			{@render aboutRow()}
			{@render episodeRow()}
			{#if !fromIndexers && !finding}
				<p class="find"><button type="button" onclick={() => findIndexers(searched)}>{tx.search_the_indexers_for(searched)}</button></p>
			{/if}
		{:else}
			<div data-poster-grid class="results">
				{#each results as r (r.tmdb_id)}
					{@render titleCard(r)}
				{/each}
			</div>
			{@render episodeRow()}
			{@render aboutRow()}
			{#if !fromIndexers && !finding}
				<p class="find small muted">{tx.not_what_youre_looking_for} <button type="button" class="link small" onclick={() => findIndexers(searched)}>{tx.search_the_indexers}</button></p>
			{/if}
		{/if}
	{/if}
	{#if artists !== null && !fromIndexers && !finding}
		<p class="find small muted">{tx.not_what_youre_looking_for} <button type="button" class="link small" onclick={() => findIndexers(searched)}>{tx.search_the_indexers}</button></p>
	{/if}
	{#if finding || fromIndexers || findError}
		<section class="found" aria-labelledby="found-title">
			<h2 class="group" id="found-title">{tx.from_your_indexers}</h2>
			{#if finding}
				<p class="muted small">{tx.searching_the_indexers}</p>
			{:else if findError}
				<p class="notice error small">{findError}</p>
			{:else if fromIndexers}
				{#if fromIndexers.failures.length}
					<p class="muted small">{tx.indexers_didnt_answer(fromIndexers.failures.map((f) => f.indexer).join(', '))}</p>
				{/if}
				{#if !fromIndexers.items.length}
					<p class="empty">{tx.nothing_on_your_indexers_for(searched)}</p>
				{:else}
					<div data-poster-grid class="results">
						{#each fromIndexers.items as i (i.key)}
							{@const titled = !!(i.summary || i.artist)}
							{@const mine = i.title_id}
							{@const name = (i.summary && local(i.summary)?.name) || i.name}
							<ResultCard
								poster={(i.summary && local(i.summary)?.poster_url) || i.poster_url}
								{name}
								year={i.year}
								released={i.summary?.released}
								dateText={i.summary?.kind === 'movie' ? movieWhen(i.summary.tmdb_id) : null}
								rating={i.summary?.rating}
								detail={i.album ? i.album.name : i.detail}
								status={mine ? status(mine) : titled ? null : { label: tx.not_identified_download_only, tone: 'other' }}
								stat={people(i)}
								overview={(i.summary && local(i.summary)?.overview) || i.summary?.overview || ''}
								href={mine ? `/title/${mine}` : null}
								onopen={() =>
									titled
										? pickIf(adding === null && !!profile, () => pickTitle({ ...i, episode: /^S\d+E\d+$/.test(i.detail ?? '') ? i.detail : null }))
										: (otherPick = { name: i.name, load: async () => ({ folder: fromIndexers?.folder ?? null, releases: i.offered }) })}
								action={{ label: titled ? tx.not_this : i.guesses?.[0] ? tx.maybe_title(i.guesses[0].name, i.guesses[0].year) : tx.choose_the_title, run: () => (choosing = { kind: i.kind, key: i.key, name: titled ? i.search : i.name, search: i.search, matched: titled, guesses: titled ? [] : i.guesses }) }}
								label={mine ? tx.card_open_title(name, status(mine).label.replace('✓ ', '')) : titled ? tx.card_add(name) : tx.card_download(i.name)}
							/>
						{/each}
					</div>
				{/if}
			{/if}
		</section>
	{/if}
	{/if}
	<OtherDownload pick={otherPick} onclose={() => (otherPick = null)} />
	<ChooseTitle pick={choosing} onclose={() => (choosing = null)} onchosen={() => findIndexers(searched)} />
	{@render addDialog()}
	{/if}
	{/if}
	{#if personId || artistId}{@render addDialog()}{/if}
</main>
{/if}

<style>
	.also {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.35rem 0.5rem;
		margin-top: -0.35rem; /* close under Quality, which it adds to */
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
	/* Trailer, the source's page, what's there already: one row under the words */
	.links {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.4rem 0.9rem;
		margin-top: 0.35rem;
	}
	.links .have-badge,
	.have-badge.in-line {
		margin-top: 0;
	}
	/* the choices, set apart from what it is */
	.settings {
		border-top: 1px solid var(--border);
		padding-top: 1rem;
		gap: 0.9rem;
	}
	.folder-row {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem;
	}
	.folder-row input {
		flex: 1;
		min-width: min(16rem, 100%);
	}
	.foot {
		align-items: center;
		justify-content: flex-end;
		border-top: 1px solid var(--border);
		padding-top: 0.9rem;
	}
	.confirm-note {
		margin-right: auto;
		flex: 1 1 14rem;
	}
	/* phones: the note above, the buttons together under it */
	@media (max-width: 480px) {
		.confirm-note {
			flex-basis: 100%;
		}
	}
	.cast-row {
		display: grid;
		gap: 0.3rem;
		min-width: 0;
	}
	.shots {
		display: grid;
		grid-template-columns: repeat(4, 1fr);
		gap: 0.4rem;
	}
	.shot {
		padding: 0;
		border: 0;
		background: var(--surface-2); /* (until its picture has loaded) */
		cursor: zoom-in;
		border-radius: 6px;
		overflow: hidden;
		display: block;
	}
	.shot:hover img,
	.shot:focus-visible img {
		filter: brightness(1.12);
	}
	.shots img {
		display: block;
		width: 100%;
		aspect-ratio: 16 / 9;
		object-fit: cover;
		border-radius: 6px;
		background: var(--surface-2, rgb(128 128 128 / 0.15));
	}
	@media (max-width: 560px) {
		.shots {
			grid-template-columns: repeat(2, 1fr);
		}
	}
	/* a poster or cover that opens the slides: as it was, with a pointer */
	.enlarge {
		padding: 0;
		border: 0;
		background: none;
		cursor: zoom-in;
		border-radius: 6px;
		align-self: start;
	}
	.enlarge:disabled {
		cursor: default;
		opacity: 1;
	}
	/* the cover beside what it is and what it's about; phones: beside its name only, the
	   rest under both (a column beside the cover is too narrow there to read) */
	.head {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		column-gap: 1rem;
		align-items: start;
	}
	.head-cover {
		grid-column: 1;
		grid-row: 1 / span 8;
	}
	.head-text {
		display: contents;
	}
	.head-text > :global(*) {
		grid-column: 2;
		margin-bottom: 0.3rem;
	}
	/* no picture (an artist with no photo): the words take the whole width */
	.head:not(:has(.head-cover)) {
		column-gap: 0;
	}
	.head:not(:has(.head-cover)) .head-text > :global(*) {
		grid-column: 1 / -1;
	}
	@media (max-width: 480px) {
		.head {
			--add-cover: 64px;
		}
		.head-cover {
			grid-row: 1;
		}
		.head-text > :global(:not(h2)) {
			grid-column: 1 / -1;
		}
		.head h2 {
			align-self: center;
		}
	}
	.head h2 {
		margin: 0 0 0.25rem;
		font-size: 1.15rem;
	}
	.head p {
		margin: 0;
	}
	.field {
		display: grid;
		gap: 0.3rem;
	}
	.grow {
		flex: 1;
		min-width: 12rem;
	}
	.inline {
		display: flex;
		align-items: center;
		gap: 0.5rem;
	}
	.check {
		cursor: pointer;
	}
	.hint {
		margin: 0;
	}
	.own {
		display: grid;
		grid-template-columns: minmax(0, 1fr); /* (the Other box shrinks to fit a phone) */
		gap: 0.4rem;
		border: 0;
		padding: 0;
		margin: 0;
		min-width: 0; /* a fieldset is as wide as its content otherwise */
	}
	.own .notice button {
		white-space: normal;
		overflow-wrap: anywhere;
		text-align: left;
	}
	.own legend {
		padding: 0;
		margin-bottom: 0.3rem;
	}
	.own strong {
		overflow-wrap: anywhere;
	}
	.grow-row .grow {
		min-width: 0;
	}
	.grow-row {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		flex: 1;
		min-width: 0;
	}
	.searching {
		margin-top: 1rem;
	}
	.results {
		display: grid;
		gap: 0.75rem;
		margin-top: 1rem;
	}
	.result {
		display: flex;
		gap: 1rem;
		padding: 0.75rem;
		height: 100%;
		box-sizing: border-box;
	}
	.about {
		margin: 0;
		line-height: 1.5;
	}
	.verify {
		display: inline-block;
		margin-top: 0.2rem;
	}
	.a-title {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0.2rem 0.5rem;
		min-width: 0;
	}
	.a-title .away {
		color: var(--accent);
		text-decoration: none;
	}
	.a-title .away:hover,
	.a-title .away:focus-visible {
		text-decoration: underline;
	}
	/* Each result is the way in: the whole box opens the Add dialog (or, in the library,
	   its page). Highlighted in the theme's own accent. */
	.pick {
		color: inherit;
		text-decoration: none;
		cursor: pointer;
		transition:
			border-color 0.12s,
			background-color 0.12s,
			box-shadow 0.12s;
	}
	.pick:hover,
	.pick:focus-visible {
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 9%, var(--surface));
		box-shadow: 0 0 0 1px var(--accent);
	}
	.pick:focus-visible {
		outline: none;
	}
	.pick.busy {
		cursor: progress;
	}
	.pick.busy:hover {
		border-color: var(--border);
		background: var(--surface);
		box-shadow: var(--shadow);
	}
	/* the one being added stays highlighted behind its Add dialog (until it closes) */
	.pick.chosen,
	.pick.chosen:hover {
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 9%, var(--surface));
		box-shadow: 0 0 0 1px var(--accent);
	}
	.owned {
		flex: none;
		display: inline-flex;
	}
	/* (screenshots: see .shots and .stage) */
	img {
		width: 72px;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: 6px;
		background: var(--surface-2);
		flex: none;
	}
	.body {
		flex: 1;
		min-width: 0;
	}
	/* the subjects a search's "About …" row found, beside its heading */
	h2.group .subjects {
		font-weight: normal;
		margin-left: 0.4rem;
		overflow-wrap: anywhere;
	}
	h2.group {
		margin: 1.4rem 0 -0.4rem;
		font-size: 0.95rem;
		color: var(--muted);
	}
	.avatar {
		position: relative;
		width: 56px;
		height: 56px;
		border-radius: 50%;
		overflow: hidden;
		background: var(--surface-2);
		display: grid;
		place-items: center;
		font-size: 1.4rem;
		font-weight: 600;
		flex: none;
	}
	.avatar img {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.kinds {
		border: none;
		padding: 0;
		margin: 0;
		gap: 0.75rem;
	}
	.kinds legend {
		margin-right: 0.5rem;
	}
	.overview {
		margin: 0.35rem 0 0;
		display: -webkit-box;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	.change summary {
		cursor: pointer;
		margin-bottom: 0.5rem;
	}
	.change[open] {
		display: grid;
		gap: 0.75rem;
	}
	.change-body {
		display: grid;
		gap: 0.75rem;
	}
	.have-badge {
		display: inline-block;
		margin-top: 0.4rem;
		justify-self: start;
		width: fit-content;
		padding: 0.1rem 0.55rem;
		border-radius: 999px;
		border: 1px solid currentColor;
		color: var(--accent);
	}
	/* (no TMDB key: where the search's movies and shows come from) */
	.key-hint {
		margin: 0 0 0.5rem;
	}
	/* a group's heading, its "See all" at the end of the line */
	.group-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 0.5rem 1rem;
		flex-wrap: wrap;
		margin: 1.6rem 0 -0.4rem;
	}
	.group-head h2.group {
		margin: 0;
		font-size: 1.05rem;
		color: var(--text);
	}
	.everything-found section:first-child .group-head {
		margin-top: 0.4rem;
	}
	.see-all {
		font-size: 0.9rem;
		white-space: nowrap;
	}
	/* (Music's best artist, album and song: one list under its heading) */
	.one-list .results {
		margin-top: 0.75rem;
	}
	/* (Music's parts under its heading: artists, albums, songs) */
	h3.inner {
		margin: 0.9rem 0 -0.4rem;
		font-size: 0.85rem;
		font-weight: 600;
		color: var(--muted);
	}
	/* one group opened in place: back to all of them, then its name */
	.see-bar {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 0.35rem;
		margin-bottom: 0.5rem;
	}
	p.still {
		margin: 1rem 0 0;
	}
	/* every type's whole search, one click each */
	.by-type {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0.3rem 0.9rem;
		margin: 1.6rem 0 0;
	}
	.see-bar .back {
		font-size: 0.9rem;
		overflow-wrap: anywhere;
		text-align: left;
	}
	.see-bar h2.group {
		margin: 0;
		font-size: 1.05rem;
		color: var(--text);
	}
</style>
