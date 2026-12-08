<script lang="ts">
	// A settings card shown as one line (its name, a summary of what's set, its status)
	// that opens to everything in it; open from the start when something needs a look
	// (its folder not online).
	import type { Snippet } from 'svelte';
	import { srv } from '#lib/i18n/serverText.ts';

	let {
		title,
		summary = '',
		status = null,
		statusNote = '',
		children
	}: {
		title: string;
		summary?: string;
		status?: string | null;
		statusNote?: string;
		children: Snippet;
	} = $props();

	let opened = $state<boolean | null>(null); // null: as its status says
	const open = $derived(opened ?? (!!status && status !== 'online'));
</script>

<div class="card stack fold" class:open>
	<div class="fold-row">
		<h3>
			<button type="button" class="fold-head" aria-expanded={open} onclick={() => (opened = !open)}>
				<svg class="chev" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3l5 5-5 5" /></svg>
				<span class="names">
					<span class="name">{title}</span>
					{#if summary && !open}<span class="summary muted small">{summary}</span>{/if}
				</span>
			</button>
		</h3>
		{#if status}<span class="badge {status === 'online' ? 'ok' : 'warn'}" title={srv(statusNote)}>{srv(status)}</span>{/if}
	</div>
	{#if open}{@render children()}{/if}
</div>

<style>
	.fold-row {
		display: flex;
		align-items: center;
		gap: 0.6rem;
		min-width: 0;
	}
	.fold-row h3 {
		flex: 1;
		min-width: 0;
		margin: 0;
		font-size: inherit;
	}
	.name {
		font-size: 1.05rem;
		font-weight: 700;
	}
	.fold-head {
		display: flex;
		align-items: center;
		gap: 0.6rem;
		width: 100%;
		min-width: 0;
		background: none;
		border: 0;
		padding: 0;
		font: inherit;
		color: inherit;
		text-align: left;
		cursor: pointer;
	}
	.names {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0.2rem 0.75rem;
	}
	.summary {
		font-weight: 400;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.chev {
		width: 0.9rem;
		height: 0.9rem;
		flex: none;
		fill: none;
		stroke: currentColor;
		stroke-width: 2;
		color: var(--muted);
		transition: transform 0.15s;
	}
	.open .chev {
		transform: rotate(90deg);
	}
	.badge {
		flex: none;
	}
	@media (prefers-reduced-motion: reduce) {
		.chev {
			transition: none;
		}
	}
</style>
