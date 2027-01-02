<script lang="ts">
	import { artistPhoto, takeArtistPhotos } from '#lib/artistPhotos.svelte.ts';
	import { sameSearch } from '#lib/sameSearch.ts';
	import { titleStatus } from '#lib/titleStatus.ts';
	import Related, { type RelatedPick } from '#lib/Related.svelte';
	import { modalHistory } from '#lib/modalHistory.svelte.ts';
	import { loadFound, local } from '#lib/i18n/found.svelte.ts';
	import { localUrl } from '#lib/i18n/links.ts';
	import { i18n, tx } from '#lib/i18n/index.svelte.ts';
	// Explore: a requester's Add page. The same search, Trending and cards; "Request"
	// instead of "Add", and the same choices (quality, which episodes or albums, when to
	// start searching), plus how long to keep it and a note for the admin.
	import { ApiError, get, post, type S } from '#lib/api.ts';
	import Cover from '#lib/Cover.svelte';
	import ResultCard from '#lib/ResultCard.svelte';
	import { albumMark, artistMark, loadReady, videoMark } from '#lib/ready.svelte.ts';
	import ReleaseDates from '#lib/ReleaseDates.svelte';
	import SaveFiles from '#lib/SaveFiles.svelte';
	import Trending from '#lib/Trending.svelte';
	import { session } from '#lib/session.svelte.ts';
	import { untrack } from 'svelte';
	import { pushState } from '$app/navigation';
	import { page } from '$app/state';
	import { searchNow as searchTop, topSearch, type Pick } from '#lib/topSearch.svelte.ts';
	import { rememberSearch } from '#lib/searchHistory.svelte.ts';
	import { GROUP_SHOWN, SETTLE_MS, bestOf, listOf, matchOf, musicOf, rankGroups, settledOrder } from '#lib/searchEverything.ts';

	// movie, series, music, or a plugin's media kind (comics, books): found with its own
	// search, kept for some days or for good
	type Kind = string;
	const CORE = ['movie', 'series', 'music'];
	const isPlugin = (k: Kind) => !CORE.includes(k);
	let hits = $state<S['PluginHit'][] | null>(null);
	const MODES: [string, string][] = $derived([
		['all', tx.import_mode_all],
		['future', tx.import_mode_future],
		['first_season', tx.first_season],
		['latest_season', tx.latest_season_opt]
	]);
	const AVAIL: [string, string][] = $derived([
		['released', tx.when_released],
		['in_cinemas', tx.when_in_cinemas],
		['announced', tx.right_away]
	]);
	const ARTIST_MODES: [string, string][] = $derived([
		['all', tx.artist_all_albums],
		['future', tx.artist_new_albums],
		['latest', tx.artist_latest_album]
	]);

	let opts = $state<S['DiscoverOptions'] | null>(null);
	const KINDS: [Kind, string, string][] = $derived([
		['movie', tx.tab_movies, tx.noun_movies],
		['series', tx.tab_tv, tx.noun_shows],
		['music', tx.tab_music, tx.noun_artists],
		...(opts?.plugin_kinds ?? []).map((k): [Kind, string, string] => [k.id, k.name, k.plural.toLowerCase()])
	]);
	let kind = $state<Kind>('movie');
	let results = $state<S['TitleSummary'][] | null>(null);
	let artists = $state<S['ArtistFound'][] | null>(null);
	// music: songs and albums too, and which group answers the search best (as Add)
	let songs = $state<S['SongHit'][]>([]);
	let records = $state<S['RecordHit'][]>([]);
	let musicFirst = $state<'songs' | 'albums' | 'artists'>('songs');
	let busy = $state(false);
	let error = $state('');
	let toast = $state('');
	// what's here already (by "movie:438631"), what the media server has, what I've asked for
	let facts = $state(new Map<string, S['LibraryFact']>());
	let byId = $state(new Map<string, S['LibraryFact']>());
	let factsOf = $state(''); // the type whose library facts are read
	// what the media server has, by type (movies, shows); its name
	let serverIds = $state<Record<string, Set<number>>>({});
	let serverApp = $state('');
	const srv = (k: Kind, id: number | string | null | undefined) => typeof id === 'number' && !!serverIds[k]?.has(id);
	let mine = $state<S['RequestOut'][]>([]);

	$effect(() => {
		get<S['DiscoverOptions']>('/requests/options').then((o) => {
			opts = o;
			if (!o.kinds.includes(kind)) kind = (o.kinds[0] as Kind) ?? 'movie';
		});
		loadMine();
	});
	function loadMine() {
		get<S['RequestOut'][]>('/requests/mine')
			.then((r) => (mine = r))
			.catch(() => {});
	}
	// a type's library facts and what the media server has of it: the type shown's, and
	// every type's once everything's searched (each card says where it stands)
	function loadFacts(k: Kind) {
		get<S['LibraryFact'][]>('/requests/library', { kind: k })
			.then((got) => {
				const keyOf = (f: S['LibraryFact']) => (k === 'music' ? `music:${f.mbid}` : isPlugin(k) ? `${k}:${f.ref}` : `${k}:${f.tmdb_id}`);
				const f2 = new Map([...untrack(() => facts)].filter(([key]) => !key.startsWith(`${k}:`)));
				for (const f of got) f2.set(keyOf(f), f);
				facts = f2;
				const b2 = new Map([...untrack(() => byId)].filter(([, f]) => f.kind !== k));
				for (const f of got) b2.set(f.title_id, f);
				byId = b2;
				if (k === untrack(() => kind)) factsOf = k;
			})
			.catch(() => {});
		if (k === 'movie' || k === 'series')
			get<S['ServerHasOut']>('/requests/have', { kind: k })
				.then((h) => {
					serverApp = h.app;
					serverIds = { ...untrack(() => serverIds), [k]: new Set(h.tmdb_ids) };
				})
				.catch(() => {});
	}
	$effect(() => {
		const k = kind;
		untrack(() => loadFacts(k));
	});

	const open = (r: S['RequestOut']) => ['pending', 'approved'].includes(r.state);
	const asked = (k: string, id: number | string | null | undefined) =>
		mine.find((r) => open(r) && r.kind === k && (k === 'music' ? r.mbid === id : isPlugin(k) ? r.options.ref === id : r.tmdb_id === id));
	// what a card says, in the words used everywhere (Have it, Downloading, In Plex…)
	function cardState(k: Kind, id: number | string | null | undefined): { label: string; tone: string } | null {
		const r = asked(k, id);
		if (r?.state === 'pending') return { label: tx.requested, tone: 'upcoming' };
		const f = facts.get(`${k}:${id}`);
		// (held: added while the media server had it; In Plex while it still has it)
		if (f) return f.state.held && srv(k, id) ? { label: tx.in_app(serverApp), tone: 'inplex' } : shown(titleStatus(f.state));
		if (srv(k, id)) return { label: tx.in_app(serverApp), tone: 'inplex' };
		return null;
	}
	const here = (s: { tone: string } | null) => !!s && (s.tone === 'acquired' || s.tone === 'inplex');
	// in the library (any state) or on the media server: never a Downloadable arrow
	const owns = (k: Kind, id: number | string | null | undefined) =>
		facts.has(`${k}:${id}`) || srv(k, id);

	// ---- searching (as Add) -------------------------------------------------------------
	let seq = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;
	let searched = ''; // the words the results on screen are for
	async function run(query: string, k: Kind) {
		const n = ++seq;
		busy = true;
		error = '';
		// other words: the last search's results go at once (the same words: they stay)
		if (!sameSearch(query, searched)) {
			results = artists = null;
			hits = null;
			songs = [];
			records = [];
			searched = '';
		}
		try {
			if (isPlugin(k)) {
				const got = await get<S['PluginHit'][]>('/requests/plugin-search', { kind: k, q: query });
				if (n === seq) (hits = got), (searched = query);
			} else if (k === 'music') {
				const f = await get<S['MusicFound']>('/requests/music-find', { q: query });
				if (n === seq) {
					takeArtistPhotos(query, f, '/requests');
					artists = f.artists;
					songs = f.songs;
					records = f.albums;
					musicFirst = f.first;
					searched = query;
				}
			} else {
				const r = await get<S['TitleSummary'][]>('/discovery/search', { q: query, kind: k });
				if (n === seq) (results = r), (searched = query);
				if (n === seq) void loadFound(r);
			}
		} catch (e) {
			if (n === seq) error = e instanceof ApiError ? e.message : String(e);
		} finally {
			if (n === seq) busy = false;
		}
	}
	$effect(() => {
		const query = topSearch.q.trim();
		const k = kind;
		clearTimeout(timer);
		if (!query) {
			seq++;
			searched = '';
			results = artists = null;
			hits = null;
			songs = [];
			records = [];
			busy = false;
			return;
		}
		void timer;
		void k;
	});
	// A search made in the top bar's box (here, or "See all results" from another page):
	// searched here, once; one of its results chosen elsewhere: its Request dialog open
	$effect(() => {
		const g = topSearch.go;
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
		if (p.what === 'title') {
			const r = p.r;
			ask({ kind: r.kind === 'series' ? 'series' : 'movie', tmdb_id: r.tmdb_id, name: r.name, year: r.year, poster: r.poster_url, overview: r.overview, link: tmdbLink(r.kind, r.tmdb_id) });
		} else if (p.what === 'artist') ask({ kind: 'music', mbid: p.a.mbid, name: p.a.name, year: p.a.begin_year, poster: artistPhoto(p.a.mbid), link: `https://musicbrainz.org/artist/${p.a.mbid}` });
		else if (p.what === 'song') askRelease('song', p.s.title, p.s.artist, p.s.cover, { title: p.s.title, artist: p.s.artist, ...(p.s.isrc ? { isrc: p.s.isrc } : {}) });
		else if (p.what === 'album') askRelease('album', p.a.title, p.a.artist, p.a.cover, { title: p.a.title, artist: p.a.artist });
		else if (p.what === 'plugin') ask({ kind: p.kind, ref: p.hit.ref, name: p.hit.name, year: p.hit.year, poster: p.hit.poster_url, overview: p.hit.overview });
	}

	// ---- searching everything (the box above the types, on Enter; as Add's) -----------------
	// every type they may ask for, at once; grouped in the types' place until the box is
	// emptied; each group as it's answered, the best answer first; "See all": one type's
	type Everything = {
		q: string;
		movie: S['TitleSummary'][] | null;
		series: S['TitleSummary'][] | null;
		music: S['MusicFound'] | null; // (songs and albums: quick)
		musicArtists: S['MusicFound'] | null; // (artists: MusicBrainz, can take seconds)
		plugins: Record<string, S['PluginHit'][] | null>;
	};
	const EVERY = 'all';
	const NO_MUSIC: S['MusicFound'] = { artists: [], songs: [], albums: [], first: 'songs', photos: false, problem: null };
	let all = $state<Everything | null>(null);
	let seeAll = $state<string | null>(null);
	let kindBefore: Kind | null = null;
	let allSeq = 0;
	let placed = $state<string[] | null>(null);
	let artistsLate = $state(false);
	let settling: ReturnType<typeof setTimeout> | undefined;
	const may = (k: Kind) => !opts || opts.kinds.includes(k);
	function searchEverything(query: string) {
		const mine = ++allSeq;
		seq++;
		busy = false;
		error = '';
		if (!all) kindBefore = kind;
		// the same words again: what's shown stays while it's asked again; other words: cleared
		const again = !!all && sameSearch(query, all.q);
		if (seeAll) closeGroup();
		const kinds = (opts?.plugin_kinds ?? []).map((k) => k.id).filter(may);
		if (!again) {
			all = { q: query, movie: may('movie') ? null : [], series: may('series') ? null : [], music: may('music') ? null : NO_MUSIC, musicArtists: may('music') ? null : NO_MUSIC, plugins: Object.fromEntries(kinds.map((k) => [k, null])) };
			placed = null;
			artistsLate = false;
			clearTimeout(settling);
			settling = setTimeout(() => {
				if (mine === allSeq && all && !placed) placed = untrack(() => ranked);
			}, SETTLE_MS);
		}
		const now = () => mine === allSeq && all !== null;
		for (const k of ['movie', 'series', 'music', ...kinds]) if (may(k) && k !== kind) loadFacts(k);
		for (const k of ['movie', 'series'] as const)
			if (may(k))
				get<S['TitleSummary'][]>('/discovery/search', { q: query, kind: k })
					.catch(() => [])
					.then((got) => {
						if (!now()) return;
						const r = listOf<S['TitleSummary']>(got);
						all![k] = r;
						void loadFound(r);
					});
		if (may('music')) {
			get<S['MusicFound']>('/requests/music-find', { q: query, part: 'songs' })
				.catch(() => NO_MUSIC)
				.then((f) => now() && (all!.music = musicOf(f, NO_MUSIC)));
			get<S['MusicFound']>('/requests/music-find', { q: query, part: 'artists' })
				.catch(() => NO_MUSIC)
				.then((got) => {
					if (!now()) return;
					const f = musicOf(got, NO_MUSIC);
					takeArtistPhotos(query, f, '/requests');
					artistsLate = placed !== null && placed.includes('music');
					all!.musicArtists = f;
					if (seeAll === 'music') artists = f.artists;
				});
		}
		for (const k of kinds)
			get<S['PluginHit'][]>('/requests/plugin-search', { kind: k, q: query })
				.catch(() => [])
				.then((h) => now() && (all!.plugins[k] = listOf(h)));
	}
	const musicNow = $derived.by((): S['MusicFound'] | null => {
		const f = all?.music;
		const a = all?.musicArtists;
		if (!f && !a) return null;
		return { songs: f?.songs ?? [], albums: f?.albums ?? [], artists: a?.artists ?? [], first: a?.first === 'artists' ? 'artists' : (f?.first ?? 'songs'), photos: a?.photos ?? false, problem: null };
	});
	const kindName = (k: Kind) => KINDS.find((x) => x[0] === k)?.[1] ?? k;
	const kindPlural = (k: Kind) => KINDS.find((x) => x[0] === k)?.[2] ?? k;
	const stillOut = $derived.by(() => {
		if (!all) return [];
		const out: string[] = [];
		if (all.movie === null) out.push(kindPlural('movie'));
		if (all.series === null) out.push(kindPlural('series'));
		if (all.music === null || all.musicArtists === null) out.push(kindName('music').toLowerCase());
		for (const [k, h] of Object.entries(all.plugins)) if (h === null) out.push(kindPlural(k));
		return out;
	});
	// (what answers the words: a loose match isn't in the groups, "See all" has it)
	const titleMatch = (r: S['TitleSummary']) => matchOf(all?.q ?? '', r.name, r.original_name, local(r)?.name);
	const gotMovies = $derived((all?.movie ?? []).filter((r) => titleMatch(r) > 0));
	const gotShows = $derived((all?.series ?? []).filter((r) => titleMatch(r) > 0));
	const gotArtists = $derived((musicNow?.artists ?? []).filter((a) => matchOf(all?.q ?? '', a.name) > 0));
	const gotAlbums = $derived((musicNow?.albums ?? []).filter((r) => matchOf(all?.q ?? '', r.title, r.artist) > 0));
	const gotSongs = $derived((musicNow?.songs ?? []).filter((r) => matchOf(all?.q ?? '', r.title, r.artist) > 0));
	const gotHits = (k: string) => (all?.plugins[k] ?? []).filter((h) => matchOf(all?.q ?? '', h.name) > 0);
	const musicCount = $derived(musicNow ? musicNow.artists.length + musicNow.albums.length + musicNow.songs.length : 0);
	const ranked = $derived.by(() => {
		if (!all) return [];
		const q = all.q;
		const m = musicNow;
		return rankGroups([
			{ key: 'movie', score: gotMovies.length ? bestOf(gotMovies.map(titleMatch)) : -1 },
			{ key: 'series', score: gotShows.length ? bestOf(gotShows.map(titleMatch)) : -1 },
			{
				key: 'music',
				score:
					gotArtists.length || gotAlbums.length || gotSongs.length
						? Math.max(bestOf((m?.artists ?? []).map((a) => matchOf(q, a.name))), bestOf((m?.albums ?? []).map((r) => matchOf(q, r.title, r.artist))), bestOf((m?.songs ?? []).map((r) => matchOf(q, r.title, r.artist))))
						: -1
			},
			...Object.keys(all.plugins).map((k) => {
				const h = gotHits(k);
				return { key: k, score: h.length ? bestOf(h.map((x) => matchOf(q, x.name))) : -1 };
			})
		]);
	});
	const allBusy = $derived(stillOut.length > 0);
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
	const foundNothing = $derived(!!all && !allBusy && !groupOrder.length);
	// "See all": that type's whole search in the groups' place (Back: the groups again)
	function openGroup(k: Kind) {
		const a = all;
		if (!a) return;
		pushState('', { ...page.state, seeAll: k });
		seeAll = k;
		kind = k;
		window.scrollTo({ top: 0 });
		if (k === 'music') {
			const f = musicNow ?? NO_MUSIC;
			artists = f.artists;
			songs = f.songs;
			records = f.albums;
			musicFirst = f.first;
			results = null;
			hits = null;
		} else if (isPlugin(k)) {
			hits = a.plugins[k] ?? [];
			results = artists = null;
		} else {
			results = a[k as 'movie' | 'series'] ?? [];
			artists = hits = null;
		}
		searched = a.q;
	}
	function closeGroup() {
		seeAll = null;
		results = artists = null;
		hits = null;
		songs = [];
		records = [];
	}
	$effect(() => {
		const open = page.state.seeAll;
		untrack(() => {
			if (!open && seeAll) closeGroup();
		});
	});
	// the box emptied: the types back, as they were
	$effect(() => {
		if (topSearch.q.trim()) return;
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
			if (kindBefore) kind = kindBefore;
			kindBefore = null;
		});
	});

	// ---- requesting -------------------------------------------------------------------------
	// a song or an album (music), then where MusicBrainz says it comes from: what's asked for
	type Release = { what: 'song' | 'album'; artist: string; find: Record<string, string>; pick: S['PickOut'] | null; problem: string | null; token: number };
	type Pending = { kind: Kind; tmdb_id?: number; mbid?: string; ref?: string; name: string; year?: number | null; poster?: string | null; overview?: string; link?: string; release?: Release; inLibrary?: boolean };
	let clicks = 0;
	const askedRelease = (album: string, recording: string | null) =>
		mine.find((r) => open(r) && r.kind === 'music' && r.options.album_mbid === album && ((r.options.song as { recording?: string } | undefined)?.recording ?? null) === recording);
	function askRelease(what: 'song' | 'album', name: string, artist: string, cover: string | null, find: Record<string, string>) {
		if (blocked) {
			toast = blocked;
			return;
		}
		const token = ++clicks;
		ask({ kind: 'music', name, poster: cover, release: { what, artist, find, pick: null, problem: null, token } }, true);
		get<S['PickOut']>(what === 'song' ? '/requests/music-song' : '/requests/music-album', find)
			.then((pick) => {
				const p = pending;
				if (!p?.release || p.release.token !== token) return;
				p.release.pick = pick;
				p.mbid = pick.artist_mbid;
				p.year = pick.year;
				if (pick.have === 'album' || pick.have === 'song') p.release.problem = tx.already_here(name);
				else if (askedRelease(pick.album_mbid, pick.recording)) p.release.problem = tx.already_requested(name);
			})
			.catch((err) => {
				const p = pending;
				if (p?.release?.token === token) p.release.problem = err instanceof ApiError ? err.message : String(err);
			});
	}
	let pending = $state<Pending | null>(null);
	// its picture: an artist's, the photo MusicBrainz links them to (large, asked for as the
	// dialog opens: at once when their search found it; meanwhile the search's small one);
	// else what it opened with
	let bigPhoto = $state<{ mbid: string; photo: string | null } | null>(null);
	const artistOf = (p: Pending | null) => (p?.kind === 'music' && !p.release ? (p.mbid ?? '') : '');
	// (by the artist's id alone: the dialog's item given again mustn't clear the photo)
	const bigArtist = $derived(artistOf(pending));
	$effect(() => {
		const mbid = bigArtist;
		bigPhoto = null;
		if (!mbid) return;
		get<S['PhotoOut']>('/requests/artist-photo', { artist: mbid, big: true })
			.then((r) => artistOf(pending) === mbid && (bigPhoto = { mbid, photo: r.photo }))
			.catch(() => {});
	});
	const posterOf = (p: Pending) => {
		const mbid = artistOf(p);
		if (!mbid) return p.poster ?? null;
		return (bigPhoto?.mbid === mbid ? bigPhoto.photo : null) ?? artistPhoto(mbid) ?? p.poster ?? null;
	};
	// when to expect it (movies, shows): read when the dialog opens; it never waits for it
	let detail = $state<S['MovieDetail'] | S['SeriesDetail'] | null>(null);
	$effect(() => {
		const p = pending;
		detail = null;
		if (!p || p.kind === 'music' || !p.tmdb_id) return;
		get<S['MovieDetail'] | S['SeriesDetail']>(p.kind === 'movie' ? `/discovery/movies/${p.tmdb_id}` : `/discovery/series/${p.tmdb_id}`, i18n.lang === 'en' ? undefined : { language: i18n.lang })
			.then((d) => pending === p && (detail = d))
			.catch(() => {});
	});
	let dialog = $state<HTMLDialogElement | null>(null);
	let profile = $state('');
	let mode = $state('all');
	let avail = $state('released');
	let artistMode = $state('all');
	let keep = $state<'watched' | 'saved' | 'days' | 'forever'>('watched');
	let days = $state(30);
	let note = $state('');
	let sending = $state(false);
	let dialogError = $state('');
	// extra versions they may ask for (the admin allows them, per person): its kind's
	// profiles, other than the main one picked
	let versionsPicked = $state<string[]>([]);
	const versionChoices = (k: Kind, main: string) =>
		(opts?.profiles ?? []).filter((p) => p.kind === k && (opts?.version_profiles ?? []).includes(p.id) && p.id !== main);
	const profilesFor = (k: Kind) => (opts?.profiles ?? []).filter((p) => (k === 'music' ? p.media === 'music' : p.media !== 'music'));
	const keepValue = $derived(keep === 'days' ? `days:${days}` : keep);

	// "until I've watched it": when the admin linked them to their media-server user (never
	// for music)
	const watchable = (k: Kind) => !!opts?.until_watched && (k === 'movie' || k === 'series');
	// they save files to their device (Can save files): "until I've saved it", and what's
	// here is "Ready to save" (a Save button), not "Have it", when they're not on the server
	const saver = $derived(!!opts?.can_save);
	const saveOnly = $derived(saver && !opts?.on_server);
	let saving = $state<{ id: string; name: string } | null>(null);
	const shown = (st: { label: string; tone: string }) => (saveOnly && st.tone === 'acquired' ? { label: tx.ready_to_save, tone: 'acquired' } : st);
	// why they can't ask right now: no media server, or not on it yet
	const blocked = $derived.by(() => {
		const why = opts?.cant_request;
		if (!why) return '';
		if (why === 'no_server') return tx.requests_are_paused_for_now;
		if (why === 'plex_invite') return tx.accept_plex_invite_first;
		return tx.ask_admin_to_link(opts?.server_app || tx.media_server);
	});
	loadReady(); // (Downloadable marks for the posters)
	function ask(p: Pending, release = false) {
		if (blocked) {
			toast = blocked;
			return;
		}
		if (release) {
			open_(p);
			return;
		}
		const id = p.kind === 'music' ? p.mbid : isPlugin(p.kind) ? p.ref : p.tmdb_id;
		const st = cardState(p.kind, id);
		const fact = facts.get(`${p.kind}:${id}`);
		if (here(st) && saver && fact && fact.state.tone === 'acquired') {
			saving = { id: fact.title_id, name: p.name }; // (in the library: theirs to save)
			return;
		}
		// in the library already: they may still ask for a version of it, if allowed
		if (here(st) && (p.kind === 'movie' || p.kind === 'series') && versionChoices(p.kind, '').length) {
			open_({ ...p, inLibrary: true });
			return;
		}
		if (here(st)) {
			toast = tx.already_in_place(p.name, st!.tone === 'inplex' ? tx.in_place(serverApp) : tx.here_word);
			return;
		}
		const r = asked(p.kind, id);
		if (r) {
			toast = tx.already_requested(p.name);
			return;
		}
		open_(p);
	}
	// a series' row's chips: requested, in Plex (as the cards'); its kind's for a plugin's ref
	function relatedState(key: string) {
		const m = /^(movie|series):(\d+)$/.exec(key);
		return m ? cardState(m[1], Number(m[2])) : pending ? cardState(pending.kind, key) : null;
	}
	// a poster in its series' row: that one's dialog instead
	function pickRelated(r: RelatedPick) {
		const k = pending?.kind;
		if (!k) return;
		if (r.video) ask({ kind: r.video.kind === 'series' ? 'series' : 'movie', tmdb_id: r.video.tmdb_id, name: r.video.name, year: r.video.year, poster: r.video.poster_url, overview: r.video.overview });
		else if (r.hit) ask({ kind: k, ref: r.hit.ref, name: r.hit.name, year: r.hit.year, poster: r.hit.poster_url, overview: r.hit.overview });
	}
	function open_(p: Pending) {
		profile = opts?.default_profiles[p.kind] ?? profilesFor(p.kind)[0]?.id ?? '';
		mode = opts?.series_mode && MODES.some((m) => m[0] === opts!.series_mode) ? opts.series_mode : 'all';
		avail = opts?.minimum_availability ?? 'released';
		artistMode = 'all';
		keep = watchable(p.kind) ? 'watched' : saver ? 'saved' : 'days';
		days = opts?.keep_days[0] ?? 30;
		note = '';
		dialogError = '';
		versionsPicked = [];
		pending = p;
	}
	// Back closes the request dialog (not the page)
	const mh = modalHistory('request');
	$effect(() => {
		if (pending && dialog && !dialog.open) {
			mh.opened();
			dialog.showModal();
		}
	});
	$effect(() => mh.onBack(close));
	function close() {
		dialog?.close();
		pending = null;
	}
	async function send(e: SubmitEvent) {
		e.preventDefault();
		if (!pending) return;
		const p = pending;
		if (p.inLibrary && !versionsPicked.length) {
			dialogError = tx.pick_a_version;
			return;
		}
		sending = true;
		dialogError = '';
		try {
			const r = await post<S['RequestOut']>('/requests', {
				kind: p.kind,
				tmdb_id: p.tmdb_id ?? null,
				mbid: p.mbid ?? null,
				// a song or an album: by whom too (the admin's list, their notices)
				name: p.release?.pick ? `${p.name} by ${p.release.pick.artist}` : p.name,
				year: p.year ?? null,
				poster_url: posterOf(p),
				overview: p.overview ?? null,
				options: isPlugin(p.kind) ? { ref: p.ref } : p.inLibrary ? { versions: versionsPicked } : {
					profile_id: profile || null,
					...(versionsPicked.length ? { versions: versionsPicked.filter((v) => v !== profile) } : {}),
					...(p.release?.pick
						? { album_mbid: p.release.pick.album_mbid, song: p.release.pick.recording && p.release.pick.title ? { recording: p.release.pick.recording, title: p.release.pick.title } : null }
						: p.kind === 'series'
							? { monitor_mode: mode }
							: p.kind === 'movie'
								? { minimum_availability: avail }
								: { artist_mode: artistMode })
				},
				note: note.trim() || null,
				keep,
				keep_days: keep === 'days' ? days : null
			}, { background: 'true' }); // (approved straight away: its title added in the background)
			close();
			toast =
				r.state === 'approved'
					? tx.name_on_its_way(p.name)
					: tx.requested_name(p.name);
			loadMine();
		} catch (err) {
			dialogError = err instanceof ApiError ? err.message : String(err);
		} finally {
			sending = false;
		}
	}
	$effect(() => {
		if (!toast) return;
		const t = setTimeout(() => (toast = ''), 6000);
		return () => clearTimeout(t);
	});
	// the first visit: what to do here, once
	const WELCOME_KEY = 'fetchbox-discover-welcome';
	let welcome = $state(firstVisit());
	function firstVisit(): boolean {
		try {
			return !localStorage.getItem(WELCOME_KEY);
		} catch {
			return false;
		}
	}
	function dismissWelcome() {
		welcome = false;
		try {
			localStorage.setItem(WELCOME_KEY, '1');
		} catch {
			/* shown again next time */
		}
	}
	const noun = $derived(KINDS.find((k) => k[0] === kind)?.[2] ?? tx.noun_titles);
	const tmdbLink = (k: string, id: number) => localUrl(`https://www.themoviedb.org/${k === 'movie' ? 'movie' : 'tv'}/${id}`);
</script>

<main>
	<h1>{tx.discover}</h1>

	{#if blocked}
		<p class="notice warn">{blocked}</p>
	{/if}
	{#if welcome}
		<div class="notice info welcome">
			<p>{tx.find_something_and_press} <strong>{tx.request}</strong>{tx.the_bell_tells_you_when_it}</p>
			<button class="small" onclick={dismissWelcome}>{tx.got_it}</button>
		</div>
	{/if}
	{#snippet titleCard(r: S['TitleSummary'], k: Kind)}
		{@const st = cardState(k, r.tmdb_id)}
		<ResultCard
			poster={local(r)?.poster_url || r.poster_url}
			name={local(r)?.name || r.name}
			year={r.year}
			rating={r.rating}
			original={r.original_name}
			status={st}
			overview={local(r)?.overview || r.overview}
			link={[tmdbLink(r.kind, r.tmdb_id), 'TMDB']}
			onopen={() => ask({ kind: k, tmdb_id: r.tmdb_id, name: r.name, year: r.year, poster: r.poster_url, overview: r.overview, link: tmdbLink(r.kind, r.tmdb_id) })}
			label={here(st) ? tx.card_open_title(local(r)?.name || r.name, st!.label.replace('✓ ', '')) : tx.request_name(local(r)?.name || r.name)}
			ready={owns(k, r.tmdb_id) ? null : videoMark(k, r.tmdb_id)}
		/>
	{/snippet}
	{#snippet hitCard(h: S['PluginHit'], k: Kind)}
		{@const st = cardState(k, h.ref)}
		<ResultCard
			poster={h.poster_url}
			name={h.name}
			year={h.year}
			detail={[h.byline, ...h.facts].filter(Boolean).join(' · ') || null}
			status={st}
			overview={h.overview}
			onopen={() => ask({ kind: k, ref: h.ref, name: h.name, year: h.year, poster: h.poster_url, overview: h.overview })}
			label={here(st) ? tx.card_open_title(h.name, st!.label.replace('✓ ', '')) : tx.request_name(h.name)}
		/>
	{/snippet}
	{#snippet songCard(sg: S['SongHit'])}
		<ResultCard
			poster={sg.cover}
			square
			compact
			name={sg.title}
			detail={sg.artist}
			onopen={() => askRelease('song', sg.title, sg.artist, sg.cover, { title: sg.title, artist: sg.artist, ...(sg.isrc ? { isrc: sg.isrc } : {}) })}
			label={tx.request_the_song_by(sg.title, sg.artist)}
		/>
	{/snippet}
	{#snippet albumCard(rc: S['RecordHit'])}
		<ResultCard
			poster={rc.cover}
			square
			name={rc.title}
			detail={rc.artist}
			onopen={() => askRelease('album', rc.title, rc.artist, rc.cover, { title: rc.title, artist: rc.artist })}
			label={tx.request_the_album_by(rc.title, rc.artist)}
			ready={albumMark(rc.artist, rc.title)}
		/>
	{/snippet}
	{#snippet artistCard(a: S['ArtistFound'])}
		{@const st = cardState('music', a.mbid)}
		<ResultCard
			name={a.name}
			poster={artistPhoto(a.mbid)}
			square
			status={st}
			detail={[a.type, a.country, a.begin_year, a.disambiguation].filter(Boolean).join(' · ')}
			link={[`https://musicbrainz.org/artist/${a.mbid}`, 'MusicBrainz']}
			onopen={() => ask({ kind: 'music', mbid: a.mbid, name: a.name, year: a.begin_year, poster: artistPhoto(a.mbid), link: `https://musicbrainz.org/artist/${a.mbid}` })}
			label={tx.request_name(a.name)}
			ready={owns('music', a.mbid) ? null : artistMark(a.name, a.mbid)}
		/>
	{/snippet}
	{#snippet groupHead(label: string, k: Kind, n: number, shown: number)}
		<div class="group-head">
			<h2 class="group">{label}</h2>
			{#if n > shown}<button type="button" class="link see-all" onclick={() => openGroup(k)}>{tx.see_all_n(n)} ›</button>{/if}
		</div>
	{/snippet}
	{#if all && seeAll}
		<nav class="see-bar">
			<button type="button" class="link back" onclick={() => (page.state.seeAll ? history.back() : closeGroup())}>‹ {tx.all_results_for(all.q)}</button>
			<h2 class="group">{kindName(seeAll)}</h2>
		</nav>
	{:else if !all}
		<div class="kinds" role="tablist" aria-label={tx.what_to_look_for}>
			{#each KINDS.filter((k) => !opts || opts.kinds.includes(k[0])) as [k, label] (k)}
				<button role="tab" aria-selected={kind === k} class:on={kind === k} onclick={() => ((kind = k), (results = artists = null), (hits = null), (songs = []), (records = []))}>{label}</button>
			{/each}
		</div>
	{/if}
	{#if error}<p class="notice error">{error}</p>{/if}

	{#if all && !seeAll}
		<!-- everything found, grouped, the best answer first; each as it's answered -->
		{@const a = all}
		<div class="everything-found">
			{#each placed ? groupOrder : [] as g (g)}
				{#if g === 'movie' || g === 'series'}
					{@const list = g === 'movie' ? gotMovies : gotShows}
					{@const shown = list.slice(0, GROUP_SHOWN)}
					<section aria-label={kindName(g)}>
						{@render groupHead(kindName(g), g, a[g]?.length ?? 0, shown.length)}
						<div data-poster-grid class="results">
							{#each shown as r (r.tmdb_id)}{@render titleCard(r, g)}{/each}
						</div>
					</section>
				{:else if g === 'music' && musicNow}
					{@const first = artistsLate ? (a.music?.first ?? 'songs') : musicNow.first}
					{@const ar = gotArtists.slice(0, 1)}
					{@const al = gotAlbums.slice(0, 1)}
					{@const sg = gotSongs.slice(0, 1)}
					<section aria-label={kindName('music')} class="one-list">
						{@render groupHead(kindName('music'), 'music', musicCount, ar.length + al.length + sg.length)}
						<div data-poster-grid class="results">
							{#if first === 'artists'}
								{#each ar as x (x.mbid)}{@render artistCard(x)}{/each}{#each al as x (x.title)}{@render albumCard(x)}{/each}{#each sg as x (x.title)}{@render songCard(x)}{/each}
							{:else if first === 'albums'}
								{#each al as x (x.title)}{@render albumCard(x)}{/each}{#each sg as x (x.title)}{@render songCard(x)}{/each}{#each ar as x (x.mbid)}{@render artistCard(x)}{/each}
							{:else}
								{#each sg as x (x.title)}{@render songCard(x)}{/each}{#each al as x (x.title)}{@render albumCard(x)}{/each}{#each ar as x (x.mbid)}{@render artistCard(x)}{/each}
							{/if}
						</div>
						{#if a.musicArtists === null}<p class="muted small still">{tx.still_searching(tx.artists.toLowerCase())}</p>{/if}
					</section>
				{:else}
					{@const hits = gotHits(g)}
					{#if hits.length}
						{@const shown = hits.slice(0, GROUP_SHOWN)}
						<section aria-label={kindName(g)}>
							{@render groupHead(kindName(g), g, a.plugins[g]?.length ?? 0, shown.length)}
							<div data-poster-grid class="results">
								{#each shown as h (h.ref)}{@render hitCard(h, g)}{/each}
							</div>
						</section>
					{/if}
				{/if}
			{/each}
			{#if !placed && allBusy}
				<p class="muted searching">{tx.searching_ellipsis}</p>
			{:else if stillOut.length}
				<p class="muted small still">{tx.still_searching(stillOut.join(', '))}</p>
			{:else if foundNothing}
				<p class="muted">{tx.nothing_found_for(a.q)}</p>
			{/if}
			{#if !allBusy}
				<p class="by-type small">
					<span class="muted">{tx.one_type}</span>
					{#each KINDS.filter((k) => may(k[0])) as [k, name] (k)}
						{@const n = k === 'movie' || k === 'series' ? (a[k]?.length ?? 0) : k === 'music' ? musicCount : (a.plugins[k]?.length ?? 0)}
						<button type="button" class="link" onclick={() => openGroup(k)}>{tx.kind_count(name, n)}</button>
					{/each}
				</p>
			{/if}
		</div>
	{:else}

	{#if results && kind !== 'music'}
		<div data-poster-grid class="results">
			{#if results.length === 0}<p class="muted">{tx.nothing_found_for(topSearch.q)}</p>{/if}
			{#each results as r (r.tmdb_id)}{@render titleCard(r, kind)}{/each}
		</div>
	{:else if hits && isPlugin(kind)}
		<div data-poster-grid class="results">
			{#if hits.length === 0}<p class="muted">{tx.nothing_found_for(topSearch.q)}</p>{/if}
			{#each hits as h (h.ref)}{@render hitCard(h, kind)}{/each}
		</div>
	{:else if artists && kind === 'music'}
		{#snippet songGroup()}
			{#if songs.length}
				<h2 class="group">{tx.songs}</h2>
				<div data-poster-grid class="results">
					{#each songs as sg, i (`${sg.artist}|${sg.title}|${i}`)}{@render songCard(sg)}{/each}
				</div>
			{/if}
		{/snippet}
		{#snippet albumGroup()}
			{#if records.length}
				<h2 class="group">{tx.albums}</h2>
				<div data-poster-grid class="results">
					{#each records as rc, i (`${rc.artist}|${rc.title}|${i}`)}{@render albumCard(rc)}{/each}
				</div>
			{/if}
		{/snippet}
		{#snippet artistGroup()}
			{#if artists?.length}
				<h2 class="group">{tx.artists}</h2>
				<div data-poster-grid class="results">
					{#each artists as a (a.mbid)}{@render artistCard(a)}{/each}
				</div>
			{/if}
		{/snippet}
		{#if !artists.length && !songs.length && !records.length}<p class="muted">{tx.nothing_found_for(topSearch.q)}</p>{/if}
		{#if musicFirst === 'artists'}
			{@render artistGroup()}{@render albumGroup()}{@render songGroup()}
		{:else if musicFirst === 'albums'}
			{@render albumGroup()}{@render songGroup()}{@render artistGroup()}
		{:else}
			{@render songGroup()}{@render albumGroup()}{@render artistGroup()}
		{/if}
	{:else if !all}
		<Trending
			{kind}
			plural={noun}
			requesting
			statusOf={(id) => {
				const f = byId.get(id);
				const r = f && asked(kind, kind === 'music' ? f.mbid : isPlugin(kind) ? f.ref : f.tmdb_id);
				// (not in the library now: null, once read; before: undefined, the list's word stands)
				return r?.state === 'pending' ? { label: tx.requested, tone: 'upcoming' } : (f ? (f.state.held && srv(kind, f.tmdb_id) ? { label: tx.in_app(serverApp), tone: 'inplex' } : shown(titleStatus(f.state))) : factsOf === kind ? null : undefined);
			}}
			{serverApp}
			inServer={(id) => srv(kind, id)}
			onpick={(i) => {
				// an album (or single): that, not all of the artist's music
				if (i.artist && i.album?.mbid)
					askRelease('album', i.album.name, i.artist.name, `https://coverartarchive.org/release-group/${i.album.mbid}/front-250`, { mbid: i.album.mbid });
				else if (i.artist && i.album) askRelease('album', i.album.name, i.artist.name, i.cover ?? null, { title: i.album.name, artist: i.artist.name });
				else if (i.artist) ask({ kind: 'music', mbid: i.artist.mbid, name: i.artist.name });
				else if (i.summary)
					ask({ kind, tmdb_id: i.summary.tmdb_id, name: i.summary.name, year: i.summary.year, poster: i.summary.poster_url, overview: i.summary.overview });
				else if (i.hit) ask({ kind, ref: i.hit.ref, name: i.hit.name, year: i.hit.year, poster: i.hit.poster_url, overview: i.hit.overview });
			}}
			onsearch={(text) => {
				rememberSearch(EVERY, text);
				searchTop(text); // (the box above searches it: everything)
			}}
		/>
	{:else if busy}
		<p class="muted searching">{tx.searching_ellipsis}</p>
	{/if}
	{/if}
</main>

{#if toast}<div class="toast" role="status">{toast}</div>{/if}
{#if saving}<SaveFiles titleId={saving.id} name={saving.name} onclose={() => (saving = null)} />{/if}

<dialog bind:this={dialog} onclose={() => ((pending = null), mh.closed())} aria-label={tx.request}>
	{#if pending}
		<div class="dialog-x-row"><button type="button" class="dialog-x" tabindex="-1" onclick={close} aria-label={tx.close} title={tx.close}>✕</button></div>
		<form class="stack" onsubmit={send}>
			<div class="head">
				<Cover src={local(pending)?.poster_url || posterOf(pending)} name={local(pending)?.name || pending.name} width="84px" radius="6px" ratio={pending.kind === 'music' ? '1' : '2 / 3'} />
				<div class="what">
					<h2>{pending.inLibrary ? tx.ask_for_a_version(local(pending)?.name || pending.name) : tx.request_2(local(pending)?.name || pending.name, pending.year ? ` (${pending.year})` : '')}</h2>
					{#if local(pending)?.overview || pending.overview}<p class="small muted about">{local(pending)?.overview || pending.overview}</p>{/if}
					{#if pending.link}<a class="small" href={pending.link} target="_blank" rel="noreferrer">{pending.kind === 'music' ? 'MusicBrainz' : 'TMDB'}</a>{/if}
				</div>
			</div>
			{#if detail}<ReleaseDates {detail} />{/if}
			{#if pending.release}
				{@const rel = pending.release}
				{#if rel.problem}
					<p class="notice error small">{rel.problem}</p>
				{:else if !rel.pick}
					<p class="muted small">{tx.looking_it_up}</p>
				{:else}
					{@const from = { single: tx.from_the_single, ep: tx.from_the_ep, album: tx.from_the_album }[rel.pick.album_kind] ?? ''}
					<p class="small">{tx.by_2(rel.what === 'song' ? tx.what_song : tx.what_album, rel.pick.artist, rel.what === 'song' ? tx.from_release(from, rel.pick.album).replace('  ', ' ') : '', rel.pick.year ? tx.year_in_parens(rel.pick.year) : '')}</p>
				{/if}
			{/if}
			{#if !isPlugin(pending.kind) && !pending.inLibrary && profilesFor(pending.kind).length > 1}
				<label>{tx.quality}
					<select bind:value={profile}>
						{#each profilesFor(pending.kind) as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
					</select>
				</label>
			{/if}
			{#if (pending.kind === 'movie' || pending.kind === 'series') && versionChoices(pending.kind, pending.inLibrary ? '' : profile).length}
				<fieldset class="versions">
					<legend>{tx.also_keep_label}</legend>
					{#each versionChoices(pending.kind, pending.inLibrary ? '' : profile) as v (v.id)}
						<label class="switch"><input type="checkbox" checked={versionsPicked.includes(v.id)} onchange={(e) => (versionsPicked = e.currentTarget.checked ? [...versionsPicked, v.id] : versionsPicked.filter((x) => x !== v.id))} /> {v.name}</label>
					{/each}
				</fieldset>
			{/if}
			{#if pending.inLibrary}
				<!-- (just the versions: the rest is as it is) -->
			{:else if pending.kind === 'series'}
				<label>{tx.episodes}
					<select bind:value={mode}>{#each MODES as [v, l] (v)}<option value={v}>{l}</option>{/each}</select>
				</label>
			{:else if pending.kind === 'movie'}
				<label>{tx.start_searching}
					<select bind:value={avail}>{#each AVAIL as [v, l] (v)}<option value={v}>{l}</option>{/each}</select>
				</label>
			{:else if !pending.release && !isPlugin(pending.kind)}
				<label>{tx.albums}
					<select bind:value={artistMode}>{#each ARTIST_MODES as [v, l] (v)}<option value={v}>{l}</option>{/each}</select>
				</label>
			{/if}
			<label>{tx.keep_it}
				<select value={keepValue} onchange={(e) => {
					const v = e.currentTarget.value;
					if (v.startsWith('days:')) ((keep = 'days'), (days = Number(v.slice(5))));
					else keep = v as 'watched' | 'saved' | 'forever';
				}}>
					{#if watchable(pending.kind)}<option value="watched">{tx.until_i_ve_watched_it}</option>{/if}
					{#if saver}<option value="saved">{tx.until_i_ve_saved_it}</option>{/if}
					{#each opts?.keep_days ?? [30, 90] as d (d)}<option value="days:{d}">{tx.for_days(d)}</option>{/each}
					{#if opts?.keep_forever}<option value="forever">{tx.keep_it_for_good}</option>{/if}
				</select>
			</label>
			<label>{tx.note} <input bind:value={note} maxlength="1000" placeholder={tx.optional_2} />
			</label>
			{#if dialogError}<p class="notice error">{dialogError}</p>{/if}
			{#if !pending.release && !pending.inLibrary && pending.kind !== 'music'}
				<Related kind={pending.kind} noun={KINDS.find((x) => x[0] === pending?.kind)?.[1] ?? ''} tmdbId={pending.tmdb_id ?? null} pluginRef={isPlugin(pending.kind) ? (pending.ref ?? null) : null} onpick={pickRelated} stateOf={relatedState} />
			{/if}
			<div class="row end">
				<button type="button" onclick={close}>{tx.cancel}</button>
				<button class="primary" disabled={sending || (!!pending.release && (!pending.release.pick || !!pending.release.problem))}>{sending ? tx.requesting_ellipsis : tx.request}</button>
			</div>
		</form>
	{/if}
</dialog>

<style>
	.searching {
		margin-top: 1rem;
	}
	fieldset.versions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem 1rem;
		border: 0;
		padding: 0;
		margin: 0;
	}
	fieldset.versions legend {
		padding: 0;
		margin-bottom: 0.3rem;
	}
	h2.group {
		margin: 1.2rem 0 0.5rem;
		font-size: 0.95rem;
		color: var(--muted);
	}
	.welcome {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem 1rem;
		margin-bottom: 0.75rem;
	}
	.welcome p {
		margin: 0;
	}
	.kinds {
		display: inline-flex;
		gap: 0.25rem;
		padding: 0.2rem;
		border: 1px solid var(--border);
		border-radius: 999px;
		margin: 0.5rem 0 1rem;
	}
	.kinds button {
		border: 0;
		border-radius: 999px;
		background: transparent;
		padding: 0.35rem 0.9rem;
	}
	.kinds button.on {
		background: var(--accent);
		color: var(--accent-text);
	}
	/* a group's heading, its "See all" at the end of the line (as Add's) */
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
	.see-all {
		font-size: 0.9rem;
		white-space: nowrap;
	}
	p.still {
		margin: 1rem 0 0;
	}
	.by-type {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0.3rem 0.9rem;
		margin: 1.6rem 0 0;
	}
	.see-bar {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 0.35rem;
		margin: 0.75rem 0 0.5rem;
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
	.results {
		display: grid;
		gap: 0.75rem;
		margin-top: 1rem;
	}
	.head {
		display: flex;
		gap: 0.9rem;
		align-items: flex-start;
	}
	.what {
		min-width: 0;
		display: grid;
		gap: 0.3rem;
	}
	h2 {
		margin: 0;
		font-size: 1.1rem;
		overflow-wrap: anywhere;
	}
	.about {
		margin: 0;
		max-height: 7.5em;
		overflow-y: auto;
	}
	.end {
		justify-content: flex-end;
	}
	.toast {
		position: fixed;
		left: 50%;
		bottom: 1.25rem;
		transform: translateX(-50%);
		max-width: calc(100% - 2rem);
		padding: 0.7rem 1rem;
		border-radius: var(--radius);
		background: var(--surface-2);
		border: 1px solid var(--border);
		box-shadow: var(--shadow, 0 6px 20px rgb(0 0 0 / 0.35));
		z-index: 40;
	}
</style>
