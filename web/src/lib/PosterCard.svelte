<script lang="ts" module>
	import { tx } from '#lib/i18n/index.svelte.ts';
	import type { Title } from './api.ts';
	import { dayText } from './days.ts';
	import { looksFor } from './serverWatch.svelte.ts';
	import { mediaHave, onServer } from './mediaHave.svelte.ts';

	// missing: out, monitored, not here and Fetchbox is looking for it (Looking for it);
	// waiting: the same, but searched for only when asked (Still to get): Search
	// automatically is off, or it's locked or held; inplex: held (added while the media
	// server had it) and the media server still has it (In Plex)
	export type Stage = 'acquired' | 'inplex' | 'missing' | 'waiting' | 'downloading' | 'unmonitored' | 'upcoming';

	const today = () => new Date().toISOString().slice(0, 10);

	/** Where a title stands, for its poster's chip (and every card about it). */
	export function stageOf(t: Title, downloading: boolean): Stage {
		if (downloading) return 'downloading';
		const c = counts(t);
		if (c) {
			// nothing listed yet (a show just announced): not out yet
			if (c.total === 0) return 'upcoming';
			// nothing ticked: Have it when files are there anyway (as a movie), else not monitored
			if (c.monitored === 0) return c.acquired > 0 ? 'acquired' : 'unmonitored';
			// (missing counts only what's out) Looking for it while any of them is looked for
			if (c.missing > 0) {
				if ((c.held ?? 0) >= c.missing && onServer(t.kind, t.tmdb_id)) return 'inplex';
				// (its source no longer has it: searched for only when asked)
				return looksFor((c.asked_only ?? 0) >= c.missing || !!t.gone) ? 'missing' : 'waiting';
			}
			// nothing missing: complete, or nothing out yet (monitored, none here, none out)
			return c.acquired === 0 ? 'upcoming' : 'acquired';
		}
		const w = t.wanted[0];
		if (!w) return 'missing';
		if (!w.monitored && w.state !== 'acquired') return 'unmonitored';
		if (['grabbed', 'downloading', 'importing'].includes(w.state)) return 'downloading';
		if (w.state === 'acquired') return 'acquired';
		// a movie before it's out (by when you said to start searching: cinemas, digital, disc),
		// or with no release date of any kind yet
		if (t.no_release_date || (t.available_from && t.available_from > today())) return 'upcoming';
		if (w.held && onServer(t.kind, t.tmdb_id)) return 'inplex';
		return looksFor(w.asked_only || !!t.gone) ? 'missing' : 'waiting';
	}

	/** Why it's Still to get when its source no longer has it (its hover text). */
	export function goneWhy(t: Pick<Title, 'kind'>): string {
		return t.kind === 'music' ? tx.gone_musicbrainz : tx.gone_tmdb;
	}

	/** What a movie not out yet says about when (its hover text, its page): no release date
	 *  yet; no digital or disc date yet, with its cinema date where known; else the day it
	 *  counts as out. Never a guessed date. */
	export function notOutWords(t: Pick<Title, 'kind' | 'minimum_availability' | 'digital_date' | 'physical_date' | 'theatrical_date' | 'available_from' | 'no_release_date'>): string {
		if (t.no_release_date) return tx.no_release_date_yet;
		if (noHomeDate(t)) return t.theatrical_date ? `${tx.no_digital_or_disc_yet} · ${tx.in_cinemas_on(dayText(t.theatrical_date))}` : tx.no_digital_or_disc_yet;
		return t.available_from ? dayText(t.available_from) : '';
	}

	/** A movie waiting for its digital or disc release with no date known for either: when
	 *  it's out isn't known (automatic search's estimate is never shown as a date). */
	export function noHomeDate(t: Pick<Title, 'kind' | 'minimum_availability' | 'digital_date' | 'physical_date'>): boolean {
		return t.kind === 'movie' && t.minimum_availability === 'released' && !t.digital_date && !t.physical_date;
	}

	/** A show's, artist's or plugin title's counts (a movie has none). */
	export function counts(t: Title): { acquired: number; monitored: number; missing: number; asked_only?: number; held?: number; total: number; noun: string } | null {
		if (t.kind === 'series' && t.episodes) return { ...t.episodes, total: t.episodes.episodes, noun: tx.noun_episodes };
		if (t.kind === 'music' && t.albums) return { ...t.albums, total: t.albums.albums, noun: tx.noun_albums };
		if (t.items) return { ...t.items, total: t.items.items, noun: tx.noun_items };
		return null;
	}

	/** What a card says about a title already added (search results, Trending): as its
	 *  poster's chip and its page say, not just "added"; `detail`, what its hover text adds
	 *  where it's known ("28 of 46 episodes in your library", the date it's out). */
	export function statusOf(t: Title): { label: string; tone: Stage; detail: string } {
		const stage = stageOf(t, false);
		const c = counts(t);
		const label =
			stage === 'acquired'
				? tx.chip_in_library
				: stage === 'inplex'
				? tx.in_app(mediaHave.app)
				: stage === 'downloading'
					? tx.chip_downloading
					: stage === 'unmonitored'
						? tx.chip_not_monitored
						: stage === 'upcoming'
							? tx.chip_not_out_yet
							: stage === 'waiting'
								? c && c.acquired > 0
									? tx.chip_waiting_some(c.noun)
									: tx.chip_waiting
								: c && c.acquired > 0
									? tx.chip_missing_some(c.noun)
									: tx.chip_missing;
		const detail =
			stage === 'waiting' && t.gone
				? goneWhy(t)
				: (stage === 'missing' || stage === 'waiting' || stage === 'acquired') && c && c.total > 0
				? tx.of_in_your_library(c.acquired, c.total, c.noun)
				: stage === 'upcoming' && t.kind === 'movie'
					? notOutWords(t)
					: '';
		return { label, tone: stage, detail };
	}
	// (the generated poster lives in Cover.svelte; re-exported for older imports)
	export { generated } from './Cover.svelte';
</script>

<script lang="ts">
	import { titleName, shownPoster, titlePoster } from '#lib/i18n/titles.svelte.ts';
	import Cover from './Cover.svelte';
	import StatusIcon from './StatusIcon.svelte';

	let {
		title,
		progress = null,
		caption = '',
		subtitle = '',
		note = ''
	}: { title: Title; progress?: number | null; caption?: string; subtitle?: string; note?: string } = $props();

	const stage = $derived(stageOf(title, progress != null));
	const c = $derived(counts(title));
	// as search results and Trending say it (Missing episodes when some are there)
	// (`note`: what's true of it beyond its files, said instead: "Watched · not kept")
	// (the hover text: with what's known beyond the word, "Downloading · 42%")
	const chipLabel = $derived.by(() => {
		if (note) return note;
		const s = statusOf(title);
		const detail = stage === 'downloading' && progress != null ? `${Math.round(progress * 100)}%` : s.detail;
		const words = stage === 'downloading' ? tx.chip_downloading : s.label.replace('✓ ', '');
		return detail ? `${words} · ${detail}` : words;
	});
	const ring = $derived(progress == null ? 0 : Math.max(0.02, Math.min(progress, 1)));
</script>

<!-- the poster opens the title (its page links to TMDB or MusicBrainz) -->
<div class="poster-box">
<a class="card-poster" href="/title/{title.id}" title={titleName(title)}>
	<!-- the title on its colour first; the poster fades in over it (see Cover) -->
	<div class="art">
		<Cover src={shownPoster(title)} fallback={titlePoster(title)} name={titleName(title)} fill radius="0" />
		<span class="chip {stage}" title={chipLabel} aria-label={chipLabel}>
			{#if stage === 'downloading'}
				<svg viewBox="0 0 20 20" aria-hidden="true">
					<circle cx="10" cy="10" r="7.5" class="track" />
					<circle cx="10" cy="10" r="7.5" class="fill" style:stroke-dasharray="{ring * 47.1} 47.1" />
				</svg>
			{:else}
				<StatusIcon tone={stage} />
			{/if}
		</span>
		{#if c && c.total > 0}
			<span class="bar" title={tx.of_in_your_library(c.acquired, c.total, c.noun)} aria-label={tx.of_in_your_library(c.acquired, c.total, c.noun)}>
				<span style:width="{Math.min(100, (100 * c.acquired) / c.total)}%"></span>
			</span>
		{/if}
		{#if caption}<span class="caption">{caption}</span>{/if}
	</div>
	<div class="meta">
		<div class="name">{titleName(title)}</div>
		<div class="muted small sub">
			<span>{subtitle}{#if title.rating}{subtitle ? ' · ' : ''}<span class="star" title={tx.viewers_rating}>★ {title.rating.toFixed(1)}</span>{/if}</span>
		</div>
	</div>
</a>
</div>

<style>
	.poster-box {
		position: relative;
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.poster-box > .card-poster {
		flex: 1;
	}
	.card-poster {
		display: flex;
		flex-direction: column;
		color: var(--text);
		text-decoration: none;
		min-width: 0;
		border-radius: var(--radius);
		transition: transform 0.15s ease, box-shadow 0.15s ease;
	}
	.card-poster:hover {
		text-decoration: none;
	}
	/* the pointer on it: a slight zoom (as Add's posters); the keyboard: an outline */
	.card-poster:focus-visible .art {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	@media (hover: hover) and (pointer: fine) {
		.poster-box:has(.art:hover) {
			z-index: 3; /* (over its neighbours) */
		}
		.art:hover {
			transform: scale(1.08);
			box-shadow: 0 2px 12px rgb(0 0 0 / 0.3);
		}
	}
	.art {
		position: relative;
		aspect-ratio: 2 / 3;
		border-radius: var(--radius);
		overflow: hidden;
		background-color: var(--surface-2, var(--surface));
		background-size: cover;
		background-position: center;
		border: 1px solid var(--border);
		transition:
			transform 0.18s ease,
			box-shadow 0.18s ease;
	}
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
	.chip.unmonitored {
		color: var(--muted);
	}
	.chip.upcoming {
		color: var(--muted);
	}
	.chip svg {
		width: 1.2rem;
		height: 1.2rem;
		transform: rotate(-90deg);
	}
	/* the status icon (StatusIcon: the same everywhere), a little bigger in the chip */
	.chip > :global(svg.status-icon) {
		width: 0.95rem;
		height: 0.95rem;
		transform: none;
	}
	.chip .track {
		fill: none;
		stroke: var(--border);
		stroke-width: 2.5;
	}
	.chip .fill {
		fill: none;
		stroke: var(--accent);
		stroke-width: 2.5;
		stroke-linecap: round;
		transition: stroke-dasharray 0.4s ease;
	}
	.bar {
		position: absolute;
		left: 0;
		right: 0;
		bottom: 0;
		height: 4px;
		background: color-mix(in srgb, var(--surface) 70%, transparent);
	}
	.bar span {
		display: block;
		height: 100%;
		background: var(--ok);
	}
	.caption {
		position: absolute;
		left: 0;
		right: 0;
		bottom: 0;
		padding: 1.2rem 0.45rem 0.35rem;
		font-size: 0.75rem;
		font-weight: 600;
		color: #fff;
		background: linear-gradient(transparent, rgb(0 0 0 / 0.75));
	}
	.meta {
		padding: 0.8rem 0.1rem 0; /* (clear of its poster grown on hover) */
		display: grid;
		gap: 0.1rem;
	}
	.name {
		font-weight: 600;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.sub {
		display: flex;
		justify-content: space-between;
		gap: 0.4rem;
	}
	.star {
		white-space: nowrap;
	}
</style>
