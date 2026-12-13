<script lang="ts">
	// Movies or shows to browse, like a streaming app (Add's and Explore's Popular, with a
	// TMDB key): a banner of this week's top titles, rows that scroll sideways (trending,
	// more like what you added last, popular on each streaming service, in cinemas, coming
	// soon, top rated) and genre tiles. With a mouse, resting on a poster opens a preview
	// that plays its trailer (muted); a tap or click opens Add's (Explore's) dialog, or the
	// title's page when it's in the library. Without a TMDB key: onunavailable, and
	// Trending's list stays.
	import { ApiError, get, type S } from './api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { loadFound, local } from '#lib/i18n/found.svelte.ts';
	import Cover from './Cover.svelte';
	import StatusIcon, { type StatusTone } from './StatusIcon.svelte';
	import TrailerViewer, { youtubeId } from './TrailerViewer.svelte';
	import type { Pick } from './Trending.svelte';
	import { untrack } from 'svelte';

	type Item = S['ExploreItem'];
	let {
		kind,
		requesting = false,
		statusOf = () => null,
		inServer = () => false,
		serverApp = '',
		onpick,
		onunavailable
	}: {
		kind: 'movie' | 'series';
		requesting?: boolean;
		statusOf?: (titleId: string) => { label: string; tone: string } | null;
		inServer?: (tmdbId: number) => boolean;
		serverApp?: string;
		onpick: (p: Pick) => void;
		onunavailable: () => void;
	} = $props();

	let data = $state<S['ExploreOut'] | null>(null);
	let error = $state('');
	let genre = $state<{ id: number; name: string } | null>(null);
	let genreItems = $state<Item[] | null>(null);
	$effect(() => {
		const k = kind;
		untrack(() => {
			data = null;
			error = '';
			genre = null;
			at = 0;
		});
		get<S['ExploreOut']>('/trending/explore', { kind: k })
			.then((d) => {
				if (k !== kind) return;
				if (!d.available) return onunavailable();
				data = d;
				void loadFound([...d.hero, ...d.rows.flatMap((r) => r.items)]);
			})
			.catch((e) => k === kind && (error = e instanceof ApiError ? e.message : String(e)));
	});
	async function openGenre(g: { id: number; name: string }) {
		genre = g;
		genreItems = null;
		try {
			genreItems = await get<Item[]>('/trending/explore/genre', { kind, genre: g.id });
			void loadFound(genreItems);
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}

	// a title's status: the Library's chip (top right, its icon and colour; its words on
	// hover and for screen readers)
	const TONES: string[] = ['acquired', 'inplex', 'missing', 'downloading', 'upcoming', 'unmonitored'];
	const name = (i: Item) => local(i)?.name || i.name;
	const poster = (i: Item) => local(i)?.poster_url || i.poster_url;
	const status = (i: Item) => (i.title_id ? statusOf(i.title_id) : null) ?? (inServer(i.tmdb_id) ? { label: tx.in_app(serverApp), tone: 'inplex' } : null);
	// a title in the library: its page (for a requester: Explore's dialog, which says so)
	function pick(i: Item) {
		closePreview();
		if (i.title_id && !requesting) location.assign(`/title/${i.title_id}`);
		else onpick({ summary: i });
	}
	function rowName(r: S['ExploreRow']): string {
		switch (r.key) {
			case 'trending':
				return tx.explore_trending;
			case 'because':
				return tx.explore_because(r.because);
			case 'service':
				return data?.source === 'open' ? tx.explore_new_on(r.service) : tx.explore_on(r.service);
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
		}
		return r.key;
	}

	// ---- the banner: this week's top few, one at a time (by itself every 8 s, not while
	// the pointer is on it, nor for anyone who'd rather nothing moved)
	let at = $state(0);
	let resting = $state(false);
	$effect(() => {
		const n = data?.hero.length ?? 0;
		if (n < 2 || resting || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
		const t = setInterval(() => (at = (at + 1) % n), 8000);
		return () => clearInterval(t);
	});
	const hero = $derived(data?.hero[at] ?? null);
	// "2026 · ★ 7.4 · Action, Adventure"
	const genreNames = $derived(new Map((data?.genres ?? []).map((g) => [g.id, g.name])));
	const heroFacts = (i: Item) =>
		[meta(i), (i.genre_ids ?? []).map((g) => genreNames.get(g)).filter(Boolean).slice(0, 3).join(', ')].filter(Boolean).join(' · ');

	// ---- trailers: a title's, read once (its details); the viewer plays them with sound
	const trailers = new Map<string, Promise<S['Video'][]>>();
	function trailersOf(i: Item): Promise<S['Video'][]> {
		const key = `${i.kind}:${i.tmdb_id}`;
		let p = trailers.get(key);
		if (!p) {
			p = get<S['MovieDetail'] | S['SeriesDetail']>(`/discovery/${i.kind === 'movie' ? 'movies' : 'series'}/${i.tmdb_id}`)
				.then((d) => (d.trailers?.length ? d.trailers : d.trailer_url ? [{ url: d.trailer_url, name: null, type: 'Trailer', official: true }] : []))
				.catch(() => []);
			trailers.set(key, p);
		}
		return p;
	}
	let playing = $state<S['Video'][] | null>(null);
	async function playTrailer(i: Item) {
		closePreview();
		const t = await trailersOf(i);
		if (t.length) playing = t;
	}

	// ---- the preview (a mouse resting on a poster): over the page, its trailer playing muted
	const CLEAR = 64; // px kept free at a row's ends for its ‹ ›
	type Preview = { item: Item; left: number; top: number; width: number; video: string | null; playing: boolean };
	let preview = $state<Preview | null>(null);
	let restTimer: ReturnType<typeof setTimeout> | undefined;
	const canHover = () => matchMedia('(hover: hover) and (pointer: fine)').matches;
	function rest(e: PointerEvent, i: Item) {
		if (e.pointerType !== 'mouse' || !canHover()) return;
		clearTimeout(restTimer);
		const el = e.currentTarget as HTMLElement;
		restTimer = setTimeout(async () => {
			const r = el.getBoundingClientRect();
			// inside its row, clear of the row's ‹ › (CLEAR at each end)
			const track = el.closest('.track') as HTMLElement | null;
			previewing?.removeAttribute('data-previewing');
			previewing = track;
			track?.setAttribute('data-previewing', ''); // (its ‹ › stay shown under the card)
			const row = track?.getBoundingClientRect() ?? { left: 16, right: window.innerWidth - 16 };
			const lo = Math.max(16, row.left + CLEAR);
			const hi = Math.min(window.innerWidth - 16, row.right - CLEAR);
			const width = Math.min(340, hi - lo);
			const left = Math.min(Math.max(lo, r.left + r.width / 2 - width / 2), hi - width);
			const top = Math.max(8, Math.min(r.top - 24, window.innerHeight - 380));
			preview = { item: i, left, top, width, video: null, playing: false };
			const t = await trailersOf(i);
			const id = youtubeId(t[0]?.url);
			if (preview?.item === i && id) preview = { ...preview, video: id };
		}, 650);
	}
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
		previewing?.removeAttribute('data-previewing');
		previewing = null;
	}
	const YT = 'https://www.youtube-nocookie.com';
	const embed = (id: string) =>
		`${YT}/embed/${id}?autoplay=1&mute=1&controls=0&playsinline=1&loop=1&playlist=${id}&modestbranding=1&rel=0&enablejsapi=1&origin=${encodeURIComponent(location.origin)}`;
	// the still picture stays until the player says it's playing; one that can't play here
	// (not allowed embedded, gone) never shows its error screen
	function listen(e: Event) {
		(e.currentTarget as HTMLIFrameElement).contentWindow?.postMessage(JSON.stringify({ event: 'listening', id: 1, channel: 'widget' }), YT);
	}
	function heard(e: MessageEvent) {
		if (e.origin !== YT || !preview?.video || typeof e.data !== 'string') return;
		try {
			const m = JSON.parse(e.data);
			if (m.event === 'onError') preview = { ...preview, video: null };
			else if (m.info?.playerState === 1 && !preview.playing) preview = { ...preview, playing: true };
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
	const meta = (i: Item) => [i.year, i.rating ? `★ ${i.rating.toFixed(1)}` : null].filter(Boolean).join(' · ');
</script>

<svelte:window onscroll={closePreview} onmessage={heard} />

{#snippet arrows()}
	<!-- as the slideshow's: round, see-through, a thin chevron -->
	<button type="button" class="nav prev" aria-label={tx.explore_left} onpointerenter={closePreview} onclick={(e) => slide(e, -1)}>
		<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
	</button>
	<button type="button" class="nav next" aria-label={tx.explore_right} onpointerenter={closePreview} onclick={(e) => slide(e, 1)}>
		<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
	</button>
{/snippet}

{#snippet card(i: Item)}
	{@const s = status(i)}
	<button type="button" class="card" onclick={() => pick(i)} aria-label={name(i)}>
		<span class="pic" role="presentation" onpointerenter={(e) => rest(e, i)} onpointerleave={leave}>
			<Cover src={poster(i)} name={name(i)} fill />
			{#if s && TONES.includes(s.tone)}<span class="chip {s.tone}" title={s.label} aria-label={s.label}><StatusIcon tone={s.tone as StatusTone} /></span>{/if}
		</span>
		<span class="name">{name(i)}</span>
		<span class="meta muted">{meta(i)}</span>
	</button>
{/snippet}

{#if error}
	<p class="notice error small">{error}</p>
{:else if !data}
	<div class="hero ghost" aria-hidden="true"></div>
	<div class="ghost-row" aria-hidden="true">{#each Array(7) as _, n (n)}<span></span>{/each}</div>
{:else if genre}
	<div class="genre-head">
		<button type="button" class="link" onclick={() => (genre = null)}>‹ {tx.explore_back}</button>
		<h3>{genre.name}</h3>
	</div>
	{#if genreItems === null}
		<div class="ghost-row" aria-hidden="true">{#each Array(7) as _, n (n)}<span></span>{/each}</div>
	{:else}
		<div class="grid">{#each genreItems as i (i.tmdb_id)}{@render card(i)}{/each}</div>
	{/if}
{:else}
	{#if hero}
		<section class="hero" class:tall={!hero.backdrop_url} aria-label={rowName(data.rows[0])} use:swipe={(dir) => data && (at = (at + dir + data.hero.length) % data.hero.length)} onpointerenter={() => (resting = true)} onpointerleave={() => (resting = false)}>
			{#key hero.tmdb_id}
				{#if hero.backdrop_url}<img class="backdrop" src={hero.backdrop_url} alt="" />
				{:else}
					<!-- no wide picture (films without a TMDB key): its poster, over a blurred copy -->
					<img class="backdrop blurred" src={poster(hero)} alt="" />
					<img class="hero-poster" src={poster(hero)} alt="" />
				{/if}
			{/key}
			<div class="shade"></div>
			<div class="copy">
				<h3>{name(hero)}</h3>
				<p class="facts">{heroFacts(hero)}</p>
				{#if (local(hero)?.overview || hero.overview)}<p class="about">{local(hero)?.overview || hero.overview}</p>{/if}
				<div class="buttons">
					{#if hero.title_id && !requesting}
						<a class="button primary" href="/title/{hero.title_id}">{tx.explore_open}</a>
					{:else}
						<button type="button" class="primary" onclick={() => pick(hero)}>{requesting ? tx.request : tx.nav_add}</button>
					{/if}
					<button type="button" onclick={() => playTrailer(hero)}>▶ {tx.trailer}</button>
				</div>
			</div>
			{#if data.hero.length > 1}
				<div class="dots">
					{#each data.hero as h, n (h.tmdb_id)}<button type="button" class:on={n === at} aria-label={name(h)} onclick={() => (at = n)}></button>{/each}
				</div>
			{/if}
		</section>
	{/if}

	{#each data.rows as r, n (`${r.key}:${r.service}:${n}`)}
		<section class="row-wrap" aria-label={rowName(r)}>
			<h3 class="row-name">
				{#if r.service_logo}<img class="logo" src={r.service_logo} alt="" />{/if}{rowName(r)}
			</h3>
			<div class="track" use:ends>
				<div class="scroller" use:dragScroll>{#each r.items as i (i.tmdb_id)}{@render card(i)}{/each}</div>
				{@render arrows()}
			</div>
		</section>
		{#if n === 0 && data.genres.length}
			<section class="row-wrap" aria-label={tx.explore_genres}>
				<h3 class="row-name">{tx.explore_genres}</h3>
				<div class="track tiles-track" use:ends>
					<div class="scroller tiles" use:dragScroll>
						{#each data.genres as g (g.id)}
							<button type="button" class="tile" onclick={() => openGenre(g)}>
								{#if g.backdrop_url}<img src={g.backdrop_url} alt="" loading="lazy" />{/if}
								<span>{g.name}</span>
							</button>
						{/each}
					</div>
					{@render arrows()}
				</div>
			</section>
		{/if}
	{/each}
	<p class="credit muted small">
		{#if data.source === 'open'}{kind === 'movie' ? tx.explore_credit_films : tx.explore_credit_tvmaze}
		{:else}{tx.explore_credit_tmdb}{#if data.rows.some((r) => r.key === 'service')} {tx.explore_justwatch}{/if}{/if}
	</p>
{/if}

{#if preview}
	{@const i = preview.item}
	<div class="preview" style:left="{preview.left}px" style:top="{preview.top}px" style:width="{preview.width}px" role="dialog" aria-label={name(i)} tabindex="-1" onpointerleave={leave}>
		<div class="screen">
			{#if i.backdrop_url}<img src={i.backdrop_url} alt="" />
			{:else if poster(i)}<img class="blurred" src={poster(i)} alt="" /><img class="mini" src={poster(i)} alt="" />{/if}
			{#if preview.video}
				<iframe class:shown={preview.playing} src={embed(preview.video)} title={tx.trailer} allow="autoplay; encrypted-media" referrerpolicy="strict-origin-when-cross-origin" onload={listen}></iframe>
			{/if}
		</div>
		<div class="p-body">
			<strong>{name(i)}</strong>
			<span class="muted small">{meta(i)}</span>
			{#if local(i)?.overview || i.overview}<p class="small p-about">{local(i)?.overview || i.overview}</p>{/if}
			<div class="buttons">
				{#if i.title_id && !requesting}<a class="button primary small" href="/title/{i.title_id}">{tx.explore_open}</a>
				{:else}<button type="button" class="primary small" onclick={() => pick(i)}>{requesting ? tx.request : tx.nav_add}</button>{/if}
				<button type="button" class="small" onclick={() => playTrailer(i)}>▶ {tx.trailer}</button>
			</div>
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
		aspect-ratio: 21 / 8;
		min-height: 17rem;
		max-height: 30rem;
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
		animation: fade 0.6s ease;
	}
	.hero.ghost {
		animation: pulse 1.4s ease-in-out infinite;
	}
	.backdrop {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: cover;
		animation: fade 0.6s ease;
	}
	.shade {
		position: absolute;
		inset: 0;
		background: linear-gradient(90deg, rgb(0 0 0 / 0.82) 0%, rgb(0 0 0 / 0.55) 40%, rgb(0 0 0 / 0) 75%),
			linear-gradient(0deg, rgb(0 0 0 / 0.55), rgb(0 0 0 / 0) 45%);
	}
	.copy {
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
	.buttons {
		display: flex;
		gap: 0.5rem;
		flex-wrap: wrap;
		margin-top: 0.25rem;
	}
	.copy .buttons button:not(.primary) {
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
	.chip.missing {
		color: var(--warn);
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
	.meta {
		font-size: 0.75rem;
		line-height: 1.3;
		margin-top: -0.15rem;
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
	.screen iframe,
	.screen img {
		width: 100%;
		height: 100%;
		border: 0;
		object-fit: cover;
		display: block;
	}
	.p-body {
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
