<script lang="ts">
	// A poster's Downloadable mark: a small chip at its bottom left ("↓ 1080p"); its hover
	// text says the rest (seeders, which episode or album, when it was seen). Nothing when
	// it isn't known to be downloadable.
	import { ago } from './api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import type { Mark } from './ready.svelte.ts';

	// (inline: beside a name, not over a picture)
	let { mark, small = false, inline = false }: { mark: Mark | null; small?: boolean; inline?: boolean } = $props();

	const text = $derived.by(() => {
		if (!mark) return '';
		const parts = [tx.ready_downloadable(mark.quality)];
		if (mark.album) parts.push(mark.album);
		if (mark.episode) parts.push(mark.episode);
		parts.push(mark.seeders == null ? tx.ready_usenet : tx.ready_seeders(mark.seeders));
		parts.push(tx.ready_seen(ago(mark.checked_at)));
		return parts.join(' · ');
	});
</script>

{#if mark}
	<span class="ready" class:small class:inline title={text} aria-label={text} role="img"><span aria-hidden="true">↓</span> {mark.quality}</span>
{/if}

<style>
	.ready {
		position: absolute;
		left: 0.35rem;
		bottom: 0.35rem;
		z-index: 2;
		display: inline-flex;
		align-items: center;
		gap: 0.2rem;
		padding: 0.1rem 0.4rem;
		border-radius: 999px;
		font-size: 0.72rem;
		font-weight: 700;
		line-height: 1.4;
		white-space: nowrap;
		/* (the theme's "all good" colours, solid over any picture) */
		color: var(--ok);
		background: var(--ok-bg);
		border: 1px solid color-mix(in srgb, var(--ok) 55%, transparent);
		box-shadow: 0 1px 3px rgb(0 0 0 / 0.45);
		pointer-events: auto;
	}
	.inline {
		position: static;
		vertical-align: middle;
	}
	.small {
		font-size: 0.66rem;
		padding: 0.05rem 0.32rem;
	}
</style>
