<script lang="ts">
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { STATE_LABELS } from './api.ts';
	import StatusIcon, { type StatusTone } from './StatusIcon.svelte';

	// ``monitored``: whether it's wanted (ticked). Missing means wanted and not here; not
	// ticked and not here is "Not wanted" (every kind of media alike)
	let { state, monitored }: { state: string; monitored?: boolean } = $props();
	const tone: Record<string, string> = {
		acquired: 'ok',
		downloading: 'info',
		grabbed: 'info',
		importing: 'info',
		searching: 'info',
		missing: 'warn'
	};
	// its status icon (the same everywhere), before its words
	const icon: Record<string, StatusTone> = {
		acquired: 'acquired',
		downloading: 'downloading',
		grabbed: 'downloading',
		importing: 'downloading',
		missing: 'missing'
	};
	const unwanted = $derived(state === 'missing' && monitored === false);
</script>

{#if unwanted}<span class="muted small not-wanted"><StatusIcon tone="unmonitored" />{tx.not_monitored}</span>{:else}<span class="badge {tone[state] ?? ''}">{#if icon[state]}<StatusIcon tone={icon[state]} />{/if}{STATE_LABELS[state] ?? state}</span>{/if}

<style>
	.badge,
	.not-wanted {
		display: inline-flex;
		align-items: center;
		gap: 0.3em;
	}
</style>
