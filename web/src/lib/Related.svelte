<script lang="ts" module>
	export type RelatedPick = {
		video?: import('./api.ts').S['RelatedItem'] | null;
		hit?: import('./api.ts').S['RelatedHitOut'] | null;
		artist?: import('./api.ts').S['RelatedArtist'] | null;
	};
</script>

<script lang="ts">
	import FollowCollection from './FollowCollection.svelte';
	// "Related movies" (TV shows, music, books, comics), a row of posters after a title's cast
	// (its page, Add's dialogs): first its series (a movie's collection in order, a show's
	// sequels and spin-offs, a manga's prequels, sequels and spin-offs; a book's author's
	// others), then titles like it; an artist's: artists like it. Each with the Library's
	// status chip, its date (a movie's home release) and rating; the title itself left out
	// (it's the page's or the dialog's own).
	// None to show: nothing at all.
	import { untrack } from 'svelte';
	import { ApiError, get, type S, type Title } from './api.ts';
	import { statusOf as titleStatus } from './PosterCard.svelte';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { local, loadFound } from '#lib/i18n/found.svelte.ts';
	import Cover from './Cover.svelte';
	import ReadyMark from './ReadyMark.svelte';
	import { artistMark, loadReady, readyWatch, videoMark, type Target } from './ready.svelte.ts';
	import StatusIcon, { type StatusTone } from './StatusIcon.svelte';
	import { moviePosterWhen, wantMovieDates } from './movieDates.svelte.ts';

	let {
		kind,
		tmdbId = null,
		pluginRef = null,
		titleId = null,
		artist = null,
		artistMbid = null,
		noun = '',
		again = 0,
		statusOf = null,
		stateOf = null,
		inServer = null,
		serverApp = '',
		onpick,
	}: {
		kind: string; // movie, series, or a plugin's kind
		tmdbId?: number | null;
		pluginRef?: string | null; // a plugin kind's search result
		titleId?: string | null; // a plugin kind's library title
		artist?: string | null; // music: an artist's name (artists like it)
		artistMbid?: string | null; // their MusicBrainz id: by what it links them to, never a namesake's
		noun?: string; // a plugin kind's name ("Books"): "Related books"
		again?: number; // changed: read again (one just added: its chip)
		// a library title's status (none: each one read); null: not in the library now (removed
		// since the row was read); undefined: the page can't tell (the row's word stands)
		statusOf?: ((titleId: string) => { label: string; tone: string } | null | undefined) | null;
		stateOf?: ((key: string) => { label: string; tone: string } | null) | null; // by "movie:603" or a ref (Explore's: requested...)
		// what the media server has ("In Plex"): the page's, else read here (a movie or show)
		inServer?: ((kind: string, tmdbId: number) => boolean) | null;
		serverApp?: string;
		onpick: (p: RelatedPick) => void;
	} = $props();

	type Row = { key: string; pick: RelatedPick; name: string; poster: string | null; meta: string; titleId: string | null; this: boolean };
	let rows = $state<Row[]>([]);
	let collection = $state<number | null>(null); // a movie series' TMDB collection (to follow)
	const video = $derived(kind === 'movie' || kind === 'series');
	const music = $derived(kind === 'music');
	const GAP = ' ';

	let videoItems = $state<S['RelatedItem'][]>([]);
	let hits = $state<S['RelatedHitOut'][]>([]);
	let artists = $state<S['RelatedArtist'][]>([]);
	// read once for what it's asked about: the page re-reading its title (every few seconds)
	// asks the same, and the row stays as it is (it isn't emptied and read again)
	const asking = $derived(`${kind}|${tmdbId ?? ''}|${pluginRef ?? ''}|${titleId ?? ''}|${artist ?? ''}|${artistMbid ?? ''}|${again}`);
	$effect(() => {
		void asking;
		const { k, id, ref, tid, who, mbid } = untrack(() => ({ k: kind, id: tmdbId, ref: pluginRef, tid: titleId, who: artist, mbid: artistMbid }));
		videoItems = [];
		hits = [];
		artists = [];
		if (k === 'music') {
			if (who)
				get<S['RelatedArtist'][]>('/discovery/related-artists', mbid ? { name: who, mbid } : { name: who })
					.then((r) => {
						if (who === artist) artists = r;
					})
					.catch(() => {});
		} else if (video && id) {
			get<S['RelatedOut']>('/discovery/related', { kind: k, tmdb_id: id })
				.then((r) => {
					if (k !== kind || id !== tmdbId) return;
					videoItems = r.items;
					collection = r.collection_id ?? null;
					void loadFound(r.items);
					const movies = r.items.filter((i) => i.kind === 'movie').map((i) => i.tmdb_id);
					if (movies.length) wantMovieDates(movies);
				})
				.catch(() => {});
		} else if (!video && ref) {
			get<S['RelatedHitOut'][]>(`/plugins/kinds/${encodeURIComponent(k)}/related`, { ref })
				.then((r) => {
					if (k === kind && ref === pluginRef) hits = r;
				})
				.catch(() => {});
		} else if (!video && tid) {
			get<S['RelatedHitOut'][]>(`/plugins/titles/${encodeURIComponent(tid)}/related`)
				.then((r) => {
					if (tid === titleId) hits = r;
				})
				.catch(() => {});
		}
	});
	const rating = (r: number | null | undefined) => (r ? `★ ${r.toFixed(1)}` : null);
	$effect(() => {
		rows = music
			? artists.map((a) => ({ key: `music:${a.mbid ?? a.name}`, pick: { artist: a }, name: a.name, poster: a.picture_url ?? null, meta: '', titleId: a.title_id ?? null, this: false }))
			: video
			? videoItems.filter((i) => !i.this).map((i) => ({
					key: `${i.kind}:${i.tmdb_id}`,
					pick: { video: i },
					name: local(i)?.name || i.name,
					poster: local(i)?.poster_url || i.poster_url || null,
					meta: [i.kind === 'movie' ? (moviePosterWhen(i.tmdb_id) ?? i.year) : i.year, rating(i.rating)].filter(Boolean).join(GAP),
					titleId: i.title_id ?? null,
					this: i.this
				}))
			: hits.filter((h) => !h.this).map((h) => ({
					key: h.ref,
					pick: { hit: h },
					name: h.name,
					poster: h.poster_url ?? null,
					meta: [h.byline, h.year, rating(h.rating)].filter(Boolean).join(GAP),
					titleId: h.title_id ?? null,
					this: h.this
				}));
	});
	const TONES = ['acquired', 'inplex', 'missing', 'waiting', 'downloading', 'upcoming', 'unmonitored'];
	// a library one's status: the page's (statusOf), else read here (its title: missing,
	// downloading...); one not in the library: the page's own (stateOf: Explore's requested)
	let read = $state<Record<string, { label: string; tone: string } | null>>({}); // (null: gone)
	$effect(() => {
		if (statusOf) return;
		for (const r of rows) {
			const id = r.titleId;
			if (!id || id in read) continue;
			read[id] = { label: tx.chip_in_library, tone: 'acquired' };
			get<Title>(`/titles/${id}`)
				.then((t) => (read[id] = titleStatus(t)))
				.catch((e) => {
					if (e instanceof ApiError && e.status === 404) read[id] = null; // (removed since)
				}); // (a requester can't read it: "in library")
		}
	});
	// on the media server (Plex, Jellyfin, Emby): the page's, else read here once per type
	let server = $state<{ kind: string; app: string; ids: Set<number> } | null>(null);
	$effect(() => {
		const k = kind;
		if (inServer || stateOf || (k !== 'movie' && k !== 'series') || server?.kind === k) return;
		get<S['HaveOut']>('/media-servers/have', { kind: k })
			.then((h) => (server = { kind: k, app: h.app, ids: new Set(h.tmdb_ids) }))
			.catch(() => {}); // (no server, or not allowed: no "In Plex")
	});
	const onServer = (r: Row) => {
		const v = r.pick.video;
		if (!v) return false;
		return inServer ? inServer(v.kind, v.tmdb_id) : !!server && server.kind === v.kind && server.ids.has(v.tmdb_id);
	};
	const appName = $derived(serverApp || server?.app || 'Plex');
	// in the library: as the row says, unless the page knows it's gone since
	const ownId = (r: Row) => (r.titleId && statusOf?.(r.titleId) !== null && read[r.titleId] !== null ? r.titleId : null);
	const status = (r: Row) =>
		(ownId(r) ? (statusOf?.(r.titleId!) ?? read[r.titleId!] ?? { label: tx.chip_in_library, tone: 'acquired' }) : null) ??
		stateOf?.(r.key) ??
		(onServer(r) ? { label: tx.in_app(appName), tone: 'inplex' } : null);
	const title = $derived(
		kind === 'movie' ? tx.related_movies : kind === 'series' ? tx.related_shows : kind === 'music' ? tx.related_music : tx.related_of(noun || kind)
	);

	let scroller = $state<HTMLElement | null>(null);
	let atStart = $state(true);
	let atEnd = $state(true);
	function ends() {
		if (!scroller) return;
		atStart = scroller.scrollLeft <= 4;
		atEnd = scroller.scrollLeft + scroller.clientWidth >= scroller.scrollWidth - 4;
	}
	$effect(() => {
		void rows;
		requestAnimationFrame(ends);
	});
	// downloadable now (ready.svelte.ts): a movie or show, an artist with a new album; not
	// what's in the library
	loadReady();
	function readyOf(r: Row) {
		if (ownId(r) || r.this || onServer(r)) return null;
		if (r.pick.video) return videoMark(r.pick.video.kind, r.pick.video.tmdb_id);
		if (r.pick.artist) return artistMark(r.pick.artist.name);
		return null;
	}
	function watchOf(r: Row): Target | null {
		const v = r.pick.video;
		if (ownId(r) || r.this || onServer(r) || !v || (v.kind !== 'movie' && v.kind !== 'series')) return null;
		return { kind: v.kind, tmdbId: v.tmdb_id };
	}
	const slide = (dir: -1 | 1) => scroller?.scrollBy({ left: dir * scroller.clientWidth * 0.85, behavior: 'smooth' });
</script>

{#if rows.length}
	<section class="related" aria-label={title}>
		<div class="head">
			<h3>{title}</h3>
			{#if collection}<span class="follow"><FollowCollection id={collection} /></span>{/if}
		</div>
		<div class="track" class:square={music}>
			<div class="scroller" bind:this={scroller} onscroll={ends}>
				{#each rows as r (r.key)}
					{@const s = status(r)}
					<button type="button" class="poster" onclick={() => onpick(r.pick)} aria-label={r.name}>
						<span class="pic" use:readyWatch={s ? null : watchOf(r)}>
							<Cover src={r.poster} name={r.name} fill ratio={music ? '1' : '2 / 3'} />
							{#if s && TONES.includes(s.tone)}<span class="chip {s.tone}" title={s.label} aria-label={s.label}><StatusIcon tone={s.tone as StatusTone} /></span>
							{:else}<ReadyMark mark={readyOf(r)} size="1.45rem" inset="0.35rem" />{/if}
						</span>
						<span class="name">{r.name}</span>
						<span class="meta muted">{r.meta}</span>
					</button>
				{/each}
			</div>
			{#if !atStart}<button type="button" class="nav prev" aria-label={tx.explore_left} onclick={() => slide(-1)}><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg></button>{/if}
			{#if !atEnd}<button type="button" class="nav next" aria-label={tx.explore_right} onclick={() => slide(1)}><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg></button>{/if}
		</div>
	</section>
{/if}

<style>
	.head {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0.5rem 1rem;
	}
	.follow {
		display: inline-flex;
		gap: 0.4rem;
		align-items: baseline;
	}
	.related {
		display: grid;
		gap: 0.6rem;
		min-width: 0;
	}
	h3 {
		margin: 0;
		font-size: 1rem;
	}
	.track {
		position: relative;
		min-width: 0;
	}
	.scroller {
		display: grid;
		grid-auto-flow: column;
		grid-auto-columns: clamp(6.5rem, 22vw, 8.5rem);
		gap: 0.75rem;
		overflow-x: auto;
		scroll-snap-type: x proximity;
		scrollbar-width: none;
		padding: 0.4rem 0.4rem 0.2rem;
		margin: -0.4rem -0.4rem 0;
		scroll-padding-inline: 0.4rem; /* (snap to the padding's edge: the first poster's place is 0) */
	}
	.scroller::-webkit-scrollbar {
		display: none;
	}
	.poster {
		all: unset;
		display: grid;
		align-content: start;
		gap: 0.25rem;
		cursor: pointer;
		scroll-snap-align: start;
		min-width: 0;
	}
	.poster:hover:not(:disabled) {
		background: none;
	}
	.poster:focus-visible .pic {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	.square .pic {
		aspect-ratio: 1;
	}
	.pic {
		position: relative;
		aspect-ratio: 2 / 3;
		border-radius: 8px;
		overflow: hidden;
		transition: transform 0.18s ease;
	}
	@media (hover: hover) and (pointer: fine) {
		.poster:hover .pic {
			transform: scale(1.05);
		}
	}
	.chip {
		position: absolute;
		top: 0.35rem;
		right: 0.35rem;
		width: 1.45rem;
		height: 1.45rem;
		border-radius: 50%;
		display: grid;
		place-items: center;
		background: color-mix(in srgb, var(--surface) 85%, transparent);
		border: 1px solid var(--border);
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
		width: 0.9rem;
		height: 0.9rem;
	}
	.name {
		margin-top: 0.3rem;
		font-size: 0.82rem;
		font-weight: 600;
		line-height: 1.3;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.meta {
		font-size: 0.74rem;
		line-height: 1.3;
		min-height: 1.3em;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* ‹ ›: the rows' round see-through buttons, with a mouse, only the way it can go */
	.nav {
		position: absolute;
		top: calc(50% - 1.2rem);
		transform: translateY(-50%);
		width: 40px;
		height: 40px;
		min-height: 0;
		padding: 0;
		border: none;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		background: rgb(0 0 0 / 0.4);
		color: #fff;
		opacity: 0;
		transition: opacity 0.15s;
	}
	.nav:hover:not(:disabled) {
		background: rgb(0 0 0 / 0.6);
	}
	.prev {
		left: 0.3rem;
	}
	.next {
		right: 0.3rem;
	}
	@media (hover: hover) and (pointer: fine) {
		.track:hover .nav,
		.nav:focus-visible {
			opacity: 1;
		}
	}
	@media not ((hover: hover) and (pointer: fine)) {
		.nav {
			display: none;
		}
	}
</style>
