<script lang="ts">
	// A poster's Downloadable mark: a small violet chip with a down arrow at its top right
	// (the status chip's corner, at its size: never both, what's here isn't marked)
	// (violet: no status uses it; green would read as "In library"). Its hover text says the
	// rest (which album or episode, seeders, when it was seen); the resolution isn't said:
	// it's always the default one. Nothing when it isn't known to be downloadable.
	import { ago } from './api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import type { Mark } from './ready.svelte.ts';

	// (inline: beside a name, not over a picture)
	// size and inset: the status chip's where it's shown (Explore's rows, the related row)
	let {
		mark,
		inline = false,
		size = '1.3rem',
		inset = '0.3rem'
	}: { mark: Mark | null; inline?: boolean; size?: string; inset?: string } = $props();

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
	<span class="ready" class:inline style:--size={size} style:--inset={inset} title={text} aria-label={text} role="img">
		<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.8v9.4M3.9 8.3L8 12.4l4.1-4.1" /></svg>
	</span>
{/if}

<style>
	.ready {
		position: absolute;
		top: var(--inset);
		right: var(--inset);
		z-index: 2;
		display: inline-grid;
		place-items: center;
		width: var(--size);
		height: var(--size);
		border-radius: 999px;
		/* (the theme's violet, solid over any picture) */
		color: var(--ready, #c4b5fd);
		background: var(--ready-bg, #2e2152);
		border: 1px solid color-mix(in srgb, var(--ready, #c4b5fd) 60%, transparent);
		box-shadow: 0 1px 3px rgb(0 0 0 / 0.45);
		pointer-events: auto;
	}
	svg {
		width: 62%;
		height: 62%;
		fill: none;
		stroke: currentColor;
		stroke-width: 2.2;
		stroke-linecap: round;
		stroke-linejoin: round;
	}
	.inline {
		position: static;
		vertical-align: middle;
	}
</style>
