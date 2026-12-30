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
	let q = $state('');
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
	let server = $state<{ app: string; ids: Set<number> }>({ app: '', ids: new Set() });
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
	$effect(() => {
		const k = kind;
		get<S['LibraryFact'][]>('/requests/library', { kind: k }).then((all) => {
			if (k !== kind) return;
			facts = new Map(all.map((f) => [k === 'music' ? `music:${f.mbid}` : isPlugin(k) ? `${k}:${f.ref}` : `${k}:${f.tmdb_id}`, f]));
			byId = new Map(all.map((f) => [f.title_id, f]));
			factsOf = k;
		});
		// (music: no TMDB ids to check; the app's name kept, read without depending on it,
		// else this would run again on its own change, endlessly)
		if (k === 'music' || isPlugin(k)) server = { app: untrack(() => server.app), ids: new Set() };
		else
			get<S['ServerHasOut']>('/requests/have', { kind: k })
				.then((h) => k === kind && (server = { app: h.app, ids: new Set(h.tmdb_ids) }))
				.catch(() => {});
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
		if (f) return f.state.held && typeof id === 'number' && server.ids.has(id) ? { label: tx.in_app(server.app), tone: 'inplex' } : shown(titleStatus(f.state));
		if (k !== 'music' && typeof id === 'number' && server.ids.has(id)) return { label: tx.in_app(server.app), tone: 'inplex' };
		return null;
	}
	const here = (s: { tone: string } | null) => !!s && (s.tone === 'acquired' || s.tone === 'inplex');
	// in the library (any state) or on the media server: never a Downloadable arrow
	const owns = (k: Kind, id: number | string | null | undefined) =>
		facts.has(`${k}:${id}`) || (k !== 'music' && typeof id === 'number' && server.ids.has(id));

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
		const query = q.trim();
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
		// (music, a plugin's kind: searched on Enter; a comic's source allows few searches)
		if (k === 'music' || isPlugin(k) || query.length < 2) return;
		timer = setTimeout(() => run(query, k), 250);
		return () => clearTimeout(timer);
	});
	function submit(e: SubmitEvent) {
		e.preventDefault();
		if (q.trim()) run(q.trim(), kind);
	}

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
	$effect(() => {
		const mbid = artistOf(pending);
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
			toast = tx.already_in_place(p.name, st!.tone === 'inplex' ? tx.in_place(server.app) : tx.here_word);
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
	<div class="kinds" role="tablist" aria-label={tx.what_to_look_for}>
		{#each KINDS.filter((k) => !opts || opts.kinds.includes(k[0])) as [k, label] (k)}
			<button role="tab" aria-selected={kind === k} class:on={kind === k} onclick={() => ((kind = k), (results = artists = null), (hits = null), (songs = []), (records = []))}>{label}</button>
		{/each}
	</div>

	<form class="search" onsubmit={submit} role="search">
		<input type="search" bind:value={q} placeholder={kind === 'music' ? tx.song_album_artist_placeholder : tx.search_for_noun(noun)} aria-label={tx.search} />
		<button class="primary" disabled={busy || !q.trim()}>{busy ? tx.searching_ellipsis : tx.search}</button>
	</form>
	{#if error}<p class="notice error">{error}</p>{/if}

	{#if results && kind !== 'music'}
		<div data-poster-grid class="results">
			{#if results.length === 0}<p class="muted">{tx.nothing_found_for(q)}</p>{/if}
			{#each results as r (r.tmdb_id)}
				{@const st = cardState(kind, r.tmdb_id)}
				<ResultCard
					poster={local(r)?.poster_url || r.poster_url}
					name={local(r)?.name || r.name}
					year={r.year}
					rating={r.rating}
					original={r.original_name}
					status={st}
					overview={local(r)?.overview || r.overview}
					link={[tmdbLink(r.kind, r.tmdb_id), 'TMDB']}
					onopen={() => ask({ kind, tmdb_id: r.tmdb_id, name: r.name, year: r.year, poster: r.poster_url, overview: r.overview, link: tmdbLink(r.kind, r.tmdb_id) })}
					label={here(st) ? tx.card_open_title(local(r)?.name || r.name, st!.label.replace('✓ ', '')) : tx.request_name(local(r)?.name || r.name)}
					ready={owns(kind, r.tmdb_id) ? null : videoMark(kind, r.tmdb_id)}
				/>
			{/each}
		</div>
	{:else if hits && isPlugin(kind)}
		<div data-poster-grid class="results">
			{#if hits.length === 0}<p class="muted">{tx.nothing_found_for(q)}</p>{/if}
			{#each hits as h (h.ref)}
				{@const st = cardState(kind, h.ref)}
				<ResultCard
					poster={h.poster_url}
					name={h.name}
					year={h.year}
					detail={[h.byline, ...h.facts].filter(Boolean).join(' · ') || null}
					status={st}
					overview={h.overview}
					onopen={() => ask({ kind, ref: h.ref, name: h.name, year: h.year, poster: h.poster_url, overview: h.overview })}
					label={here(st) ? tx.card_open_title(h.name, st!.label.replace('✓ ', '')) : tx.request_name(h.name)}
				/>
			{/each}
		</div>
	{:else if artists && kind === 'music'}
		{#snippet songGroup()}
			{#if songs.length}
				<h2 class="group">{tx.songs}</h2>
				<div data-poster-grid class="results">
					{#each songs as sg, i (`${sg.artist}|${sg.title}|${i}`)}
						<ResultCard
							poster={sg.cover}
							square
							compact
							name={sg.title}
							detail={sg.artist}
							onopen={() => askRelease('song', sg.title, sg.artist, sg.cover, { title: sg.title, artist: sg.artist, ...(sg.isrc ? { isrc: sg.isrc } : {}) })}
							label={tx.request_the_song_by(sg.title, sg.artist)}
						/>
					{/each}
				</div>
			{/if}
		{/snippet}
		{#snippet albumGroup()}
			{#if records.length}
				<h2 class="group">{tx.albums}</h2>
				<div data-poster-grid class="results">
					{#each records as rc, i (`${rc.artist}|${rc.title}|${i}`)}
						<ResultCard
							poster={rc.cover}
							square
							name={rc.title}
							detail={rc.artist}
							onopen={() => askRelease('album', rc.title, rc.artist, rc.cover, { title: rc.title, artist: rc.artist })}
							label={tx.request_the_album_by(rc.title, rc.artist)}
							ready={albumMark(rc.artist, rc.title)}
						/>
					{/each}
				</div>
			{/if}
		{/snippet}
		{#snippet artistGroup()}
			{#if artists?.length}
				<h2 class="group">{tx.artists}</h2>
				<div data-poster-grid class="results">
					{#each artists as a (a.mbid)}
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
					{/each}
				</div>
			{/if}
		{/snippet}
		{#if !artists.length && !songs.length && !records.length}<p class="muted">{tx.nothing_found_for(q)}</p>{/if}
		{#if musicFirst === 'artists'}
			{@render artistGroup()}{@render albumGroup()}{@render songGroup()}
		{:else if musicFirst === 'albums'}
			{@render albumGroup()}{@render songGroup()}{@render artistGroup()}
		{:else}
			{@render songGroup()}{@render albumGroup()}{@render artistGroup()}
		{/if}
	{:else if !q.trim()}
		<Trending
			{kind}
			plural={noun}
			requesting
			statusOf={(id) => {
				const f = byId.get(id);
				const r = f && asked(kind, kind === 'music' ? f.mbid : isPlugin(kind) ? f.ref : f.tmdb_id);
				// (not in the library now: null, once read; before: undefined, the list's word stands)
				return r?.state === 'pending' ? { label: tx.requested, tone: 'upcoming' } : (f ? (f.state.held && f.tmdb_id != null && server.ids.has(f.tmdb_id) ? { label: tx.in_app(server.app), tone: 'inplex' } : shown(titleStatus(f.state))) : factsOf === kind ? null : undefined);
			}}
			serverApp={server.app}
			inServer={(id) => server.ids.has(id)}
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
				q = text;
				run(text, kind);
			}}
		/>
	{:else if busy}
		<p class="muted searching">{tx.searching_ellipsis}</p>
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
	.search {
		display: flex;
		gap: 0.5rem;
	}
	.search input {
		flex: 1;
		min-width: 0;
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
