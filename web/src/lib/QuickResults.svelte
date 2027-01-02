<script lang="ts">
	// The top bar's search on any page but Add (Explore for someone who asks for things): the
	// same search of everything, as compact rows in a panel under the box (a phone: the whole
	// screen). What's here first, then each type (the best answer first, three each: music
	// its best artist, album and song), episodes, then people; each group as it's answered,
	// the order settled once the quick ones are in and never moved after. A row: what's here
	// opens its page; anything else opens Add's dialog for it (Request's), the search's
	// results behind; "See all results", Add's (Explore's) full results. ↑ ↓ move, Esc closes.
	import { get, type S, type Title } from './api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { local, loadFound } from '#lib/i18n/found.svelte.ts';
	import { localKind } from '#lib/i18n/serverText.ts';
	import { kindOf } from './kinds.ts';
	import Cover from './Cover.svelte';
	import StatusMark from './StatusMark.svelte';
	import { statusOf } from './PosterCard.svelte';
	import { loadTitles } from './libraryIndex.ts';
	import { artistPhoto, takeArtistPhotos } from './artistPhotos.svelte.ts';
	import { GROUP_SHOWN, SETTLE_MS, bestOf, listOf, matchOf, musicOf, rankGroups, settledOrder } from './searchEverything.ts';
	import type { Pick } from './topSearch.svelte.ts';
	import { untrack } from 'svelte';

	let {
		q,
		go,
		requester = false,
		onpick,
		ongo,
		onseeall,
		onclose
	}: {
		q: string; // the words searched
		go: number; // (each search made: searched once)
		requester?: boolean; // someone who asks for things: their types, Request
		onpick: (p: Pick) => void;
		ongo: (href: string) => void; // (a row that's a page: what's here, someone's)
		onseeall: () => void;
		onclose: () => void;
	} = $props();

	type Kind = { id: string; name: string };
	type Found = {
		q: string;
		movie: S['TitleSummary'][] | null;
		series: S['TitleSummary'][] | null;
		music: S['MusicFound'] | null;
		musicArtists: S['MusicFound'] | null;
		people: S['PersonHit'][] | null;
		episodes: S['EpisodeHitOut'][] | null;
		plugins: Record<string, S['HitOut'][] | null>;
	};
	const NO_MUSIC: S['MusicFound'] = { artists: [], songs: [], albums: [], first: 'songs', photos: false, problem: null };
	let found = $state<Found | null>(null);
	let kinds = $state<Kind[]>([]);
	let allowed = $state<string[] | null>(null); // (someone who asks: the types they may)
	let titles = $state(new Map<string, Title>());
	let seq = 0;
	let placed = $state<string[] | null>(null);
	let artistsLate = $state(false);
	let settling: ReturnType<typeof setTimeout> | undefined;

	// (what's here and the plugins' types: read once the panel first opens)
	let kindsRead: Promise<void> | null = null;
	function readKinds(): Promise<void> {
		kindsRead ??= requester
			? get<S['DiscoverOptions']>('/requests/options')
					.then((o) => {
						allowed = o.kinds;
						kinds = (o.plugin_kinds ?? []).filter((k) => o.kinds.includes(k.id)).map((k) => ({ id: k.id, name: k.name }));
					})
					.catch(() => {})
			: Promise.all([
					get<S['MediaKindOut'][]>('/plugins/kinds')
						.then((k) => (kinds = listOf<S['MediaKindOut']>(k).map(localKind).map((x) => ({ id: x.id, name: x.name }))))
						.catch(() => {}),
					loadTitles()
						.then((t) => (titles = t))
						.catch(() => {})
				]).then(() => {});
		return kindsRead;
	}
	const may = (k: string) => !allowed || allowed.includes(k);

	$effect(() => {
		void go;
		const words = untrack(() => q.trim());
		if (words) untrack(() => void search(words));
	});
	async function search(query: string) {
		const mine = ++seq;
		found = null;
		placed = null;
		artistsLate = false;
		clearTimeout(settling);
		await readKinds();
		if (mine !== seq) return;
		const ks = kinds.map((k) => k.id);
		found = {
			q: query,
			movie: may('movie') ? null : [],
			series: may('series') ? null : [],
			music: may('music') ? null : NO_MUSIC,
			musicArtists: may('music') ? null : NO_MUSIC,
			people: requester ? [] : null,
			episodes: requester ? [] : null,
			plugins: Object.fromEntries(ks.map((k) => [k, null]))
		};
		settling = setTimeout(() => {
			if (mine === seq && found && !placed) placed = untrack(() => ranked);
		}, SETTLE_MS);
		const now = () => mine === seq && found !== null;
		for (const k of ['movie', 'series'] as const)
			if (may(k))
				get<S['TitleSummary'][]>('/discovery/search', { q: query, kind: k })
					.catch(() => [])
					.then((got) => {
						if (!now()) return;
						const r = listOf<S['TitleSummary']>(got);
						found![k] = r;
						void loadFound(r);
					});
		if (may('music')) {
			const find = requester ? '/requests/music-find' : '/music/find';
			get<S['MusicFound']>(find, { q: query, part: 'songs' })
				.catch(() => NO_MUSIC)
				.then((f) => now() && (found!.music = musicOf(f, NO_MUSIC)));
			get<S['MusicFound']>(find, { q: query, part: 'artists' })
				.catch(() => NO_MUSIC)
				.then((got) => {
					if (!now()) return;
					const f = musicOf(got, NO_MUSIC);
					takeArtistPhotos(query, f, requester ? '/requests' : undefined);
					artistsLate = placed !== null && placed.includes('music');
					found!.musicArtists = f;
				});
		}
		if (!requester) {
			get<S['PersonHit'][]>('/discovery/people', { q: query })
				.catch(() => [])
				.then((p) => now() && (found!.people = listOf(p)));
			get<S['EpisodeHitOut'][]>('/discovery/episodes', { q: query })
				.catch(() => [])
				.then((e) => now() && (found!.episodes = listOf(e)));
		}
		for (const k of ks)
			get<S['HitOut'][]>(requester ? '/requests/plugin-search' : `/plugins/kinds/${k}/search`, requester ? { kind: k, q: query } : { q: query })
				.catch(() => [])
				.then((h) => now() && (found!.plugins[k] = listOf(h)));
	}

	// ---- what shows -------------------------------------------------------------------------
	const words = $derived(found?.q ?? '');
	const owned = $derived(new Set([...titles.values()].filter((t) => t.tmdb_id).map((t) => `${t.kind}:${t.tmdb_id}`)));
	const here = $derived(
		found && !requester ? [...titles.values()].filter((t) => matchOf(words, t.name, t.original_name, ...(t.alt_titles ?? [])) > 0).slice(0, GROUP_SHOWN) : []
	);
	const titleMatch = (r: S['TitleSummary']) => matchOf(words, r.name, r.original_name, local(r)?.name);
	const movies = $derived((found?.movie ?? []).filter((r) => !owned.has(`movie:${r.tmdb_id}`) && titleMatch(r) > 0));
	const shows = $derived((found?.series ?? []).filter((r) => !owned.has(`series:${r.tmdb_id}`) && titleMatch(r) > 0));
	const music = $derived.by(() => {
		const f = found?.music;
		const a = found?.musicArtists;
		if (!f && !a) return null;
		return { songs: f?.songs ?? [], albums: f?.albums ?? [], artists: a?.artists ?? [], first: artistsLate ? (f?.first ?? 'songs') : a?.first === 'artists' ? 'artists' : (f?.first ?? 'songs') };
	});
	const artists = $derived((music?.artists ?? []).filter((a) => !a.in_library && matchOf(words, a.name) > 0));
	const albums = $derived((music?.albums ?? []).filter((r) => matchOf(words, r.title, r.artist) > 0));
	const songs = $derived((music?.songs ?? []).filter((r) => matchOf(words, r.title, r.artist) > 0));
	const hitsOf = (k: string) => (found?.plugins[k] ?? []).filter((h) => !h.title_id && matchOf(words, h.name) > 0);
	const episodes = $derived((found?.episodes ?? []).filter((e) => matchOf(words, e.name) > 0));
	const people = $derived((found?.people ?? []).filter((p) => matchOf(words, p.name) > 0));
	const ranked = $derived.by(() => {
		if (!found) return [];
		const w = words;
		const m = music;
		return rankGroups([
			{ key: 'movie', score: movies.length ? bestOf((found.movie ?? []).map(titleMatch)) : -1 },
			{ key: 'series', score: shows.length ? bestOf((found.series ?? []).map(titleMatch)) : -1 },
			{
				key: 'music',
				score:
					artists.length || albums.length || songs.length
						? Math.max(bestOf((m?.artists ?? []).map((a) => matchOf(w, a.name))), bestOf((m?.albums ?? []).map((r) => matchOf(w, r.title, r.artist))), bestOf((m?.songs ?? []).map((r) => matchOf(w, r.title, r.artist))))
						: -1
			},
			...kinds.map((k) => {
				const h = hitsOf(k.id);
				return { key: k.id, score: h.length ? bestOf(h.map((x) => matchOf(w, x.name))) : -1 };
			}),
			{ key: 'episodes', score: episodes.length ? bestOf(episodes.map((e) => matchOf(w, e.name))) : -1 }
		]);
	});
	const stillOut = $derived.by(() => {
		if (!found) return [];
		const out: string[] = [];
		if (found.movie === null) out.push(kindOf('movie').plural);
		if (found.series === null) out.push(kindOf('series').plural);
		if (found.music === null || found.musicArtists === null) out.push(kindOf('music').tab.toLowerCase());
		for (const k of kinds) if (found.plugins[k.id] === null) out.push(k.name.toLowerCase());
		return out;
	});
	const busy = $derived(!!found && (stillOut.length > 0 || found.people === null || found.episodes === null));
	const quickIn = $derived(!!found && found.movie !== null && found.series !== null && found.music !== null);
	$effect(() => {
		if (found && !placed && (quickIn || !busy)) {
			clearTimeout(settling);
			placed = untrack(() => ranked);
		}
	});
	$effect(() => {
		const now = ranked;
		untrack(() => {
			if (placed && now.some((g) => !placed!.includes(g))) placed = [...placed, ...now.filter((g) => !placed!.includes(g))];
		});
	});
	const order = $derived(placed ? settledOrder(placed, ranked) : []);
	const nothing = $derived(!!found && !busy && !here.length && !ranked.length && !people.length);
	const kindName = (k: string) => kinds.find((x) => x.id === k)?.name ?? (k === 'movie' || k === 'series' || k === 'music' ? kindOf(k).tab : k);
	const year = (y: number | null | undefined) => (y ? String(y) : '');

	// (a plain click on a row that's a page: through ongo, which closes the search first; a
	// new tab's as any link)
	function follow(e: MouseEvent, href: string) {
		if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
		e.preventDefault();
		ongo(href);
	}

	// ---- keys: ↑ ↓ through the rows, Esc closes -------------------------------------------------
	let panel = $state<HTMLElement | null>(null);
	export function first() {
		panel?.querySelector<HTMLElement>('.qr-row')?.focus();
	}
	function keys(e: KeyboardEvent) {
		if (e.key === 'Escape') {
			e.preventDefault();
			onclose();
			return;
		}
		if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
		const rows = [...(panel?.querySelectorAll<HTMLElement>('.qr-row') ?? [])];
		const at = rows.indexOf(document.activeElement as HTMLElement);
		if (at < 0) return;
		e.preventDefault();
		e.stopPropagation();
		rows[Math.min(rows.length - 1, Math.max(0, at + (e.key === 'ArrowDown' ? 1 : -1)))]?.focus();
	}
</script>

{#snippet row(pic: string | null, name: string, meta: string, square: boolean, open: () => void, label: string, st: { label: string; tone: string; detail?: string } | null = null)}
	<button type="button" class="qr-row" onclick={open} aria-label={label}>
		<span class="pic" class:square><Cover src={pic} {name} width="100%" ratio={square ? '1' : '2 / 3'} radius="4px" /></span>
		<span class="words">
			<span class="name">{name}</span>
			{#if meta}<span class="meta">{meta}</span>{/if}
		</span>
		{#if st}<span class="st"><StatusMark tone={st.tone as never} label={st.label} detail={st.detail ?? ''} icon /></span>{/if}
	</button>
{/snippet}
{#snippet head(label: string)}
	<h3 class="qr-head">{label}</h3>
{/snippet}

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="qr" bind:this={panel} onkeydown={keys} role="region" aria-label={tx.search_results}>
	{#if !found || (!placed && busy)}
		<p class="muted small qr-line">{tx.searching_ellipsis}</p>
	{:else}
		{#if here.length}
			<section aria-label={tx.in_your_library}>
				{@render head(tx.in_your_library)}
				{#each here as t (t.id)}
					{@const st = statusOf(t)}
					 <a class="qr-row" href="/title/{t.id}" onclick={(e) => follow(e, `/title/${t.id}`)} aria-label={tx.card_open_title(t.name, st.label.replace('✓ ', ''))}>
						<span class="pic" class:square={t.kind === 'music'}><Cover src={t.picture_copy || t.poster_url || (t.kind === 'music' && t.mbid ? artistPhoto(t.mbid) : null)} name={t.name} width="100%" ratio={t.kind === 'music' ? '1' : '2 / 3'} radius="4px" /></span>
						<span class="words">
							<span class="name">{t.name}</span>
							<span class="meta">{[year(t.year), kindName(t.kind)].filter(Boolean).join(' · ')}</span>
						</span>
						<span class="st"><StatusMark tone={st.tone} label={st.label} detail={st.detail} icon /></span>
					</a>
				{/each}
			</section>
		{/if}
		{#each order as g (g)}
			{#if g === 'movie' || g === 'series'}
				<section aria-label={kindOf(g).tab}>
					{@render head(kindOf(g).tab)}
					{#each (g === 'movie' ? movies : shows).slice(0, GROUP_SHOWN) as r (r.tmdb_id)}
						{@const name = local(r)?.name || r.name}
						{@render row(local(r)?.poster_url || r.poster_url || null, name, year(r.year), false, () => onpick({ what: 'title', r }), requester ? tx.request_name(name) : tx.add_name_year(name, r.year))}
					{/each}
				</section>
			{:else if g === 'music' && music}
				{@const ar = artists.slice(0, 1)}
				{@const al = albums.slice(0, 1)}
				{@const sg = songs.slice(0, 1)}
				<section aria-label={kindOf('music').tab}>
					{@render head(kindOf('music').tab)}
					{#snippet artistRow(a: S['ArtistFound'])}
						{@render row(artistPhoto(a.mbid), a.name, [tx.qr_artist, a.country, a.begin_year ? tx.since_year(a.begin_year) : ''].filter(Boolean).join(' · '), true, () => onpick({ what: 'artist', a }), requester ? tx.request_name(a.name) : tx.card_add(a.name))}
					{/snippet}
					{#snippet albumRow(r: S['RecordHit'])}
						{@render row(r.cover, r.title, [tx.qr_album, r.artist].join(' · '), true, () => onpick({ what: 'album', a: r }), requester ? tx.request_the_album_by(r.title, r.artist) : tx.add_the_album_by(r.title, r.artist))}
					{/snippet}
					{#snippet songRow(s: S['SongHit'])}
						{@render row(s.cover, s.title, [tx.qr_song, s.artist].join(' · '), true, () => onpick({ what: 'song', s }), requester ? tx.request_the_song_by(s.title, s.artist) : tx.add_the_song_by(s.title, s.artist))}
					{/snippet}
					{#if music.first === 'artists'}
						{#each ar as a (a.mbid)}{@render artistRow(a)}{/each}{#each al as r (r.title)}{@render albumRow(r)}{/each}{#each sg as s (s.title)}{@render songRow(s)}{/each}
					{:else if music.first === 'albums'}
						{#each al as r (r.title)}{@render albumRow(r)}{/each}{#each sg as s (s.title)}{@render songRow(s)}{/each}{#each ar as a (a.mbid)}{@render artistRow(a)}{/each}
					{:else}
						{#each sg as s (s.title)}{@render songRow(s)}{/each}{#each al as r (r.title)}{@render albumRow(r)}{/each}{#each ar as a (a.mbid)}{@render artistRow(a)}{/each}
					{/if}
					{#if found.musicArtists === null}<p class="muted small qr-line">{tx.still_searching(tx.artists.toLowerCase())}</p>{/if}
				</section>
			{:else if g === 'episodes'}
				<section aria-label={tx.episodes_found}>
					{@render head(tx.episodes_found)}
					{#each episodes.slice(0, GROUP_SHOWN) as e (e.wikidata)}
						{@const show = local(e.show)?.name || e.show.name}
						{@render row(local(e.show)?.poster_url || e.show.poster_url || null, e.name, `${show} · ${tx.episode_code(e.season, e.episode)}`, false, () => onpick({ what: 'episode', e }), tx.add_episode_of(e.name, show))}
					{/each}
				</section>
			{:else}
				{@const hits = hitsOf(g)}
				<section aria-label={kindName(g)}>
					{@render head(kindName(g))}
					{#each hits.slice(0, GROUP_SHOWN) as h (h.ref)}
						{@render row(h.poster_url, h.name, [year(h.year), h.byline].filter(Boolean).join(' · '), false, () => onpick({ what: 'plugin', kind: g, hit: h }), requester ? tx.request_name(h.name) : tx.add(h.name))}
					{/each}
				</section>
			{/if}
		{/each}
		{#if people.length}
			<section aria-label={tx.people_found}>
				{@render head(tx.people_found)}
				{#each people.slice(0, GROUP_SHOWN) as p (p.tmdb_id)}
					<a class="qr-row" href="/add?person={p.tmdb_id}" onclick={(e) => follow(e, `/add?person=${p.tmdb_id}`)}>
						<span class="pic square round"><Cover src={p.photo_url} name={p.name} width="100%" ratio="1" radius="50%" /></span>
						<span class="words">
							<span class="name">{p.name}</span>
							<span class="meta">{p.known_titles.slice(0, 2).join(' · ')}</span>
						</span>
					</a>
				{/each}
			</section>
		{/if}
		{#if stillOut.length}
			<p class="muted small qr-line">{tx.still_searching(stillOut.join(', '))}</p>
		{:else if nothing}
			<p class="muted qr-line">{tx.nothing_found_for(words)}</p>
		{/if}
	{/if}
	<div class="qr-foot">
		<button type="button" class="link qr-row see" onclick={onseeall}>{tx.see_all_results} ›</button>
	</div>
</div>

<style>
	.qr {
		display: flex;
		flex-direction: column;
		gap: 0.15rem;
		padding: 0.35rem;
	}
	.qr-head {
		margin: 0.55rem 0.5rem 0.2rem;
		font-size: 0.75rem;
		font-weight: 600;
		letter-spacing: 0.04em;
		text-transform: uppercase;
		color: var(--muted);
	}
	section:first-child .qr-head {
		margin-top: 0.25rem;
	}
	.qr-row {
		display: flex;
		align-items: center;
		gap: 0.65rem;
		width: 100%;
		min-height: 0;
		padding: 0.35rem 0.5rem;
		border: 0;
		border-radius: 8px;
		background: none;
		color: var(--text);
		text-align: left;
		font: inherit;
		cursor: pointer;
	}
	.qr-row:hover,
	.qr-row:focus-visible {
		background: var(--surface-2);
		text-decoration: none;
		outline: none;
	}
	.pic {
		flex: 0 0 30px;
		width: 30px;
	}
	.pic.square {
		flex-basis: 38px;
		width: 38px;
	}
	.words {
		display: flex;
		flex-direction: column;
		min-width: 0;
		flex: 1;
	}
	.name {
		font-weight: 600;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.meta {
		font-size: 0.8rem;
		color: var(--muted);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.st {
		flex: 0 0 auto;
	}
	.qr-line {
		margin: 0.5rem;
	}
	.qr-foot {
		border-top: 1px solid var(--border);
		margin-top: 0.35rem;
		padding-top: 0.2rem;
	}
	.qr-row.see {
		justify-content: center;
		color: var(--accent);
		font-weight: 600;
	}
</style>
