<script lang="ts">
	// A title you still have that Fetchbox doesn't follow (the Library's Not in Fetchbox): as
	// a library poster, marked as Add's cards mark one not in Fetchbox: ▶ In Plex when the
	// media server has it, else nothing (no Fetchbox status: it isn't in Fetchbox). Chosen:
	// Add's dialog for it (onpick), as on the Add page
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { get, type S } from './api.ts';
	import Cover from './Cover.svelte';
	import StatusIcon from './StatusIcon.svelte';
	import { mediaHave, onServer } from './mediaHave.svelte.ts';

	let { item, subtitle = '', onpick }: { item: S['OutsideItem']; subtitle?: string; onpick: () => void } = $props();

	// an artist's photo, after (as Add's: only what MusicBrainz links to them; initials meanwhile)
	// (by the artist's id alone: the list read again every few seconds while it's still
	// reading gives a new item each time, which mustn't clear the photo and fade it in again)
	let photo = $state<string | null>(null);
	const photoOf = $derived(item.kind === 'music' && !item.poster_url ? item.artist_mbid : null);
	$effect(() => {
		const mb = photoOf;
		photo = null;
		if (!mb) return;
		let live = true;
		get<S['PhotoOut']>('/music/artist-photo', { artist: mb })
			.then((r) => live && (photo = r.photo))
			.catch(() => {});
		return () => {
			live = false;
		};
	});
	// (a library folder's compilations: one card, named in your language)
	const name = $derived(item.compilations ? tx.albums_compilation : item.name);
	const inPlex = $derived(item.where === 'server' || onServer(item.kind, item.tmdb_id));
</script>

<div class="poster-box">
	<button type="button" class="card-poster" title={name} onclick={onpick}>
		<span class="art">
			<Cover src={item.poster_url ?? photo} {name} fill radius="0" />
			{#if inPlex && mediaHave.app}<span class="chip inplex" title={tx.in_app(mediaHave.app)} aria-label={tx.in_app(mediaHave.app)}><StatusIcon tone="inplex" /></span>{/if}
		</span>
		<span class="meta">
			<span class="name">{name}</span>
			<span class="muted small sub">{subtitle}</span>
		</span>
	</button>
</div>

<style>
	/* (as PosterCard: the same poster, chip, name, zoom and outline) */
	.poster-box {
		position: relative;
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.card-poster {
		flex: 1;
		display: flex;
		flex-direction: column;
		min-width: 0;
		padding: 0;
		border: 0;
		background: none;
		color: var(--text);
		font: inherit;
		text-align: left;
		cursor: pointer;
		border-radius: var(--radius);
	}
	.card-poster:hover,
	.card-poster:active {
		background: none;
	}
	.card-poster:focus-visible {
		outline: none;
	}
	.card-poster:focus-visible .art {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	@media (hover: hover) and (pointer: fine) {
		.poster-box:has(.art:hover) {
			z-index: 3;
		}
		.art:hover {
			transform: scale(1.08);
			box-shadow: 0 2px 12px rgb(0 0 0 / 0.3);
		}
	}
	.art {
		position: relative;
		display: block;
		aspect-ratio: 2 / 3;
		border-radius: var(--radius);
		overflow: hidden;
		background-color: var(--surface-2, var(--surface));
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
		background: color-mix(in srgb, var(--surface) 85%, transparent);
		border: 1px solid var(--border);
		backdrop-filter: blur(4px);
		color: var(--ok);
	}
	.chip > :global(svg.status-icon) {
		width: 0.95rem;
		height: 0.95rem;
	}
	.meta {
		padding: 0.8rem 0.1rem 0;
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
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
</style>
