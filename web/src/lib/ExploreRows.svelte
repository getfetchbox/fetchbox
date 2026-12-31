<script lang="ts" module>
	// a genre's or mood's page as far as it was scrolled (its titles, pages read), per type
	// and tile: coming back to it (Back from a title's page) shows it again at once, at the
	// same place, without reading it all again
	const tileKept = new Map<string, { items: unknown[]; page: number; end: boolean }>();
	// each type's rows, a while: coming back shows them at once (so the page is as tall as it
	// was, and the browser can put you back where you were)
	const rowsKept = new Map<string, { raw: unknown; at: number }>();
	const ROWS_KEEP_MS = 10 * 60 * 1000;
	// a person's music (the same person in Music: their albums), kept as long, by their id
	const musicKept = new Map<number, { got: S['PersonMusicOut']; at: number }>();
	// where the rows were (how far down, each row's sideways scroll, the banner's title), per
	// type and history entry: back from a genre's or mood's page, or from a title's page, the
	// rows are as they were left (a fresh visit, a new entry: from the start)
	type Place = { y: number; left: Record<string, number>; at: number };
	const placeKept = new Map<string, Place>();
	// how far down a genre's or mood's page was (from its top), per type and tile
	const tileDown = new Map<string, number>();
</script>

<script lang="ts">
	import { loads } from './loads.ts';
	import type { Snippet } from 'svelte';
	import { afterNavigate, beforeNavigate, goto, pushState, replaceState } from '$app/navigation';
	import { page as nav } from '$app/state';
	// Titles to browse, like a streaming app (Add's and Explore's Popular), for every media
	// type: a banner of a few top titles, rows that scroll sideways, genre and mood tiles.
	// Movies and shows (/trending/explore): trending, more like what you added last, popular
	// on each streaming service, in cinemas, coming soon, top rated; with a mouse, resting on
	// a poster opens a preview that plays its trailer (muted). Music, books, comics
	// (/trending/shelves): the most listened albums and the charts, the books and manga
	// people read most; a preview says what it is. A tap or click opens Add's (Explore's)
	// dialog, or the title's page when it's in the library. None to show: onunavailable,
	// and Trending's list stays.
	import { ApiError, get, type S, type Title } from './api.ts';
	import { shownPoster } from '#lib/i18n/titles.svelte.ts';
	import { i18n, tx } from '#lib/i18n/index.svelte.ts';
	import { srv } from '#lib/i18n/serverText.ts';
	import { loadFound, local } from '#lib/i18n/found.svelte.ts';
	import Cover from './Cover.svelte';
	import StatusIcon, { type StatusTone } from './StatusIcon.svelte';
	import TrailerViewer, { youtubeId } from './TrailerViewer.svelte';
	import ReadyMark from './ReadyMark.svelte';
	import PersonHead from './PersonHead.svelte';
	import BandPeople from './BandPeople.svelte';
	import { albumMark, artistMark, checkReady, loadReady, readyDetail, readyWatch, videoMark, type Mark, type Target } from './ready.svelte.ts';
	import StatusMark from './StatusMark.svelte';
	import { albumStatus } from './albumStatus.svelte.ts';
	import type { Pick } from './Trending.svelte';
	import { tick, untrack } from 'svelte';
	import { moviePosterWhen, wantMovieDates } from './movieDates.svelte.ts';
	import { direction, type Direction } from './keys.svelte.ts';

	type Video = S['ExploreItem'];
	type Shelf = S['ShelfItem'];
	// one card, whatever the type: a movie or show (video), else music's or a plugin's
	// (music: a person's albums: each its own status, not their artist's)
	type Item = { key: string; video: Video | null; shelf: Shelf | null; music?: boolean };
	type RowAction = { label: string; href?: string; run?: () => void };
	type Row = { key: string; name: string; logo: string | null; items: Item[]; square?: boolean; action?: RowAction };
	type Tile = { key: string; name: string; picture: string | null; mood: string; genre: number | null; ref: string };
	type Data = { video: boolean; square: boolean; credit: string; hero: Item[]; rows: Row[]; genres: Tile[]; moods: Tile[]; genreNames: Map<number, string> };
	let {
		kind,
		person = undefined,
		artist = undefined,
		requesting = false,
		statusOf = () => undefined,
		inServer = () => false,
		serverApp = '',
		library = [],
		afterLibrary = undefined,
		onpick,
		onunavailable
	}: {
		kind: string;
		// someone's page (their TMDB id): their rows, movies and shows together
		person?: number;
		// a musician's page (their MusicBrainz id): their music (on TMDB too: their person page)
		artist?: string;
		requesting?: boolean;
		// a library title's status; null: not in the library now (removed since the rows were
		// read); undefined: the page can't tell (the rows' word stands)
		statusOf?: (titleId: string) => { label: string; tone: string } | null | undefined;
		inServer?: (tmdbId: number, kind?: string) => boolean;
		serverApp?: string;
		// what's in the library of this type, as the Library page shows it (its order): the
		// first row, "In your library" (Add's; none elsewhere)
		library?: Title[];
		// shown right after "In your library" (where it would be when there's none): Add's
		// Complete your collections
		afterLibrary?: Snippet;
		onpick: (p: Pick) => void;
		onunavailable: () => void;
	} = $props();
	const isVideo = $derived(kind === 'movie' || kind === 'series');

	// (a person's rows have movies and shows together: a show and a movie may share a number)
	const fromVideo = (i: Video): Item => ({ key: `${i.kind}:${i.tmdb_id}`, video: i, shelf: null });
	const fromShelf = (i: Shelf): Item => ({ key: i.key, video: null, shelf: i });
	// a library title, as a card like the rows' (its picture as the Library shows it): a
	// movie or show (its trailer), an artist (their best-known song), a plugin's title
	function fromTitle(t: Title): Item {
		const poster_url = shownPoster(t) ?? null;
		if ((t.kind === 'movie' || t.kind === 'series') && t.tmdb_id)
			return { key: `lib:${t.id}`, video: { kind: t.kind, tmdb_id: t.tmdb_id, name: t.name, overview: t.overview, poster_url, year: t.year, title_id: t.id, original_language: t.original_language ?? null, original_name: t.original_name ?? null }, shelf: null };
		const artist = t.kind === 'music' ? { mbid: t.mbid ?? '', name: t.name, sort_name: t.sort_name, type: null, country: null, disambiguation: '', begin_year: null, in_library: t.id } : null;
		return { key: `lib:${t.id}`, video: null, shelf: { key: `lib:${t.id}`, name: t.name, year: t.year, byline: '', overview: t.overview, poster_url, title_id: t.id, artist } };
	}
	const libraryRow = $derived(person ? [] : library.map(fromTitle));
	function videoRowName(r: S['ExploreRow'], source: string): string {
		switch (r.key) {
			case 'trending':
				return tx.explore_trending;
			case 'because':
				return r.watched ? tx.explore_because_watched(r.because) : tx.explore_because(r.because);
			case 'complete':
				return kind === 'movie' ? tx.explore_complete_movie : tx.explore_complete_series;
			case 'service':
				return source === 'open' ? tx.explore_new_on(r.service) : tx.explore_on(r.service);
			case 'popular_week':
				return tx.explore_popular_week;
			case 'new_releases':
				return tx.explore_new_releases;
			case 'past_year':
				return tx.explore_past_year;
			case 'now_playing':
				return tx.explore_now_playing;
			case 'on_the_air':
				return tx.explore_on_the_air;
			case 'upcoming':
				return tx.explore_upcoming;
			case 'top_rated':
				return tx.explore_top_rated;
			case 'person_library':
				return tx.person_in_library;
			case 'person_acting':
				return tx.person_acting;
			case 'person_directing':
				return tx.person_directing;
			case 'person_creator':
				return tx.person_created;
			case 'person_writing':
				return tx.person_written;
			case 'person_music':
				return tx.person_music;
			case 'person_cinematography':
				return tx.person_cinematography;
			case 'person_editing':
				return tx.person_edited;
		}
		return r.key;
	}
	function shelfRowName(r: S['ShelfRow']): string {
		switch (r.key) {
			case 'most_listened':
				return tx.explore_most_listened;
			case 'top_albums':
				return tx.explore_top_albums;
			case 'year_listened':
				return tx.explore_year_listened;
			case 'because':
				return r.watched ? tx.explore_because_listened(r.because) : tx.explore_because(r.because);
		}
		return srv(r.name);
	}
	const MOOD_NAMES = (): Record<string, string> => ({
		cozy: tx.mood_cozy,
		funny: tx.mood_funny,
		romantic: tx.mood_romantic,
		thrilling: tx.mood_thrilling,
		spooky: tx.mood_spooky,
		mind_bending: tx.mood_mind_bending,
		epic: tx.mood_epic,
		true_stories: tx.mood_true_stories,
		chill: tx.mood_chill,
		party: tx.mood_party,
		feel_good: tx.mood_feel_good,
		heavy: tx.mood_heavy,
		focus: tx.mood_focus
	});
	const moodName = (m: string, name = '') => MOOD_NAMES()[m] ?? srv(name || m);

	let raw = $state<{ video: S['ExploreOut'] | S['PersonOut'] } | { shelves: S['ShelvesOut'] } | null>(null);
	const who = $derived(raw && 'video' in raw && 'person' in raw.video ? (raw.video.person ?? null) : null);
	const data = $derived.by((): Data | null => {
		if (!raw) return null;
		if ('video' in raw) {
			const d = raw.video;
			const vtile = (g: S['ExploreGenre']): Tile => ({ key: `${g.id}`, name: g.mood ? moodName(g.mood) : g.name, picture: g.backdrop_url ?? null, mood: g.mood ?? '', genre: g.mood ? null : g.id, ref: '' });
			return {
				video: true,
				square: false,
				credit: person ? tx.explore_credit_tmdb : d.source === 'open' ? (kind === 'movie' ? tx.explore_credit_films : tx.explore_credit_tvmaze) : `${tx.explore_credit_tmdb}${d.rows.some((r) => r.key === 'service') ? ` ${tx.explore_justwatch}` : ''}`,
				hero: d.hero.map(fromVideo),
				rows: d.rows.map((r) => ({ key: r.key, name: videoRowName(r, d.source), logo: r.service_logo ?? null, items: r.items.map(fromVideo) })),
				genres: d.genres.map(vtile),
				moods: (d.moods ?? []).map(vtile),
				genreNames: new Map(d.genres.map((g) => [g.id, g.name]))
			};
		}
		const d = raw.shelves;
		const stile = (t: S['ShelfTile']): Tile => ({ key: t.ref, name: t.mood ? moodName(t.mood, t.name) : srv(t.name), picture: t.picture ?? null, mood: t.mood ?? '', genre: null, ref: t.ref });
		return {
			video: false,
			square: d.square,
			credit: d.credit === 'listenbrainz_deezer' ? tx.explore_credit_music : d.credit === 'musicbrainz_deezer' ? tx.explore_credit_artist : srv(d.credit),
			hero: d.hero.map(fromShelf),
			rows: d.rows.map((r) => ({ key: r.key, name: shelfRowName(r), logo: null, items: r.items.map(fromShelf) })),
			genres: d.genres.map(stile),
			moods: d.moods.map(stile),
			genreNames: new Map()
		};
	});
	// a person's page: the same person in Music (by id, through Wikidata), asked after the
	// page itself (it never waits): their music, a row a kind; a failure shows nothing (a
	// page of movies and shows, as before). A musician's own page (?artist=): the same rows.
	let music = $state<S['PersonMusicOut'] | null>(null);
	function loadMusic(pid: number) {
		music = null;
		const kept = musicKept.get(pid);
		if (kept && Date.now() - kept.at < ROWS_KEEP_MS) return void (music = kept.got);
		get<S['PersonMusicOut']>(`/trending/explore/person/${pid}/music`)
			.then((got) => {
				musicKept.set(pid, { got, at: Date.now() });
				if (pid === person) music = got;
			})
			.catch(() => {});
	}
	// a musician's page: their music; on TMDB too, their person page instead (movies, shows
	// and music: the same person's one page); in the library, their page there
	let artistHead = $state<S['PersonInfo'] | null>(null);
	function loadArtist(mb: string) {
		music = null;
		artistHead = null;
		get<S['ArtistPageOut']>(`/trending/explore/artist/${mb}`)
			.then((d) => {
				if (mb !== artist) return;
				if (d.person_tmdb_id) return void goto(`/add?person=${d.person_tmdb_id}`, { replaceState: true });
				if (d.artist?.in_library) return void goto(`/title/${d.artist.in_library}`, { replaceState: true });
				if (!d.artist) return void (error = tx.artist_page_busy);
				music = d;
				artistHead = { tmdb_id: 0, name: d.artist.name, photo_url: null, biography: '', birthday: null, deathday: null, place_of_birth: null, known_for: null, imdb_id: null, wikidata_id: null };
				raw = { shelves: { available: true, square: true, credit: 'musicbrainz_deezer', hero: [], rows: [], genres: [], moods: [] } };
				// their photo and what Wikipedia says, after (only what MusicBrainz links to them)
				get<S['PhotoOut']>('/music/artist-photo', { artist: mb, big: true })
					.then((ph) => artistHead && mb === artist && ph.photo && (artistHead.photo_url = ph.photo))
					.catch(() => {});
				get<S['AboutOut']>('/music/about', { artist: mb })
					.then((ab) => {
						const t = ab.artist[i18n.lang] ?? ab.artist.en;
						if (artistHead && mb === artist && t) artistHead.biography = t.text;
					})
					.catch(() => {});
			})
			.catch((e) => {
				if (mb !== artist) return;
				error = e instanceof ApiError && e.status === 404 ? tx.artist_page_missing : tx.artist_page_busy;
			});
	}
	function musicRowName(key: string): string {
		switch (key) {
			case 'music_songs':
				return tx.music_popular_songs;
			case 'music_albums':
				return tx.albums_album;
			case 'music_soundtracks':
				return tx.music_soundtracks;
			case 'music_eps':
				return tx.albums_ep;
			case 'music_singles':
				return tx.albums_single;
			case 'music_live':
				return tx.albums_live;
			case 'music_compilations':
				return tx.albums_compilation;
		}
		return key;
	}
	// their music's rows (a person's, or a musician's page's); the first says where to go:
	// their page in Music (in the library), else Add's dialog for them
	const musicRows = $derived.by((): Row[] => {
		const a = music?.artist;
		if (!a || !music?.rows.length) return [];
		const mine = a.in_library && statusOf(a.in_library) !== null ? a.in_library : null;
		const action: RowAction | undefined = mine ? { label: tx.person_open_artist, href: `/title/${mine}` } : requesting ? undefined : { label: tx.person_add_artist, run: () => onpick({ artist: a }) };
		return music.rows.map((r, n) => ({
			key: r.key,
			name: musicRowName(r.key),
			logo: null,
			square: true,
			items: r.items.map((i) => ({ ...fromShelf(i), music: true })),
			action: n === 0 ? action : undefined
		}));
	});
	// the rows as shown: their music first when it's in the library or what they're known for
	// (a composer's), after the library's row; else after their movies and shows
	const shownRows = $derived.by((): Row[] => {
		const rows = data?.rows ?? [];
		if (artist) return musicRows;
		if (!musicRows.length) return rows;
		const top = !!music?.artist?.in_library || who?.known_for === 'Sound';
		const at = top ? (rows[0]?.key === 'person_library' ? 1 : 0) : rows.length;
		return [...rows.slice(0, at), ...musicRows, ...rows.slice(at)];
	});
	// the Music artist they are (a person's page, a musician's): their band's members, or the
	// bands they're in, under who they are
	const musicArtist = $derived(music?.artist?.mbid ?? null);
	let error = $state('');
	// still reading after a few seconds (a first visit without a TMDB key: Wikidata takes a
	// while): said so under the placeholder, so it doesn't look stuck
	let slow = $state(false);
	$effect(() => {
		if (data || error) return;
		slow = false;
		const t = setTimeout(() => (slow = true), 4000);
		return () => clearTimeout(t);
	});
	let genre = $state<Tile | null>(null);
	let genreItems = $state<Item[] | null>(null);
	$effect(() => {
		const k = kind;
		const pid = person;
		const mb = artist;
		untrack(() => {
			raw = null;
			error = '';
			genre = null;
			at = 0;
		});
		const video = k === 'movie' || k === 'series';
		if (mb) return untrack(() => loadArtist(mb));
		const kept = rowsKept.get(`${pid ? `person-${pid}` : k}:${untrack(() => i18n.lang)}`);
		if (kept && Date.now() - kept.at < ROWS_KEEP_MS) {
			untrack(() => {
				raw = kept.raw as typeof raw;
				at = placeOf()?.at ?? 0;
			});
			if (video) void loadFound([...((kept.raw as { video: S['ExploreOut'] }).video.hero ?? [])]);
			if (pid) loadMusic(pid);
			return;
		}
		const keep = (r: typeof raw) => rowsKept.set(`${pid ? `person-${pid}` : k}:${untrack(() => i18n.lang)}`, { raw: r, at: Date.now() });
		(pid
			? get<S['PersonOut']>(`/trending/explore/person/${pid}`).then((d) => {
					if (pid !== person) return;
					// (no TMDB key now: said so, not a page that never fills)
					if (!d.available && !d.person) return void (error = tx.person_needs_key);
					raw = { video: d };
					keep(raw);
					void loadFound([...d.hero, ...d.rows.flatMap((r) => r.items)]);
					loadMusic(pid);
				})
			: video
			? get<S['ExploreOut']>('/trending/explore', { kind: k }).then((d) => {
					if (k !== kind) return;
					if (!d.available) return onunavailable();
					raw = { video: d };
					keep(raw);
					void loadFound([...d.hero, ...d.rows.flatMap((r) => r.items)]);
				})
			: get<S['ShelvesOut']>('/trending/shelves', { kind: k, language: untrack(() => i18n.lang) }).then((d) => {
					if (k !== kind) return;
					if (!d.available) return onunavailable();
					raw = { shelves: d };
					keep(raw);
				})
		).catch((e) => {
			if (k !== kind || pid !== person) return;
			// an older server (no shelves for this type): Trending's list, as before
			if (!video && e instanceof ApiError && e.status === 404) return onunavailable();
			error = e instanceof ApiError ? e.message : String(e);
		});
	});
	// a genre's or mood's page: its titles, more as it's scrolled (to its end, or 25 pages)
	const MAX_PAGES = 25;
	let tileSeq = 0;
	let tilePage = 0;
	let tileBusy = false;
	let tileEnd = $state(false);
	let nearEnd = false; // the end of what's shown is (nearly) on the screen
	let root = $state<HTMLElement | null>(null);
	// a genre's or mood's page is a history entry (the address stays): Back closes it, and
	// Back from a title's page opened there comes back to it
	function openTile(t: Tile) {
		keepPlace();
		pushState('', { ...nav.state, tile: { kind, key: t.key } });
		showTile(t);
	}
	function closeTile() {
		if (nav.state.tile) history.back();
		else {
			genre = null;
			void backToPlace();
		}
	}
	// (this history entry's own name for its place)
	$effect(() => {
		if (!nav.state.place) untrack(() => replaceState('', { ...nav.state, place: `${Date.now()}-${Math.random()}` }));
	});
	// (where the rows were kept: a person's page its own)
	const placeKind = $derived(person ? `person-${person}` : artist ? `artist-${artist}` : kind);
	const placeOf = (k = placeKind) => placeKept.get(`${k}:${nav.state.place}`);
	function keepPlace() {
		if (root && genre) tileDown.set(`${kind}:${genre.key}`, -root.getBoundingClientRect().top);
		if (!root || genre || !nav.state.place) return;
		const left: Record<string, number> = {};
		for (const s of root.querySelectorAll<HTMLElement>('.scroller[data-place]')) left[s.dataset.place!] = s.scrollLeft;
		placeKept.set(`${placeKind}:${nav.state.place}`, { y: -root.getBoundingClientRect().top, left, at });
	}
	// leaving for a title's page (or anywhere): kept; back here, as it was
	beforeNavigate(() => keepPlace());
	afterNavigate((n) => {
		if (n.type === 'popstate') void backToPlace();
	});
	// back from a genre's or mood's page, or a title's: as far down as the rows were (from
	// the rows' own top, whatever's above them now; the rows put their own sideways scroll
	// back as they're shown again)
	async function backToPlace() {
		const tile = nav.state.tile?.kind === kind; // (back to a genre's page: its own place)
		await tick();
		const down = !root ? undefined : tile ? (genre ? tileDown.get(`${kind}:${genre.key}`) : undefined) : genre ? undefined : placeOf()?.y;
		if (root && down !== undefined) window.scrollTo({ top: root.getBoundingClientRect().top + window.scrollY + down, behavior: 'instant' });
	}
	// a row shown again: its sideways scroll as it was
	function placed(row: HTMLElement, key: string) {
		const x = placeOf()?.left[key];
		if (x) row.scrollLeft = x;
	}
	$effect(() => {
		const want = nav.state.tile;
		const d = data;
		untrack(() => {
			if (!want || want.kind !== kind) {
				if (genre) {
					genre = null; // (Back)
					void backToPlace();
				}
				return;
			}
			if (genre?.key === want.key || !d) return;
			const t = [...d.genres, ...d.moods].find((x) => x.key === want.key);
			if (t) showTile(t, true); // (back to it)
		});
	});
	function showTile(t: Tile, again = false) {
		closePreview();
		const kept = again ? tileKept.get(`${kind}:${t.key}`) : undefined;
		if (kept) {
			genre = t;
			genreItems = kept.items as Item[];
			tilePage = kept.page;
			tileBusy = false;
			tileEnd = kept.end;
			++tileSeq;
			return;
		}
		genre = t;
		genreItems = null;
		tilePage = 0;
		tileBusy = false;
		tileEnd = false;
		// (to the top of the rows, where its page opens: the header's height above it)
		const top = (root?.getBoundingClientRect().top ?? 0) + window.scrollY - 90;
		if (top < window.scrollY) window.scrollTo({ top: Math.max(0, top) });
		void more(++tileSeq, t);
	}
	async function more(seq = tileSeq, t: Tile | null = genre) {
		if (!t || tileBusy || tileEnd || seq !== tileSeq) return;
		tileBusy = true;
		const page = tilePage + 1;
		try {
			let got: Item[];
			if (isVideo) {
				const v = await get<Video[]>('/trending/explore/genre', { kind, page, ...(t.mood ? { mood: t.mood } : { genre: t.genre ?? 0 }) });
				void loadFound(v);
				got = v.map(fromVideo);
			} else {
				got = (await get<Shelf[]>('/trending/shelves/tile', { kind, ref: t.ref, page })).map(fromShelf);
			}
			if (seq !== tileSeq) return;
			const have = new Set((genreItems ?? []).map((i) => i.key));
			const fresh = got.filter((i) => !have.has(i.key));
			genreItems = [...(genreItems ?? []), ...fresh];
			tilePage = page;
			if (!fresh.length || page >= MAX_PAGES) tileEnd = true;
			tileKept.set(`${kind}:${t.key}`, { items: genreItems, page: tilePage, end: tileEnd });
		} catch (e) {
			if (seq !== tileSeq) return;
			if (genreItems === null) error = e instanceof ApiError ? e.message : String(e);
			tileEnd = true; // (the rest: not this time)
		} finally {
			if (seq === tileSeq) tileBusy = false;
		}
		// still at the end (a tall screen, a short page): the next one too
		if (seq === tileSeq && nearEnd && !tileEnd) requestAnimationFrame(() => void more(seq));
	}
	// a genre's or mood's page (it loads more as it's scrolled): a "back to top" button once
	// it's scrolled down about a screen, gone again near the top
	let scrolledDown = $state(false);
	const onScroll = () => (scrolledDown = window.scrollY > window.innerHeight * 0.8);
	$effect(() => {
		void genre;
		onScroll();
	});
	function toTop() {
		const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
		window.scrollTo({ top: 0, behavior: still ? 'auto' : 'smooth' });
	}

	function sentinel(el: HTMLElement) {
		const seen = new IntersectionObserver(
			([e]) => {
				nearEnd = e.isIntersecting;
				if (nearEnd) void more();
			},
			{ rootMargin: '0px 0px 800px 0px' }
		);
		seen.observe(el);
		return { destroy: () => seen.disconnect() };
	}

	// a title's status: the Library's chip (top right, its icon and colour; its words on
	// hover and for screen readers)
	const TONES: string[] = ['acquired', 'inplex', 'missing', 'waiting', 'downloading', 'upcoming', 'unmonitored'];
	// (an album: its artist may be here, not it; its dialog says)
	// (a person's album in the library: their artist's page, where it is)
	const listed = (i: Item) => i.video?.title_id ?? (i.music ? i.shelf?.artist?.in_library : i.shelf?.album ? null : i.shelf?.title_id) ?? null;
	// in the library: as the rows say, unless the page knows it's gone since (rows are kept a while)
	const titleId = (i: Item) => {
		const id = listed(i);
		return id && statusOf(id) !== null ? id : null;
	};
	const name = (i: Item) => (i.video ? local(i.video)?.name || i.video.name : (i.shelf?.name ?? ''));
	const poster = (i: Item) => (i.video ? local(i.video)?.poster_url || i.video.poster_url : (i.shelf?.poster_url ?? null));
	const about = (i: Item) => (i.video ? local(i.video)?.overview || i.video.overview : i.shelf?.overview) || '';
	const wide = (i: Item) => (i.video ? i.video.backdrop_url : data?.square ? null : i.shelf?.backdrop_url) ?? null;
	// the banner's poster (no wide picture): music's big cover, else the poster
	const big = (i: Item) => (i.shelf?.backdrop_url && data?.square ? i.shelf.backdrop_url : poster(i));
	function status(i: Item) {
		// a person's album: its own status (their artist's albums), whatever the artist's
		if (i.music) {
			const al = i.shelf?.album;
			const artist = i.shelf?.artist?.in_library;
			return al && artist && !requesting && statusOf(artist) !== null ? albumStatus(artist, al.name, al.mbid) : null;
		}
		const id = titleId(i);
		const s = id ? (statusOf(id) ?? { label: tx.chip_in_library, tone: 'acquired' }) : null;
		if (s) return s;
		if (i.video && inServer(i.video.tmdb_id, i.video.kind)) return { label: tx.in_app(serverApp), tone: 'inplex' };
		// an album of an artist in the library: the album's own (an admin's: its albums read)
		const al = i.shelf?.album;
		return al && !requesting ? albumStatus(i.shelf?.title_id, al.name, al.mbid) : null;
	}
	// downloadable now (ready.svelte.ts): a movie or show, an album, an artist with a new one;
	// not what's here already (in the library, or on the media server)
	loadReady();
	function readyOf(i: Item): Mark | null {
		if (status(i)) return null; // (here already, or on its way: its status says so)
		if (i.video) return videoMark(i.video.kind, i.video.tmdb_id);
		const sh = i.shelf;
		if ((kind !== 'music' && !i.music) || !sh || sh.song) return null;
		const artist = sh.artist?.name ?? sh.byline;
		if (sh.album) return albumMark(artist, sh.album.name, sh.album.mbid);
		return sh.artist ? artistMark(sh.artist.name, sh.artist.mbid) : null;
	}
	// a status to show in words (the banner's, a card's): its own, else downloadable now
	function hasStatus(i: Item) {
		const s = status(i);
		return s ? TONES.includes(s.tone) : !!readyOf(i);
	}
	// what an admin's screen checks (ready.svelte.ts): a movie, show or album not here
	function watchOf(i: Item): Target | null {
		if (titleId(i) || (i.video && inServer(i.video.tmdb_id, i.video.kind))) return null;
		if (i.video) return { kind: i.video.kind, tmdbId: i.video.tmdb_id };
		const sh = i.shelf;
		if ((kind === 'music' || i.music) && sh?.album) return { kind: 'music', artist: sh.artist?.name ?? sh.byline, album: sh.album.name, mbid: sh.album.mbid };
		return null;
	}
	const toPick = (i: Item): Pick =>
		i.video ? { summary: i.video } : { artist: i.shelf?.artist ?? null, album: i.shelf?.album ?? null, song: i.shelf?.song ?? null, hit: i.shelf?.hit ?? null, cover: i.shelf?.poster_url ?? null };
	// a title in the library: its page (for a requester: Explore's dialog, which says so)
	function pick(i: Item) {
		closePreview();
		const id = titleId(i);
		if (id && !requesting) void goto(`/title/${id}`);
		else onpick(toPick(i));
	}

	// ---- the banner: this week's top few, one at a time (by itself every 8 s, not while
	// the pointer is on it or a trailer is playing, nor for anyone who'd rather nothing moved;
	// paused while a dialog is open over it, an Add card's: on from where it was once closed)
	let at = $state(0);
	let resting = $state(false);
	let moved = $state(0); // (moved by hand: its 8 s start again)
	function go(dir: 1 | -1) {
		const n = data?.hero.length ?? 0;
		if (n < 2) return;
		at = (at + dir + n) % n;
		moved++;
	}
	$effect(() => {
		const n = data?.hero.length ?? 0;
		void moved;
		if (n < 2 || resting || playing || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
		let shown = 0; // seconds this title has been shown without a dialog over it
		const t = setInterval(() => {
			if (document.querySelector('dialog:modal')) return;
			if (++shown >= 8) {
				shown = 0;
				at = (at + 1) % n;
			}
		}, 1000);
		return () => clearInterval(t);
	});
	// A film's wide picture from its trailer (no TMDB key): the frame YouTube takes from the
	// middle of the video (a scene, unlike the uploader's thumbnail). A film wider or narrower
	// than the frame has black bars in it: the picture is enlarged just past them, measured on
	// the picture itself (YouTube allows reading its pixels).
	function trim(e: Event) {
		const img = e.currentTarget as HTMLImageElement;
		if (!img.src.startsWith('https://i.ytimg.com/')) return;
		try {
			const W = 128, H = 72;
			const c = document.createElement('canvas');
			c.width = W;
			c.height = H;
			const g = c.getContext('2d', { willReadFrequently: true })!;
			g.drawImage(img, 0, 0, W, H);
			const px = g.getImageData(0, 0, W, H).data;
			const black = (x: number, y: number) => {
				const k = (y * W + x) * 4;
				return px[k] + px[k + 1] + px[k + 2] < 54;
			};
			// a line is part of a bar when nearly all of it is near black
			const row = (y: number) => { let n = 0; for (let x = 0; x < W; x++) n += +black(x, y); return n / W > 0.94; };
			const col = (x: number) => { let n = 0; for (let y = 0; y < H; y++) n += +black(x, y); return n / H > 0.94; };
			let top = 0, bottom = 0, left = 0, right = 0;
			while (top < H / 3 && row(top)) top++;
			while (bottom < H / 3 && row(H - 1 - bottom)) bottom++;
			while (left < W / 3 && col(left)) left++;
			while (right < W / 3 && col(W - 1 - right)) right++;
			// bars come in pairs (a dark scene's one dark edge isn't one)
			const v = Math.abs(top - bottom) <= 2 && top >= 2 ? top + bottom : 0;
			const h = Math.abs(left - right) <= 3 && left >= 2 ? left + right : 0;
			const scale = Math.min(1.6, Math.max(H / (H - v), W / (W - h)));
			if (scale > 1.01) {
				img.style.transformOrigin = `${((left + W - right) / 2 / W) * 100}% ${((top + H - bottom) / 2 / H) * 100}%`;
				img.style.transform = `scale(${scale * 1.04})`; // (a little more: no dark seam at the edge)
			}
		} catch {
			// (not readable: shown as it is)
		}
	}
	// (none 1280x720: its 480x360 version; that one's bars above and below fall outside the cut)
	function smaller(e: Event) {
		const img = e.currentTarget as HTMLImageElement;
		const m = /\/maxres([123])\.jpg$/.exec(img.src);
		if (m) img.src = img.src.replace(m[0], `/hq${m[1]}.jpg`);
	}
	const hero = $derived(data?.hero[at] ?? null);
	// music's banner: each artist's wide picture from fanart.tv (only with the user's own
	// fanart.tv key), behind the album's cover, as a film's scene behind its poster
	let heroWide = $state<Record<string, string>>({});
	let heroWideFor = '';
	$effect(() => {
		const items = data?.square && kind === 'music' ? (data?.hero ?? []) : [];
		const ask = items.map((i) => i.key).join('|');
		if (!items.length || ask === heroWideFor) return;
		heroWideFor = ask;
		const mb = [...new Set(items.map((i) => i.shelf?.artist?.mbid).filter((m): m is string => !!m))];
		const dz = [...new Set(items.filter((i) => !i.shelf?.artist?.mbid).map((i) => i.shelf?.artist?.deezer_id).filter((d): d is number => !!d))];
		if (!mb.length && !dz.length) return;
		get<S['BackgroundsOut']>('/music/backgrounds', { artists: mb.slice(0, 10).join(','), deezer: dz.slice(0, 10).join(',') })
			.then((r) => {
				if (heroWideFor !== ask) return;
				const out: Record<string, string> = {};
				for (const i of items) {
					const a = i.shelf?.artist;
					const bg = (a?.mbid && r.backgrounds[`mb:${a.mbid}`]) || (a?.deezer_id && r.backgrounds[`dz:${a.deezer_id}`]) || null;
					if (bg) out[i.key] = bg;
				}
				heroWide = out;
			})
			.catch(() => {});
	});
	// (one title to the next: see the banner. Nothing moves for anyone who'd rather it didn't.)
	const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
	const FADE = 900; // ms: the new picture's fade in (its CSS animation), the last one kept as long
	const stay = (_: Element) => ({ duration: calm() ? 0 : FADE });
	// the next title's picture fetched ahead, so it's there to fade in when its turn comes
	$effect(() => {
		const n = data?.hero.length ?? 0;
		const next = n > 1 ? data!.hero[(at + 1) % n] : null;
		const url = next && (wide(next) ?? big(next));
		if (url) new Image().src = url;
	});
	// (the banner's title: whether it has a trailer, for its button: the server says, with
	// the rows; asked here only when it couldn't tell)
	$effect(() => {
		if (hero?.video && hero.video.has_trailer == null) void trailersOf(hero);
		else if (hero && playsMusic(hero)) void trailersOf(hero);
	});
	const heroTrailer = (i: Item) => (i.video?.has_trailer ?? hasTrailer[trailerKey(i)]) && !(trailerKey(i) in offYouTube);
	// "2026 · ★ 7.4 · Action, Adventure"; music: the artist; a book: its author and year
	const heroFacts = (i: Item) =>
		i.video
			? [meta(i), (i.video.genre_ids ?? []).map((g) => data?.genreNames.get(g)).filter(Boolean).slice(0, 3).join(', ')].filter(Boolean).join(GAP)
			: meta(i);
	// a poster's line, its parts a gap apart (no dot): a movie's home release ("Digital Apr 7",
	// else "Disc …", "In cinemas …") or else its year, then its rating; a show's year and
	// rating; music's, books' and comics' who made it and the year. A movie shows its year
	// until its dates are read (then its date: one change)
	const GAP = '\u2002';
	// a person's page: who they played in it
	const partOf = (i: Item): string => (i.video && 'part' in i.video ? ((i.video as S['PersonItem']).part ?? '') : '');
	const meta = (i: Item): string => {
		if (!i.video) return [i.shelf?.byline, i.shelf?.year].filter(Boolean).join(GAP);
		const rating = i.video.rating ? `★ ${i.video.rating.toFixed(1)}` : null;
		let when: string | number | null | undefined = i.video.year;
		if (i.video.kind === 'movie') {
			when = moviePosterWhen(i.video.tmdb_id) ?? i.video.year;
		}
		return [when, rating].filter(Boolean).join(GAP);
	};
	// a movie's dates are read once its poster is on screen (or about to be), a few at a time:
	// all the rows' at once would be hundreds of TMDB look-ups (its rate limit; the rows'
	// own reading held up); read ones are kept
	let pending = new Set<number>();
	let flushTimer: ReturnType<typeof setTimeout> | undefined;
	const seen = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(
		(entries) => {
			for (const e of entries) {
				if (!e.isIntersecting) continue;
				const id = Number((e.target as HTMLElement).dataset.tmdb);
				if (id) pending.add(id);
				seen?.unobserve(e.target);
			}
			clearTimeout(flushTimer);
			flushTimer = setTimeout(() => {
				const ids = [...pending];
				pending = new Set();
				for (let n = 0; n < ids.length; n += 20) wantMovieDates(ids.slice(n, n + 20));
			}, 200);
		},
		{ rootMargin: '150px' }
	);
	function dated(el: HTMLElement, i: Item) {
		if (i.video?.kind !== 'movie') return;
		el.dataset.tmdb = String(i.video.tmdb_id);
		seen?.observe(el);
		return { destroy: () => seen?.unobserve(el) };
	}
	$effect(() => {
		const hero = (data?.hero ?? []).filter((i) => i.video?.kind === 'movie').map((i) => i.video!.tmdb_id);
		if (hero.length) wantMovieDates(hero); // (the banner's few: straight away)
		return () => clearTimeout(flushTimer);
	});

	// ---- trailers: a title's, read once (its details); the viewer plays them with sound
	const trailers = new Map<string, Promise<S['Video'][]>>();
	// whether a title has one to play, once read: its Trailer button shows only then (one
	// with none would open nothing)
	let hasTrailer = $state<Record<string, boolean>>({});
	// titles whose trailer plays only on YouTube itself: its video id
	let offYouTube = $state<Record<string, string>>({});
	// Music's (an artist, an album): its best-known song's video on YouTube, played as a
	// film's trailer is (the server finds it by the artist's or album's ids: none to go by,
	// none); books and comics: none
	function musicAsk(i: Item): Record<string, string | number> | null {
		const sh = i.shelf;
		if (kind !== 'music' || !sh || i.video) return null;
		const a = sh.artist;
		const al = sh.album;
		const ask = { artist: a?.name || sh.byline || '', artist_mbid: a?.mbid || '', deezer_artist: a?.deezer_id ?? 0, album: al?.name ?? '', album_mbid: al?.mbid || '', deezer_album: al?.deezer_id ?? 0 };
		return ask.artist_mbid || ask.deezer_artist || ask.album_mbid || ask.deezer_album ? ask : null;
	}
	const trailerKey = (i: Item) => {
		if (i.video) return `${i.video.kind}:${i.video.tmdb_id}`;
		const m = musicAsk(i);
		return m ? `music:${m.artist_mbid}|${m.deezer_artist}|${m.album_mbid}|${m.deezer_album}|${String(m.album).toLowerCase()}` : '';
	};
	// (a film's button says Trailer; music's, YouTube)
	const playsMusic = (i: Item) => !i.video && !!trailerKey(i);
	function trailersOf(item: Item): Promise<S['Video'][]> {
		const i = item.video;
		const key = trailerKey(item);
		if (!key) return Promise.resolve([]);
		let p = trailers.get(key);
		if (!p && !i) {
			p = get<S['YouTubeOut']>('/music/youtube', musicAsk(item)!)
				.then((r) => {
					// (couldn't be looked up now: asked again next time)
					if (r.later) trailers.delete(key);
					return r.video ? [{ url: `https://www.youtube.com/watch?v=${r.video}`, name: name(item), type: 'Music', official: true }] : [];
				})
				.catch(() => {
					trailers.delete(key);
					return [];
				});
			p.then((t) => (hasTrailer[key] = t.some((v) => youtubeId(v.url))));
			trailers.set(key, p);
		}
		if (!p && i) {
			p = get<S['MovieDetail'] | S['SeriesDetail']>(`/discovery/${i.kind === 'movie' ? 'movies' : 'series'}/${i.tmdb_id}`)
				.then((d) => (d.trailers?.length ? d.trailers : d.trailer_url ? [{ url: d.trailer_url, name: null, type: 'Trailer', official: true }] : []))
				.catch(() => []);
			p.then((t) => (hasTrailer[key] = t.some((v) => youtubeId(v.url))));
			trailers.set(key, p);
		}
		return p ?? Promise.resolve([]);
	}
	let playing = $state<(S['Video'] & { start?: number })[] | null>(null);
	async function playTrailer(i: Item) {
		closePreview();
		const t = await trailersOf(i);
		// (the one a card's preview played: from where it got to)
		const first = youtubeId(t[0]?.url);
		const at = first ? Math.floor(watched.get(first) ?? 0) : 0;
		if (t.length) playing = at ? [{ ...t[0], start: at }, ...t.slice(1)] : t;
	}

	// ---- the preview (a mouse resting on a poster): over the page, its trailer playing muted
	const CLEAR = 64; // px kept free at a row's ends for its ‹ ›
	type Preview = { item: Item; left: number; top: number; width: number; video: string | null; from: number; playing: boolean; muted: boolean };
	let preview = $state<Preview | null>(null);
	let restTimer: ReturnType<typeof setTimeout> | undefined;
	const canHover = () => matchMedia('(hover: hover) and (pointer: fine)').matches;
	function rest(e: PointerEvent, i: Item) {
		if (e.pointerType !== 'mouse' || !canHover()) return;
		byKeys = false;
		openSoon(e.currentTarget as HTMLElement, i, 650);
	}
	// A poster chosen with the keyboard (its focus showing: Tab, the arrow keys, W A S D):
	// its card opens after a moment, as a resting mouse's (one held down to skim a row opens
	// none on the way); the next poster's replaces it, and it closes as focus leaves the rows.
	// Whichever moved last, the mouse or the keys, has the card.
	const KEY_WAIT = 500;
	let byKeys = false;
	function focused(e: FocusEvent, i: Item) {
		const card = e.currentTarget as HTMLElement;
		if (!card.matches(':focus-visible')) return; // (a click's focus: the mouse has it)
		closePreview();
		byKeys = true;
		const pic = card.querySelector('.pic') as HTMLElement | null;
		if (pic) openSoon(pic, i, KEY_WAIT);
	}
	function blurred(e: FocusEvent) {
		if (!byKeys) return;
		if ((e.relatedTarget as Element | null)?.closest?.('.preview')) return;
		closePreview();
	}
	function openSoon(el: HTMLElement, i: Item, wait: number) {
		clearTimeout(restTimer);
		restTimer = setTimeout(async () => {
			const track = el.closest('.track') as HTMLElement | null;
			previewing?.removeAttribute('data-previewing');
			previewing = track;
			track?.setAttribute('data-previewing', ''); // (its ‹ › stay shown under the card)
			anchor = el;
			// (the keys start from this poster while the mouse rests on its card: keys.svelte.ts)
			document.querySelector('[data-preview-anchor]')?.removeAttribute('data-preview-anchor');
			el.closest('.card, .tile')?.setAttribute('data-preview-anchor', '');
			const at = place(el);
			if (!at) return;
			const { left, width } = at;
			// (kept on the screen when it opens; from then on it moves with its poster)
			const top = Math.max(8, Math.min(at.top, window.innerHeight - 380));
			lift = at.top - top;
			preview = { item: i, left, top, width, video: null, from: 0, playing: false, muted: true };
			// (an admin's: downloadable now? checked as its card opens)
			if (i.video && readyOf(i) === null && !titleId(i)) checkReady(i.video.kind, { tmdbId: i.video.tmdb_id });
			lastState = null;
			// (the card as kept: $state hands back a proxy, never the object put in, so it's
			// told by what it is, not by being i; null or another poster's: closed meanwhile)
			const opened = preview;
			const t = await trailersOf(i);
			const id = youtubeId(t[0]?.url);
			// (from where it got to last time)
			if (preview === opened && id) preview = { ...preview, video: id, from: Math.floor(watched.get(id) ?? 0) };
		}, wait);
	}
	// where the card goes: over its poster, inside its row clear of the row's ‹ › (CLEAR at
	// each end); null when the poster is (mostly) off the screen
	let anchor: HTMLElement | null = null;
	let lift = 0; // how much higher than its place it opened (to stay on the screen)
	function place(el: HTMLElement): { left: number; top: number; width: number } | null {
		const r = el.getBoundingClientRect();
		if (r.bottom < r.height / 3 || r.top > window.innerHeight - r.height / 3) return null;
		const track = el.closest('.track') as HTMLElement | null;
		const row = track?.getBoundingClientRect() ?? { left: 16, right: window.innerWidth - 16 };
		if (r.right < row.left || r.left > row.right) return null; // (its row scrolled it away)
		const lo = Math.max(16, row.left + CLEAR);
		const hi = Math.min(window.innerWidth - 16, row.right - CLEAR);
		const width = Math.min(340, hi - lo);
		const left = Math.min(Math.max(lo, r.left + r.width / 2 - width / 2), hi - width);
		// (over its poster as it scrolls: not held inside the screen, so it moves with it)
		return { left, top: r.top - 24, width };
	}
	// the page (or a row) scrolled: the card follows its poster; gone with it
	function follow() {
		if (!preview || !anchor) return;
		const at = place(anchor);
		if (!at) return closePreview();
		const top = at.top - lift;
		if (at.left !== preview.left || top !== preview.top) preview = { ...preview, left: at.left, top, width: at.width };
	}
	$effect(() => {
		const opts = { capture: true, passive: true };
		document.addEventListener('scroll', follow, opts);
		window.addEventListener('resize', follow);
		return () => {
			document.removeEventListener('scroll', follow, opts);
			window.removeEventListener('resize', follow);
		};
	});
	// off the poster, or off its preview: closed at once (onto the preview that opened over
	// it: kept)
	function leave(e: PointerEvent) {
		clearTimeout(restTimer);
		const to = e.relatedTarget as Element | null;
		if (to?.closest?.('.preview')) return;
		closePreview();
	}
	let previewing: HTMLElement | null = null; // the row whose poster's preview is open
	function closePreview() {
		clearTimeout(restTimer);
		preview = null;
		anchor = null;
		document.querySelector('[data-preview-anchor]')?.removeAttribute('data-preview-anchor');
		previewing?.removeAttribute('data-previewing');
		previewing = null;
	}
	const YT = 'https://www.youtube-nocookie.com';
	const embed = (id: string, from: number) =>
		`${YT}/embed/${id}?autoplay=1&mute=1&controls=0&playsinline=1&loop=1&playlist=${id}&modestbranding=1&rel=0&start=${from}&hl=${encodeURIComponent(i18n.lang)}&enablejsapi=1&origin=${encodeURIComponent(location.origin)}`;
	// each trailer's place is kept (this visit): coming back to its poster carries on from it
	const watched = new Map<string, number>();
	const lengths = new Map<string, number>();
	// the still picture stays until the player says it's playing; one that can't play here
	// (not allowed embedded, gone) never shows its error screen
	let player = $state<HTMLIFrameElement | null>(null);
	// the speaker's choice, for the next cards too (this visit): with sound until you mute
	// it (a browser lets the sound on only once you've clicked on the page: muted till then,
	// and the speaker shows it)
	let wantSound = true;
	function speaker(on: boolean) {
		wantSound = on;
		sound(on);
	}
	function sound(on: boolean) {
		if (!preview || !player) return;
		command(on ? 'unMute' : 'mute');
		preview = { ...preview, muted: !on };
	}
	const PREVIEW_VOLUME = 50;
	let lastState: number | null = null; // the card's player's (-1 unstarted, 1 playing, ...)
	function command(func: string, ...args: unknown[]) {
		player?.contentWindow?.postMessage(JSON.stringify({ event: 'command', func, args }), YT);
	}
	function listen(e: Event) {
		(e.currentTarget as HTMLIFrameElement).contentWindow?.postMessage(JSON.stringify({ event: 'listening', id: 1, channel: 'widget' }), YT);
	}
	function heard(e: MessageEvent) {
		if (e.origin !== YT || !preview?.video || typeof e.data !== 'string') return;
		try {
			const m = JSON.parse(e.data);
			if (m.event === 'onError') {
				// 101, 150: its uploader allows it only on YouTube (a link there instead of
				// the Trailer button); 100 and the rest: gone (nothing to open)
				const key = trailerKey(preview.item);
				if (m.info === 101 || m.info === 150) offYouTube[key] = preview.video;
				else hasTrailer[key] = false;
				preview = { ...preview, video: null };
				return;
			}
			const id = preview.video;
			if (typeof m.info?.duration === 'number' && m.info.duration > 0) lengths.set(id, m.info.duration);
			const at = m.info?.currentTime;
			if (typeof at === 'number') {
				// (near its end: from the start next time)
				if (at > (lengths.get(id) ?? Infinity) - 10) watched.delete(id);
				else watched.set(id, at);
			}
			// each time it starts playing (again after a loop): captions off, as the player's
			// own setting (YouTube shows them by itself when muted)
			if (m.info?.playerState === 1 && lastState !== 1) command('unloadModule', 'captions');
			if (typeof m.info?.playerState === 'number') lastState = m.info.playerState;
			if (m.info?.playerState === 1 && !preview.playing) {
				preview = { ...preview, playing: true };
				command('setVolume', PREVIEW_VOLUME); // (quieter than the big player)
				// (it starts muted, as browsers play nothing else by themselves; with sound
				// then, unless you muted an earlier one. Not before a click on the page: the
				// browser would pause it rather than let it make a sound)
				if (wantSound && navigator.userActivation?.hasBeenActive) sound(true);
			}
			// (the speaker shows what the player says: a browser can refuse the sound)
			if (typeof m.info?.muted === 'boolean' && preview?.muted !== m.info.muted) preview = { ...preview!, muted: m.info.muted };
		} catch {
			// not the player's
		}
	}

	// ---- the rows' ‹ › (a mouse; fingers and trackpads scroll them)
	function slide(e: MouseEvent, dir: -1 | 1) {
		const row = (e.currentTarget as HTMLElement).closest('.track')?.querySelector('.scroller');
		row?.scrollBy({ left: dir * row.clientWidth * 0.85, behavior: 'smooth' });
	}
	// The banner: a swipe (a finger, or a mouse dragged) to the next or previous title; up
	// and down still scroll the page, and a drag isn't a click on its buttons
	// the banner or a poster's card tapped: one in the library opens its page (for a
	// requester: asks for it), another its dialog
	function openItem(i: Item) {
		const id = titleId(i);
		if (id && !requesting) void goto(`/title/${id}`);
		else pick(i);
	}
	function swipe(el: HTMLElement, go: (dir: 1 | -1) => void) {
		let x0 = 0;
		let y0 = 0;
		let down = false;
		let moved = false;
		const start = (e: PointerEvent) => {
			if (e.pointerType === 'mouse' && e.button !== 0) return;
			down = true;
			moved = false;
			x0 = e.clientX;
			y0 = e.clientY;
		};
		const move = (e: PointerEvent) => {
			if (down && Math.abs(e.clientX - x0) > 8 && Math.abs(e.clientX - x0) > Math.abs(e.clientY - y0)) moved = true;
		};
		const end = (e: PointerEvent) => {
			if (!down) return;
			down = false;
			const dx = e.clientX - x0;
			if (moved && Math.abs(dx) > 40) go(dx < 0 ? 1 : -1);
		};
		const click = (e: MouseEvent) => {
			if (moved) {
				e.preventDefault();
				e.stopPropagation();
				moved = false;
			}
		};
		const drag = (e: DragEvent) => e.preventDefault(); // (not the picture itself)
		el.addEventListener('pointerdown', start);
		el.addEventListener('pointermove', move);
		el.addEventListener('pointerup', end);
		el.addEventListener('pointercancel', () => (down = false));
		el.addEventListener('click', click, true);
		el.addEventListener('dragstart', drag);
		return {
			update: (fn: (dir: 1 | -1) => void) => (go = fn),
			destroy: () => {
				el.removeEventListener('pointerdown', start);
				el.removeEventListener('pointermove', move);
				el.removeEventListener('pointerup', end);
				el.removeEventListener('click', click, true);
				el.removeEventListener('dragstart', drag);
			}
		};
	}
	// a row dragged with a mouse scrolls it (fingers and trackpads scroll it already); a drag
	// isn't a click on the poster it started on
	function dragScroll(row: HTMLElement) {
		let x0 = 0;
		let left0 = 0;
		let down = false;
		let moved = false;
		const start = (e: PointerEvent) => {
			if (e.pointerType !== 'mouse' || e.button !== 0) return;
			down = true;
			moved = false;
			x0 = e.clientX;
			left0 = row.scrollLeft;
		};
		const move = (e: PointerEvent) => {
			if (!down) return;
			const dx = e.clientX - x0;
			if (!moved && Math.abs(dx) > 6) {
				moved = true;
				row.classList.add('dragging');
				closePreview();
			}
			if (moved) row.scrollLeft = left0 - dx;
		};
		const end = () => {
			down = false;
			row.classList.remove('dragging');
		};
		const click = (e: MouseEvent) => {
			if (moved) {
				e.preventDefault();
				e.stopPropagation();
				moved = false;
			}
		};
		const drag = (e: DragEvent) => e.preventDefault();
		row.addEventListener('pointerdown', start);
		window.addEventListener('pointermove', move);
		window.addEventListener('pointerup', end);
		row.addEventListener('click', click, true);
		row.addEventListener('dragstart', drag);
		return {
			destroy: () => {
				row.removeEventListener('pointerdown', start);
				window.removeEventListener('pointermove', move);
				window.removeEventListener('pointerup', end);
				row.removeEventListener('click', click, true);
				row.removeEventListener('dragstart', drag);
			}
		};
	}
	// a row at its start or end: that way's button hidden (data-start, data-end)
	function ends(track: HTMLElement) {
		const row = track.querySelector('.scroller') as HTMLElement | null;
		if (!row) return;
		const mark = () => {
			track.toggleAttribute('data-start', row.scrollLeft <= 4);
			track.toggleAttribute('data-end', row.scrollLeft + row.clientWidth >= row.scrollWidth - 4);
		};
		mark();
		row.addEventListener('scroll', mark, { passive: true });
		const seen = new ResizeObserver(mark);
		seen.observe(row);
		return { destroy: () => (row.removeEventListener('scroll', mark), seen.disconnect()) };
	}

	// ---- the keyboard (keys.svelte.ts: the arrow keys, W A S D as well): ← → (A D) turn the
	// banner while it's on the screen; a poster or tile with the focus (Tab, or clicked) moves
	// along its row with ← → (every sideways row's, keys.svelte.ts's rowKey), to the row above or below with ↑ ↓ (from the first row up: the
	// banner, and down from it again), Enter opens it; Esc closes its card, then leaves the
	// rows. Not on a genre's or mood's page (a grid: Tab), nor under a dialog
	let heroEl = $state<HTMLElement | null>(null);
	const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
	const onScreen = (el: HTMLElement) => {
		const r = el.getBoundingClientRect();
		return r.bottom > 0 && r.top < window.innerHeight;
	};
	function keyed(e: KeyboardEvent) {
		if (!data || genre || !root || document.querySelector('dialog:modal')) return;
		const el = document.activeElement as HTMLElement | null;
		const item = el?.closest?.('.scroller > .card, .scroller > .tile') as HTMLElement | null;
		const ours = item && root.contains(item) ? item : null;
		if (e.key === 'Escape' && !e.defaultPrevented) {
			if (preview || byKeys) {
				clearTimeout(restTimer);
				closePreview();
				byKeys = false;
				e.preventDefault();
			} else if (ours) ours.blur();
			return;
		}
		const d = direction(e);
		if (!d) return;
		if (ours) {
			e.preventDefault();
			return move(ours, d);
		}
		const onHero = !!heroEl && !!el && heroEl.contains(el) && el.matches(':focus-visible');
		if (onHero && d === 'down') {
			e.preventDefault();
			return enter(rows()[0], -Infinity);
		}
		// the banner: focus nowhere in particular, or in the rows (a click's)
		const free = !el || el === document.body || root.contains(el);
		if ((d === 'left' || d === 'right') && free && heroEl && onScreen(heroEl)) {
			e.preventDefault();
			go(d === 'left' ? -1 : 1);
		}
	}
	const rows = () => [...(root?.querySelectorAll<HTMLElement>('.scroller') ?? [])].filter((r) => r.querySelector('.card, .tile'));
	function move(from: HTMLElement, d: Direction) {
		if (d === 'left' || d === 'right') {
			const to = (d === 'left' ? from.previousElementSibling : from.nextElementSibling) as HTMLElement | null;
			if (to) show(to);
			return;
		}
		const all = rows();
		const n = all.indexOf(from.parentElement as HTMLElement) + (d === 'up' ? -1 : 1);
		if (n < 0) {
			const hit = heroEl?.querySelector<HTMLElement>('.hit');
			if (hit) show(hit);
			return;
		}
		const r = from.getBoundingClientRect();
		if (all[n]) enter(all[n], r.left + r.width / 2);
	}
	// into a row: its poster nearest across from x (of those in view; -Infinity: the first)
	function enter(row: HTMLElement | undefined, x: number) {
		if (!row) return;
		const box = row.getBoundingClientRect();
		const its = [...row.children].filter((c) => c.matches('.card, .tile')) as HTMLElement[];
		const inView = its.filter((c) => {
			const r = c.getBoundingClientRect();
			return r.right > box.left + 8 && r.left < box.right - 8;
		});
		const from = inView.length ? inView : its;
		const mid = (c: HTMLElement) => {
			const r = c.getBoundingClientRect();
			return r.left + r.width / 2;
		};
		const to = from.reduce((a, c) => (Math.abs(mid(c) - x) < Math.abs(mid(a) - x) ? c : a), from[0]);
		if (to) show(to);
	}
	// focused and scrolled into view: clear of its row's ‹ › and of the top bar
	function show(el: HTMLElement) {
		el.focus({ preventScroll: true });
		const behavior = still() ? 'auto' : 'smooth';
		const row = el.parentElement;
		if (row?.classList.contains('scroller')) {
			const r = el.getBoundingClientRect();
			const b = row.getBoundingClientRect();
			const dx = r.left < b.left + CLEAR ? r.left - b.left - CLEAR : r.right > b.right - CLEAR ? r.right - b.right + CLEAR : 0;
			if (dx) row.scrollBy({ left: dx, behavior });
		}
		const top = (document.querySelector('header')?.getBoundingClientRect().bottom ?? 0) + 16;
		const r = el.getBoundingClientRect();
		const dy = r.top < top ? r.top - top : r.bottom > window.innerHeight - 16 ? r.bottom - window.innerHeight + 16 : 0;
		if (dy) window.scrollBy({ top: dy, behavior });
	}
</script>

<svelte:window onmessage={heard} onscroll={onScroll} onresize={onScroll} onkeydown={keyed} />

{#snippet arrows()}
	<!-- as the slideshow's: round, see-through, a thin chevron -->
	<button type="button" class="nav prev" aria-label={tx.explore_left} onpointerenter={closePreview} onclick={(e) => slide(e, -1)}>
		<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
	</button>
	<button type="button" class="nav next" aria-label={tx.explore_right} onpointerenter={closePreview} onclick={(e) => slide(e, 1)}>
		<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
	</button>
{/snippet}

{#snippet trailerButton(i: Item, cls: string)}
	{#if offYouTube[trailerKey(i)]}
		<a class="button {cls}" href="https://www.youtube.com/watch?v={offYouTube[trailerKey(i)]}" target="_blank" rel="noopener noreferrer">▶ {tx.watch_on_youtube} ↗</a>
	{:else}
		<button type="button" class={cls} onclick={() => playTrailer(i)}>▶ {playsMusic(i) ? 'YouTube' : tx.trailer}</button>
	{/if}
{/snippet}

<!-- where there's room for words (the banner, a poster's card): its status as icon and
     words (a phone: the icon), as on Add's results; else downloadable now, in violet. On the
     second line, after its year, genre and rating -->
<!-- (the banner: the icon and words; a poster's card, narrow: the icon alone) -->
{#snippet statusLine(i: Item, icon = false)}
	{@const s = status(i)}
	{@const r = s ? null : readyOf(i)}
	{#if s && TONES.includes(s.tone)}<span class="status-line small"><StatusMark tone={s.tone as StatusTone} label={s.label} {icon} /></span>
	{:else if r}<span class="status-line small"><StatusMark tone="ready" label={tx.ready_downloadable} detail={readyDetail(r)} {icon} /></span>{/if}
{/snippet}

{#snippet card(i: Item)}
	{@const s = status(i)}
	<button type="button" class="card" onclick={() => pick(i)} onfocus={(e) => focused(e, i)} onblur={blurred} aria-label={name(i)} use:dated={i}>
		<span class="pic" role="presentation" onpointerenter={(e) => rest(e, i)} onpointerleave={leave} use:readyWatch={s ? null : watchOf(i)}>
			<Cover src={poster(i)} name={name(i)} fill />
			{#if s && TONES.includes(s.tone)}<span class="chip {s.tone}" title={s.label} aria-label={s.label}><StatusIcon tone={s.tone as StatusTone} /></span>
			{:else}<ReadyMark mark={readyOf(i)} size="1.55rem" inset="0.4rem" />{/if}
		</span>
		<span class="name">{name(i)}</span>
		<span class="meta muted">{meta(i)}</span>
	</button>
{/snippet}

{#snippet row(r: Row)}
	<section class="row-wrap" class:square={r.square} aria-label={r.name}>
		<h3 class="row-name">
			{#if r.logo}<img use:loads class="logo" src={r.logo} alt="" />{/if}{r.name}
			{#if r.action?.href}<a class="row-action small" href={r.action.href}>{r.action.label}</a>
			{:else if r.action?.run}<button type="button" class="link row-action small" onclick={r.action.run}>{r.action.label}</button>{/if}
		</h3>
		<div class="track" use:ends>
			<div class="scroller" use:dragScroll data-place="row:{r.key}:{r.name}" use:placed={`row:${r.key}:${r.name}`}>{#each r.items as i (i.key)}{@render card(i)}{/each}</div>
			{@render arrows()}
		</div>
	</section>
{/snippet}

{#snippet tiles(list: Tile[], label: string, moods: boolean)}
	<section class="row-wrap" aria-label={label}>
		<h3 class="row-name">{label}</h3>
		<div class="track tiles-track" use:ends>
			<div class="scroller tiles" use:dragScroll data-place="tiles:{moods ? 'moods' : 'genres'}" use:placed={`tiles:${moods ? 'moods' : 'genres'}`}>
				{#each list as g (g.key)}
					<button type="button" class="tile" class:mood={moods} data-mood={g.mood || null} onclick={() => openTile(g)}>
						{#if g.picture}<img use:loads src={g.picture} alt="" loading="lazy" />{/if}
						<span>{g.name}</span>
					</button>
				{/each}
			</div>
			{@render arrows()}
		</div>
	</section>
{/snippet}

{#if error}
	<p class="notice error small">{error}</p>
{:else if !data}
	{#if slow}<p class="muted small slow" role="status">{tx.explore_slow}</p>{/if}
	<div class="hero ghost" aria-hidden="true"></div>
	<div class="ghost-row" aria-hidden="true">{#each Array(7) as _, n (n)}<span></span>{/each}</div>
{:else}
	<div class="explore" class:square={data.square} bind:this={root} data-own-keys>
	{#if genre}
		<div class="genre-head">
			<button type="button" class="link" onclick={closeTile}>‹ {tx.explore_back}</button>
			<h3>{genre.name}</h3>
		</div>
		{#if genreItems === null}
			<div class="ghost-row" aria-hidden="true">{#each Array(7) as _, n (n)}<span></span>{/each}</div>
		{:else if !genreItems.length}
			<p class="muted small">{tx.nothing_to_show_now}</p>
		{:else}
			<div data-poster-grid class="grid">{#each genreItems as i (i.key)}{@render card(i)}{/each}</div>
			{#if !tileEnd}
				<div class="ghost-row more" aria-hidden="true" use:sentinel>{#each Array(7) as _, n (n)}<span></span>{/each}</div>
			{/if}
		{/if}
		<!-- back to the top of this page (the row arrows' look, pointing up): shown once it's
		     scrolled down, faded out (not clickable, not tabbable) near the top -->
		<button type="button" class="to-top" class:shown={scrolledDown} onclick={toTop} aria-label={tx.back_to_top} title={tx.back_to_top} tabindex={scrolledDown ? 0 : -1} aria-hidden={!scrolledDown}>
			<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 15l6-6 6 6" /></svg>
		</button>
	{:else}
	{#if who}<PersonHead person={who} />{:else if artist && artistHead}<PersonHead person={artistHead} mbid={artist} />{/if}
	{#if musicArtist}<BandPeople mbid={musicArtist} as="h3" />{/if}
	{#if hero}
		{@const w = wide(hero)}
		<section class="hero" class:tall={!w} class:square-hero={!w && data.square} aria-label={data.rows[0]?.name} bind:this={heroEl} use:swipe={go} onpointerenter={() => (resting = true)} onpointerleave={() => (resting = false)}>
			<!-- one title to the next: the new picture fades in over the last one, which stays
			     until it's covered (no dip to black); the new words fade in (the last ones go at
			     once: one title on the banner, to read and for a screen reader) -->
			{#key hero.key}
				<div class="pictures" out:stay>
					{#if w}<img use:loads class="backdrop" src={w} alt="" crossorigin={w.startsWith('https://i.ytimg.com/') ? 'anonymous' : undefined} onload={trim} onerror={smaller} />
					{:else}
						<!-- no wide picture (films without a TMDB key, albums, books): its poster (or
						     cover), over a blurred copy -->
						<!-- (music: the artist's wide picture behind it, where fanart.tv has one) -->
						{#if heroWide[hero.key]}<img use:loads class="backdrop" src={heroWide[hero.key]} alt="" />
						{:else}<img use:loads class="backdrop blurred" src={big(hero)} alt="" />{/if}
						<img use:loads class="hero-poster" src={big(hero)} alt="" />
					{/if}
				</div>
			{/key}
			<div class="shade"></div>
			<!-- the whole banner opens it (its page, or Add's dialog); its trailer and dots above -->
			<button type="button" class="hit" aria-label={titleId(hero) && !requesting ? tx.explore_open : name(hero)} onclick={() => openItem(hero)}></button>
			{#key hero.key}
			<div class="copy">
				<h3 use:readyWatch={watchOf(hero)}>{name(hero)}</h3>
				<!-- its facts and its status on one line (the title above, alone) -->
				{#if heroFacts(hero) || hasStatus(hero)}<div class="facts-line">{#if heroFacts(hero)}<p class="facts">{heroFacts(hero)}</p>{/if}{@render statusLine(hero)}</div>{/if}
				{#if about(hero)}<p class="about">{about(hero)}</p>{/if}
				{#if (hero.video || playsMusic(hero)) && (heroTrailer(hero) || offYouTube[trailerKey(hero)])}
					<div class="buttons">
						{@render trailerButton(hero, '')}
					</div>
				{/if}
			</div>
			{/key}
			{#if data.hero.length > 1}
				<div class="dots">
					{#each data.hero as h, n (h.key)}<button type="button" class:on={n === at} aria-label={name(h)} onclick={() => (at = n)}></button>{/each}
				</div>
			{/if}
		</section>
	{/if}

	<!-- what's in the library of this type (as the Library page shows it), first -->
	{#if libraryRow.length}{@render row({ key: 'library', name: tx.person_in_library, logo: null, items: libraryRow })}{/if}
	{@render afterLibrary?.()}
	{#each shownRows as r, n (`${r.key}:${r.name}:${n}`)}
		{@render row(r)}
		<!-- genres after the first row; moods after the second (or the genres, with one row) -->
		{#if n === 0 && data.genres.length}{@render tiles(data.genres, tx.explore_genres, false)}{/if}
		{#if n === Math.min(1, data.rows.length - 1) && data.moods.length}{@render tiles(data.moods, tx.explore_moods, true)}{/if}
	{/each}
	{#if data.credit}<p class="credit muted small">{data.credit}</p>{/if}
	{/if}
	</div>
{/if}

{#if preview}
	{@const i = preview.item}
	{@const w = wide(i)}
	<div class="preview" data-poster-overlay class:square={data?.square} style:left="{preview.left}px" style:top="{preview.top}px" style:width="{preview.width}px" role="dialog" aria-label={name(i)} tabindex="-1" onpointerleave={leave}>
		<div class="screen">
			{#if w}<img use:loads src={w} alt="" crossorigin={w.startsWith('https://i.ytimg.com/') ? 'anonymous' : undefined} onload={trim} onerror={smaller} />
			{:else if poster(i)}<img use:loads class="blurred" src={poster(i)} alt="" /><img use:loads class="mini" src={poster(i)} alt="" />{/if}
			{#if preview.video}
				<iframe bind:this={player} class:shown={preview.playing} src={embed(preview.video, preview.from)} title={playsMusic(i) ? name(i) : tx.trailer} allow="autoplay; encrypted-media" referrerpolicy="strict-origin-when-cross-origin" onload={listen}></iframe>
			{/if}
			{#if preview.playing}
				<button type="button" class="sound" aria-label={preview.muted ? tx.sound_on : tx.sound_off} title={preview.muted ? tx.sound_on : tx.sound_off} onclick={() => speaker(preview!.muted)}>
					<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 5 6 9H3v6h3l5 4z" />{#if preview.muted}<path d="m22 9-6 6M16 9l6 6" />{:else}<path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13" />{/if}</svg>
				</button>
			{/if}
		</div>
		<!-- the whole card opens it (as the banner); its trailer and sound buttons above -->
		<button type="button" class="hit" aria-label={titleId(i) && !requesting ? tx.explore_open : name(i)} onclick={() => openItem(i)}></button>
		<div class="p-body">
			<strong>{name(i)}</strong>
			{#if meta(i) || hasStatus(i)}<div class="facts-line">{#if meta(i)}<span class="muted small">{meta(i)}</span>{/if}{@render statusLine(i, true)}</div>{/if}
			{#if partOf(i)}<p class="small p-part">{tx.person_as(partOf(i))}</p>{/if}
			{#if about(i)}<p class="small p-about">{about(i)}</p>{/if}
			<!-- (once it plays: hidden, its room kept, so the card doesn't shrink from under the
			     pointer: it would close, open again, play, shrink, ... over and over) -->
			{#if (i.video || playsMusic(i)) && (hasTrailer[trailerKey(i)] || offYouTube[trailerKey(i)])}
				<div class="buttons" class:held={preview.playing} aria-hidden={preview.playing || undefined}>
					{@render trailerButton(i, 'small')}
				</div>
			{/if}
		</div>
	</div>
{/if}

<TrailerViewer bind:trailers={playing} />

<style>
	/* the banner: one title's wide picture, its name and buttons over the darker side */
	.hero {
		position: relative;
		overflow: hidden;
		border-radius: 14px;
		/* (the pictures' own shape, as tall as most of the window: little of them cut) */
		width: 100%; /* (a short window limits its height, never its width) */
		aspect-ratio: 16 / 9;
		min-height: 17rem;
		max-height: 80svh;
		background: var(--surface-2);
		margin: 0.25rem 0 1.75rem;
	}
	.blurred {
		filter: blur(28px) brightness(0.55);
		transform: scale(1.2);
	}
	.hero-poster {
		position: absolute;
		right: clamp(1.25rem, 5vw, 3.5rem);
		top: 50%;
		transform: translateY(-50%);
		height: 80%;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border-radius: 10px;
		box-shadow: 0 14px 36px rgb(0 0 0 / 0.5);
	}
	.hero.ghost {
		animation: pulse 1.4s ease-in-out infinite;
	}
	.slow {
		margin: 0 0 0.5rem;
	}
	.backdrop {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: cover;
		/* (cut mostly from the bottom: heads and faces sit high in most stills) */
		object-position: center 25%;
	}
	/* a title's pictures: each new one fades in over the last (which is kept as long: FADE) */
	.pictures {
		position: absolute;
		inset: 0;
		animation: fade 0.9s ease;
	}
	/* its words: the new ones fade in */
	.copy {
		animation: fade 0.5s ease;
	}
	@media (prefers-reduced-motion: reduce) {
		.pictures,
		.copy {
			animation: none;
		}
	}
	.shade {
		position: absolute;
		inset: 0;
		background: linear-gradient(90deg, rgb(0 0 0 / 0.82) 0%, rgb(0 0 0 / 0.55) 40%, rgb(0 0 0 / 0) 75%),
			linear-gradient(0deg, rgb(0 0 0 / 0.55), rgb(0 0 0 / 0) 45%);
	}
	.hit {
		all: unset;
		position: absolute;
		inset: 0;
		cursor: pointer;
	}
	/* (a tap area, not a button to look at: no hover background, the app's buttons' grey) */
	.hit:hover:not(:disabled),
	.hit:active:not(:disabled) {
		background: transparent;
	}
	.hit:focus-visible {
		outline: 2px solid var(--accent);
		outline-offset: -3px;
		border-radius: inherit;
	}
	.copy {
		pointer-events: none; /* (taps go to the banner; its trailer button takes its own) */
		position: absolute;
		left: clamp(1rem, 4vw, 2.5rem);
		bottom: clamp(1rem, 4vw, 2.25rem);
		max-width: min(32rem, 80%);
		color: #fff;
		display: grid;
		gap: 0.5rem;
	}
	.copy h3 {
		margin: 0;
		font-size: clamp(1.5rem, 3.6vw, 2.6rem);
		line-height: 1.05;
		text-wrap: balance;
	}
	.status-line {
		display: inline-flex;
		align-items: center;
	}
	.facts-line {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		column-gap: 0.6rem;
		row-gap: 0.25rem;
	}
	.facts {
		margin: 0;
		opacity: 0.85;
		font-size: 0.9rem;
	}
	.about {
		margin: 0;
		font-size: 0.92rem;
		opacity: 0.9;
		display: -webkit-box;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	.copy .buttons,
	.p-body .buttons {
		pointer-events: auto;
	}
	/* a card that opens: lifted a little under the pointer (as the posters) */
	.preview:has(> .hit:hover) {
		border-color: color-mix(in srgb, var(--accent) 55%, var(--border));
	}
	.p-body .buttons.held {
		visibility: hidden;
	}
	.buttons {
		display: flex;
		align-items: center;
		column-gap: 0.75rem;
		row-gap: 0.5rem;
		flex-wrap: wrap;
		margin-top: 0.25rem;
	}
	.copy .buttons button:not(.primary),
	.copy .buttons a.button {
		background: rgb(255 255 255 / 0.16);
		border-color: rgb(255 255 255 / 0.3);
		color: #fff;
		backdrop-filter: blur(6px);
	}
	.dots {
		position: absolute;
		right: 1rem;
		bottom: 1rem;
		display: flex;
		gap: 0.4rem;
	}
	.dots button {
		width: 0.55rem;
		height: 0.55rem;
		min-height: 0;
		padding: 0;
		border-radius: 50%;
		border: 0;
		background: rgb(255 255 255 / 0.4);
	}
	.dots button.on {
		background: #fff;
	}
	/* rows that scroll sideways; ‹ › at their ends with a mouse */
	.row-wrap {
		position: relative;
		margin-bottom: 1.75rem;
	}
	.row-name {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		margin: 0 0 0.85rem;
		font-size: 1.1rem;
		line-height: 1.3;
	}
	/* (a row's own link: a person's artist page, or Add's dialog for them) */
	.row-action {
		margin-left: auto;
		font-weight: 400;
		white-space: nowrap;
	}
	.logo {
		width: 1.4rem;
		height: 1.4rem;
		border-radius: 5px;
	}
	.scroller {
		display: grid;
		grid-auto-flow: column;
		grid-auto-columns: clamp(7.25rem, 22vw, 9.75rem);
		gap: 0.75rem;
		overflow-x: auto;
		scroll-snap-type: x proximity;
		scrollbar-width: none;
		/* room for a poster to grow into (a scrolling row cuts off what's past its edges) */
		padding: 1.4rem 0.6rem 0.4rem;
		margin: -1.4rem -0.6rem -0.15rem;
		scroll-padding-inline: 0.6rem;
	}
	.scroller::-webkit-scrollbar {
		display: none;
	}
	/* dragged with a mouse: it follows the pointer exactly (no snapping, no selecting) */
	.scroller:global(.dragging) {
		scroll-snap-type: none;
		cursor: grabbing;
		user-select: none;
	}
	.hero {
		touch-action: pan-y; /* (a sideways swipe is the banner's; up and down scroll the page) */
		user-select: none;
	}
	/* ‹ ›: the slideshow's buttons (round, see-through, a thin chevron), on the middle of
	   the posters; a mouse's only, and not the way the row can't go */
	.track {
		position: relative;
	}
	.nav {
		position: absolute;
		top: calc(50% - 1.3rem); /* (the middle of the posters, above their names) */
		transform: translateY(-50%);
		z-index: 45; /* (above a poster's preview: always there to click) */
		width: 44px;
		height: 44px;
		min-height: 0;
		padding: 0;
		border: none;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		background: rgb(0 0 0 / 0.4);
		color: #fff;
		cursor: pointer;
		opacity: 0;
		transition:
			opacity 0.15s,
			background 0.15s;
	}
	.tiles-track .nav {
		top: 50%;
	}
	.nav:hover:not(:disabled) {
		background: rgb(0 0 0 / 0.6);
	}
	/* (the app's button hover, a grey background, isn't for posters, tiles or the dots) */
	.card:hover:not(:disabled),
	.tile:hover:not(:disabled) {
		background: none;
	}
	.dots button:hover:not(:disabled) {
		background: rgb(255 255 255 / 0.7);
	}
	.nav:focus-visible {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
		opacity: 1;
	}
	.prev {
		left: 0.6rem;
	}
	.next {
		right: 0.6rem;
	}
	@media (hover: hover) and (pointer: fine) {
		.track:hover .nav,
		.track:global([data-previewing]) .nav {
			opacity: 1;
		}
	}
	.track:global([data-start]) .prev,
	.track:global([data-end]) .next {
		display: none;
	}
	@media not ((hover: hover) and (pointer: fine)) {
		.nav {
			display: none;
		}
	}
	.card {
		all: unset;
		display: grid;
		align-content: start;
		gap: 0.3rem;
		cursor: pointer;
		scroll-snap-align: start;
		min-width: 0;
	}
	.card:focus-visible .pic {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	.pic {
		position: relative;
		aspect-ratio: 2 / 3;
		border-radius: 8px;
		overflow: hidden;
		transition:
			transform 0.18s ease,
			box-shadow 0.18s ease;
	}
	/* the pointer on a poster: it grows past its place (over its neighbours, past the row's
	   edges: the rows leave room for it) */
	@media (hover: hover) and (pointer: fine) {
		.card:has(.pic:hover) {
			position: relative;
			z-index: 3;
		}
		.pic:hover {
			transform: scale(1.08);
			box-shadow: 0 2px 12px rgb(0 0 0 / 0.3);
		}
	}
	/* its status: the Library's chip, the same size, place and colours */
	.chip {
		position: absolute;
		top: 0.4rem;
		right: 0.4rem;
		width: 1.55rem;
		height: 1.55rem;
		border-radius: 50%;
		display: grid;
		place-items: center;
		font-size: 0.8rem;
		font-weight: 800;
		background: color-mix(in srgb, var(--surface) 85%, transparent);
		border: 1px solid var(--border);
		backdrop-filter: blur(4px);
		color: var(--muted);
	}
	.chip.acquired,
	.chip.inplex {
		color: var(--ok);
	}
	.chip.waiting {
		color: var(--warn); /* (your move) */
	}
	.chip.missing {
		color: var(--accent); /* (Fetchbox is on it, as downloading) */
	}
	.chip.downloading {
		color: var(--accent);
	}
	.chip > :global(svg.status-icon) {
		width: 0.95rem;
		height: 0.95rem;
	}
	.name {
		margin-top: 0.45rem; /* (clear of its poster grown on hover) */
		font-size: 0.85rem;
		line-height: 1.3;
		font-weight: 600;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* one line, cut with "…" (the rating, last, first; the whole line on hover or a hold);
	   its height kept while a movie's dates are read */
	.meta {
		font-size: 0.75rem;
		line-height: 1.3;
		margin-top: -0.15rem;
		min-height: 1.3em;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* genre tiles: a wide picture, its name in big letters */
	.scroller.tiles {
		grid-auto-columns: clamp(10rem, 40vw, 13.5rem);
	}
	.tile {
		all: unset;
		position: relative;
		aspect-ratio: 16 / 9;
		border-radius: 8px;
		overflow: hidden;
		cursor: pointer;
		background: var(--surface-2);
		scroll-snap-align: start;
	}
	.tile img {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: cover;
		object-position: center 30%;
		filter: brightness(0.55);
		transition: transform 0.2s;
	}
	.tile span {
		position: absolute;
		left: 0.7rem;
		bottom: 0.55rem;
		right: 0.7rem;
		color: #fff;
		font-weight: 800;
		font-size: 1.05rem;
		letter-spacing: 0.04em;
		text-transform: uppercase;
		text-shadow: 0 1px 6px rgb(0 0 0 / 0.6);
	}
	.tile:focus-visible {
		outline: 2px solid var(--accent);
	}
	/* mood tiles: the picture under the mood's own colour, its name as said */
	.tile.mood {
		--tint: #5b6cd6;
	}
	.tile[data-mood='cozy'] {
		--tint: #d98a2b;
	}
	.tile[data-mood='funny'] {
		--tint: #d4b21c;
	}
	.tile[data-mood='romantic'],
	.tile[data-mood='feel_good'] {
		--tint: #d8527f;
	}
	.tile[data-mood='thrilling'],
	.tile[data-mood='heavy'] {
		--tint: #c23b2f;
	}
	.tile[data-mood='spooky'] {
		--tint: #7a3fc2;
	}
	.tile[data-mood='mind_bending'] {
		--tint: #1f9e95;
	}
	.tile[data-mood='epic'] {
		--tint: #2f6fd1;
	}
	.tile[data-mood='true_stories'] {
		--tint: #5f8a4a;
	}
	.tile[data-mood='chill'] {
		--tint: #2b9fc7;
	}
	.tile[data-mood='party'] {
		--tint: #c23bb3;
	}
	.tile[data-mood='focus'] {
		--tint: #4b4fb8;
	}
	.tile.mood img {
		filter: brightness(0.75) saturate(0.85);
	}
	.tile.mood::after {
		content: '';
		position: absolute;
		inset: 0;
		background: linear-gradient(
			135deg,
			color-mix(in srgb, var(--tint) 88%, transparent) 0%,
			color-mix(in srgb, var(--tint) 45%, transparent) 55%,
			rgb(0 0 0 / 0.3) 100%
		);
	}
	.tile.mood span {
		z-index: 1;
		top: 0.7rem;
		bottom: auto;
		text-transform: none;
		letter-spacing: 0;
		font-size: 1.15rem;
		line-height: 1.2;
	}
	/* music: square covers */
	.square .pic {
		aspect-ratio: 1 / 1;
	}
	.square .scroller:not(.tiles) {
		grid-auto-columns: clamp(8rem, 26vw, 10.5rem);
	}
	.square .grid {
		grid-template-columns: repeat(auto-fill, minmax(8rem, 1fr));
	}
	.hero.square-hero .hero-poster,
	.preview.square .mini {
		aspect-ratio: 1 / 1;
	}
	@media (hover: hover) and (pointer: fine) {
		.tile:hover img {
			transform: scale(1.05);
		}
	}
	.grid {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(7.25rem, 1fr));
		gap: 1rem 0.75rem;
	}
	.ghost-row.more {
		margin-top: 1rem;
	}
	.square .ghost-row span {
		aspect-ratio: 1 / 1;
	}
	/* back to top: the row arrows' button (round, see-through, a thin chevron), fixed at the
	   bottom right, clear of a phone's home bar; fades in and out; above a notice at the
	   bottom when there's one */
	.to-top {
		position: fixed;
		right: max(1rem, env(safe-area-inset-right, 0px));
		bottom: max(1.25rem, calc(env(safe-area-inset-bottom, 0px) + 0.75rem));
		z-index: 30;
		width: 44px;
		height: 44px;
		min-height: 0;
		padding: 0;
		border: none;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		background: rgb(0 0 0 / 0.4);
		color: #fff;
		cursor: pointer;
		opacity: 0;
		visibility: hidden;
		transform: translateY(0.5rem);
		transition:
			opacity 0.2s ease,
			transform 0.2s ease,
			visibility 0.2s,
			background 0.15s,
			bottom 0.2s ease;
	}
	.to-top.shown {
		opacity: 1;
		visibility: visible;
		transform: none;
	}
	.to-top:hover:not(:disabled) {
		background: rgb(0 0 0 / 0.6);
	}
	.to-top:focus-visible {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	:global(body:has(.toast)) .to-top {
		bottom: max(5rem, calc(env(safe-area-inset-bottom, 0px) + 4.5rem));
	}
	@media (prefers-reduced-motion: reduce) {
		.to-top {
			transition: none;
		}
	}
	.genre-head {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		margin: 0.25rem 0 1rem;
	}
	.genre-head h3 {
		margin: 0;
	}
	.credit {
		margin: -0.5rem 0 0;
	}
	/* the preview over the page */
	.preview {
		position: fixed;
		z-index: 40;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: 12px;
		overflow: hidden;
		box-shadow: 0 18px 40px rgb(0 0 0 / 0.45);
		animation: grow 0.16s ease;
	}
	.screen {
		position: relative;
		aspect-ratio: 16 / 9;
		background: #000;
	}
	.screen {
		overflow: hidden;
	}
	.screen .mini {
		position: absolute;
		left: 50%;
		top: 50%;
		width: auto;
		height: 82%;
		aspect-ratio: 2 / 3;
		transform: translate(-50%, -50%);
		border-radius: 6px;
	}
	.screen iframe {
		position: absolute;
		inset: 0;
		opacity: 0;
		transition: opacity 0.3s;
	}
	.screen iframe.shown {
		opacity: 1;
	}
	/* the still picture, once the trailer has faded in over it: hidden (the player is drawn
	   a fraction of a pixel short of the box, and the picture's edge showed as a line) */
	.screen:has(iframe.shown) img {
		visibility: hidden;
		transition: visibility 0s 0.3s;
	}
	.sound {
		position: absolute;
		right: 0.5rem;
		top: 0.5rem; /* (clear of YouTube's own title, buttons and logo) */
		z-index: 2; /* (above the card's tap) */
		display: grid;
		place-items: center;
		width: 2rem;
		height: 2rem;
		min-height: 0;
		padding: 0;
		border-radius: 50%;
		border: 0;
		background: rgb(0 0 0 / 0.6);
		color: #fff;
	}
	.sound:hover {
		background: rgb(0 0 0 / 0.8);
	}
	.screen iframe,
	.screen img {
		width: 100%;
		height: 100%;
		border: 0;
		object-fit: cover;
		display: block;
	}
	.p-body {
		position: relative; /* (above the card's tap: its trailer button takes its own) */
		pointer-events: none;
		display: grid;
		gap: 0.3rem;
		padding: 0.7rem 0.85rem 0.85rem;
	}
	.p-about {
		margin: 0;
		display: -webkit-box;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	.ghost-row {
		display: flex;
		gap: 0.75rem;
		overflow: hidden;
	}
	.ghost-row span {
		flex: none;
		width: 9rem;
		aspect-ratio: 2 / 3;
		border-radius: 8px;
		background: var(--surface-2);
		animation: pulse 1.4s ease-in-out infinite;
	}
	@keyframes pulse {
		50% {
			opacity: 0.5;
		}
	}
	@keyframes fade {
		from {
			opacity: 0;
		}
	}
	@keyframes grow {
		from {
			opacity: 0;
			transform: scale(0.96);
		}
	}
	/* the poster banner: its words beside the poster */
	.hero.tall .copy {
		max-width: min(32rem, calc(100% - 14rem));
	}
	/* phones: the banner taller, its words a little smaller, rows closer */
	@media (max-width: 640px) {
		.hero {
			aspect-ratio: auto;
			height: min(26rem, 118vw);
			max-height: none;
			margin-bottom: 1.5rem;
		}
		.hero.tall .copy {
			max-width: none;
		}
		.hero-poster {
			top: 1.25rem;
			right: auto;
			left: 50%;
			transform: translateX(-50%);
			height: 45%;
		}
		/* music: its square cover large (most of the width), the banner taller to fit it
		   above the words */
		.hero.square-hero {
			height: min(33rem, 145vw);
		}
		.hero.square-hero .hero-poster {
			height: 54%;
		}
		.row-wrap {
			margin-bottom: 1.4rem;
		}
		.row-name {
			font-size: 1.02rem;
		}
		.shade {
			background: linear-gradient(0deg, rgb(0 0 0 / 0.88) 0%, rgb(0 0 0 / 0.5) 45%, rgb(0 0 0 / 0) 75%);
		}
		.copy {
			max-width: none;
			right: 1rem;
		}
		.dots {
			top: 0.9rem;
			bottom: auto;
		}
	}
</style>
