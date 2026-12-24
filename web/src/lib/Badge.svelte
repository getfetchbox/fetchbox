<script lang="ts">
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { STATE_LABELS } from './api.ts';
	import { looksFor } from './serverWatch.svelte.ts';
	import { mediaHave } from './mediaHave.svelte.ts';
	import StatusIcon, { type StatusTone } from './StatusIcon.svelte';

	// ``monitored``: whether it's wanted (ticked). Missing means wanted and not here; not
	// ticked and not here is "Not wanted" (every kind of media alike). ``iconOnly``: just
	// its icon, its words its tooltip and what a screen reader says (a title page's rows,
	// kept to one line)
	// ``askedOnly``: searched for only when asked (locked, or held): missing, it's Still to
	// get rather than Looking for it (as everything is with Search automatically off)
	// ``onServer``: held (added while the media server had it) and it still has it: In Plex
	// ``why``: what its hover text adds to a Still to get (TMDB no longer has it)
	let { state: given, monitored, askedOnly = false, onServer = false, why = '', iconOnly = false }: { state: string; monitored?: boolean; askedOnly?: boolean; onServer?: boolean; why?: string; iconOnly?: boolean } = $props();
	const state = $derived(
		given !== 'missing' || monitored === false ? given : onServer ? 'inplex' : looksFor(askedOnly) ? 'missing' : 'waiting'
	);
	const words = $derived(state === 'inplex' ? tx.in_app(mediaHave.app) : (STATE_LABELS[state] ?? state));
	const hover = $derived(why && state === 'waiting' ? `${words} · ${why}` : words);
	const tone: Record<string, string> = {
		acquired: 'ok',
		downloading: 'info',
		grabbed: 'info',
		importing: 'info',
		searching: 'info',
		inplex: 'ok',
		missing: 'info', // (Fetchbox is on it: blue, as downloading)
		waiting: 'warn' // (your move)
	};
	// its status icon (the same everywhere), before its words
	const icon: Record<string, StatusTone> = {
		acquired: 'acquired',
		downloading: 'downloading',
		grabbed: 'downloading',
		importing: 'downloading',
		searching: 'missing',
		inplex: 'inplex',
		missing: 'missing',
		waiting: 'waiting'
	};
	const unwanted = $derived(given === 'missing' && monitored === false);
</script>

{#if unwanted && iconOnly}<span class="muted small not-wanted" role="img" title={tx.not_monitored} aria-label={tx.not_monitored}><StatusIcon tone="unmonitored" /></span>
{:else if unwanted}<span class="muted small not-wanted"><StatusIcon tone="unmonitored" />{tx.not_monitored}</span>
{:else if iconOnly && icon[state]}<span class="badge icon-only {tone[state] ?? ''}" role="img" title={hover} aria-label={hover}><StatusIcon tone={icon[state]} /></span>
{:else}<span class="badge {tone[state] ?? ''}" title={hover === words ? undefined : hover}>{#if icon[state]}<StatusIcon tone={icon[state]} />{/if}{words}</span>{/if}

<style>
	.badge,
	.not-wanted {
		display: inline-flex;
		align-items: center;
		gap: 0.3em;
	}
	.icon-only {
		padding: 0.25em;
		border-radius: 999px;
	}
</style>
