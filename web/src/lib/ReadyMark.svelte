<script lang="ts">
	// A poster's Downloadable mark: a small violet chip with a down arrow at its bottom left
	// (violet: no status uses it; green would read as "In library"). Its hover text says the
	// rest (which album or episode, seeders, when it was seen); the resolution isn't said:
	// it's always the default one. Nothing when it isn't known to be downloadable.
	import { ago } from './api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import type { Mark } from './ready.svelte.ts';

	// (inline: beside a name, not over a picture)
	let { mark, small = false, inline = false }: { mark: Mark | null; small?: boolean; inline?: boolean } = $props();

	const text = $derived.by(() => {
		if (!mark) return '';
		const parts = [tx.ready_downloadable];
		if (mark.album) parts.push(mark.album);
		if (mark.episode) parts.push(mark.episode);
		parts.push(mark.seeders == null ? tx.ready_usenet : tx.ready_seeders(mark.seeders));
		parts.push(tx.ready_seen(ago(mark.checked_at)));
		return parts.join(' · ');
	});
</script>

{#if mark}
	<span class="ready" class:small class:inline title={text} aria-label={text} role="img">
		<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.8v9.4M3.9 8.3L8 12.4l4.1-4.1" /></svg>
	</span>
{/if}

<style>
	.ready {
		position: absolute;
		left: 0.35rem;
		bottom: 0.35rem;
		z-index: 2;
		display: inline-grid;
		place-items: center;
		width: 1.45rem;
		height: 1.45rem;
		border-radius: 999px;
		/* (the theme's violet, solid over any picture) */
		color: var(--ready, #c4b5fd);
		background: var(--ready-bg, #2e2152);
		border: 1px solid color-mix(in srgb, var(--ready, #c4b5fd) 60%, transparent);
		box-shadow: 0 1px 3px rgb(0 0 0 / 0.45);
		pointer-events: auto;
	}
	svg {
		width: 0.9rem;
		height: 0.9rem;
		fill: none;
		stroke: currentColor;
		stroke-width: 2.2;
		stroke-linecap: round;
		stroke-linejoin: round;
	}
	.small {
		width: 1.25rem;
		height: 1.25rem;
	}
	.small svg {
		width: 0.78rem;
		height: 0.78rem;
	}
	.inline {
		position: static;
		vertical-align: middle;
	}
</style>
