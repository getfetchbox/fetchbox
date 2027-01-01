<script lang="ts">
	// A sideways row's ‹ › (sideRows.ts): as the slideshow's, round, see-through, a thin
	// chevron, on the middle of the posters; a mouse's only (shown with the pointer on the
	// row), and not the way the row can't go. Inside the row's `.track`, after its `.scroller`
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { slide } from './sideRows.ts';

	let { onenter }: { onenter?: () => void } = $props();
</script>

<button type="button" class="nav prev" aria-label={tx.explore_left} onpointerenter={onenter} onclick={(e) => slide(e, -1)}>
	<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
</button>
<button type="button" class="nav next" aria-label={tx.explore_right} onpointerenter={onenter} onclick={(e) => slide(e, 1)}>
	<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
</button>

<style>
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
	:global(.tiles-track) > .nav {
		top: 50%;
	}
	.nav:hover:not(:disabled) {
		background: rgb(0 0 0 / 0.6);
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
		:global(.track:hover) > .nav,
		:global(.track[data-previewing]) > .nav {
			opacity: 1;
		}
	}
	:global(.track[data-start]) > .prev,
	:global(.track[data-end]) > .next {
		display: none;
	}
	@media not ((hover: hover) and (pointer: fine)) {
		.nav {
			display: none;
		}
	}
</style>
