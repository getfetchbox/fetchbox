<script lang="ts">
	// The one search box, in the top bar on every page: everything searched at once, on Enter.
	// On Add (Explore for someone who asks for things) the results show on the page itself;
	// anywhere else in a panel under the box (a phone: the whole screen), with "See all
	// results" for the page's. Wide screens: the box, growing as it's used; narrower: a 🔍
	// that opens it; phones: a 🔍 that opens the search over the page (Back closes it).
	// "/" or Ctrl+K (⌘K) goes to it from anywhere; Esc closes what it opened.
	import { afterNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import { tick } from 'svelte';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import SearchBox from './SearchBox.svelte';
	import QuickResults from './QuickResults.svelte';
	import { rememberSearch } from './searchHistory.svelte.ts';
	import { searchNow, topSearch, type Pick } from './topSearch.svelte.ts';
	import { modalHistory } from './modalHistory.svelte.ts';

	let { requester = false }: { requester?: boolean } = $props();

	const EVERY = 'all';
	const home = $derived(requester ? '/explore' : '/add');
	// (the page showing results itself: Add's own view, not a person's or a musician's page)
	const onHome = $derived(page.url.pathname === home && !page.url.searchParams.has('person') && !page.url.searchParams.has('artist'));
	let input = $state<HTMLInputElement | null>(null);
	let wrap = $state<HTMLElement | null>(null);
	let results = $state<{ first: () => void } | null>(null);
	let panel = $state(false); // the results panel open (not on the results page)
	let sheet = $state(false); // a phone's search over the page
	let wide = $state(false); // the box open (narrower screens) or in use (wide)
	let asked = $state(''); // the words the panel's results are for
	let go = $state(0);
	const phone = () => window.matchMedia('(max-width: 640px)').matches;
	// where the open box and the results go: from the box's place, never off the screen
	// (the box grows leftwards over the menu from its right edge; near the screen's left edge it
	// also moves over, together with its growing, never a jump)
	let place = $state<{ fieldRight: number; fieldWidth: number; panelLeft: number; top: number; panelWidth: number } | null>(null);
	function measure() {
		if (!wrap || phone()) return void (place = null);
		const r = wrap.getBoundingClientRect();
		const vw = document.documentElement.clientWidth;
		const fit = (width: number) => Math.min(Math.max(16, r.right - width), vw - 16 - width);
		const fieldWidth = Math.min(416, vw - 32);
		const panelWidth = Math.min(544, vw - 32);
		place = { fieldRight: r.right - fit(fieldWidth) - fieldWidth, fieldWidth, panelLeft: fit(panelWidth) - r.left, top: r.height + 6, panelWidth };
	}
	$effect(() => {
		if (wide || panel) measure();
	});
	// (measured before it opens: its first frame already where it goes, never somewhere else first)
	function widen() {
		if (!wide) measure();
		wide = true;
	}
	const mh = modalHistory('search');
	$effect(() => mh.onBack(() => (sheet = false)));

	function submit(e: SubmitEvent) {
		e.preventDefault();
		const text = topSearch.q.trim();
		if (text) run(text);
	}
	function run(text: string) {
		rememberSearch(EVERY, text);
		if (onHome && !sheet) {
			// (the page shows them: the search made there; a phone's search screen shows its own)
			searchNow(text);
			closeAll();
			input?.blur();
			return;
		}
		asked = text;
		go++;
		if (!sheet) panel = true;
	}
	function closeAll() {
		panel = false;
		if (sheet) {
			sheet = false;
			void mh.closed();
		}
	}
	// a row chosen: its page (what's here), else the results page with its dialog open
	// (the search closed and the results page reached first: then its dialog, so closing the
	// search's own history entry can't close the dialog too)
	async function pick(p: Pick) {
		const words = asked;
		await leave(home);
		topSearch.pick = p;
		searchNow(words);
	}
	// a row that's a page (what's here, someone): there, the search closed first
	function open(href: string) {
		void leave(href);
	}
	async function seeAll() {
		const words = asked;
		await leave(home);
		searchNow(words);
	}
	async function leave(url: string) {
		panel = false;
		if (sheet) {
			sheet = false;
			await mh.leave(url);
		} else await goto(url);
	}
	// "/" or Ctrl+K: to the box (a phone: the search over the page)
	export async function focus() {
		if (phone()) {
			if (!sheet) {
				sheet = true;
				mh.opened();
				// (words already there: their results under the box at once, never a blank screen)
				const words = topSearch.q.trim();
				if (words) {
					asked = words;
					go++;
				}
			}
		} else widen();
		await tick();
		input?.focus();
		input?.select();
	}
	$effect(() => {
		if (topSearch.focus) void focus();
	});
	function shortcut(e: KeyboardEvent) {
		const t = e.target as HTMLElement | null;
		const typing = !!t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName));
		const dialogOpen = !!document.querySelector('dialog[open]');
		if ((e.key === 'k' || e.key === 'K') && (e.ctrlKey || e.metaKey) && !e.altKey) {
			e.preventDefault();
			void focus();
		} else if (e.key === '/' && !typing && !dialogOpen && !e.ctrlKey && !e.metaKey && !e.altKey) {
			e.preventDefault();
			void focus();
		}
	}
	// a click anywhere else closes the panel (and the box, on narrower screens)
	function away(e: PointerEvent) {
		if (wrap && !wrap.contains(e.target as Node)) {
			panel = false;
			if (!topSearch.q.trim() || document.activeElement !== input) wide = false;
		}
	}
	afterNavigate(() => {
		panel = false;
		if (sheet) sheet = false;
		if (document.activeElement !== input) wide = false; // (not being typed in: back to its place)
	});
	// the focus gone from the box and its results (Tab, a click on the page): back to its place
	function left() {
		setTimeout(() => {
			if (wrap && !wrap.contains(document.activeElement) && !panel) wide = false;
		}, 0);
	}
	// (the box emptied: the panel's results go)
	$effect(() => {
		if (!topSearch.q.trim()) {
			panel = false;
			asked = '';
		}
	});
	function keys(e: KeyboardEvent) {
		if (e.key === 'ArrowDown' && (panel || sheet) && asked) {
			e.preventDefault();
			results?.first();
		} else if (e.key === 'Escape') {
			if (panel) {
				e.preventDefault();
				panel = false;
			} else if (sheet) {
				e.preventDefault();
				closeAll();
			} else {
				input?.blur();
				wide = false;
			}
		}
	}
	const label = $derived(tx.search);
</script>

<svelte:window onkeydown={shortcut} onpointerdown={away} onresize={measure} />

<div class="ts" class:wide class:sheet bind:this={wrap}>
	<button type="button" class="ts-open" aria-label={tx.open_search} title={`${tx.open_search} (/)`} onclick={() => focus()}>
		<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
	</button>
	<form
		class="ts-field"
		role="search"
		onsubmit={submit}
		onfocusin={widen}
		onfocusout={left}
		style={wide && place && !sheet ? `right: ${place.fieldRight}px; width: ${place.fieldWidth}px` : undefined}
	>
		<svg class="ts-glass" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
		<SearchBox kind={EVERY} bind:value={topSearch.q} bind:input placeholder={tx.search_short} {label} quiet={(panel || sheet) && !!asked} onpick={(q) => run(q)} onkeys={keys} />
		{#if !topSearch.q && !wide}<kbd class="ts-key" aria-hidden="true">/</kbd>{/if}
		{#if sheet}<button type="button" class="ts-close small" onclick={closeAll} aria-label={tx.close_search}>{tx.cancel}</button>{/if}
	</form>
	{#if (panel || sheet) && asked}
		<div class="ts-panel" style={place && !sheet ? `left: ${place.panelLeft}px; right: auto; width: ${place.panelWidth}px` : undefined}>
			<QuickResults bind:this={results} q={asked} {go} {requester} onpick={pick} ongo={open} onseeall={seeAll} onclose={() => (closeAll(), input?.focus())} />
		</div>
	{/if}
</div>

<style>
	/* (its place in the bar: what's left beside the menu; it grows over the menu as it's used) */
	.ts {
		position: relative;
		width: 7.5rem;
		height: 2rem;
		flex: 0 0 auto;
	}
	.ts-open {
		display: none;
		align-items: center;
		justify-content: center;
		width: 2.2rem;
		height: 2rem;
		padding: 0;
	}
	.ts-open svg,
	.ts-glass {
		width: 1.1rem;
		height: 1.1rem;
		fill: none;
		stroke: currentColor;
		stroke-width: 2;
		stroke-linecap: round;
	}
	/* the box: as wide as its place, growing leftwards over the menu while it's used */
	.ts-field {
		position: absolute;
		top: 0;
		right: 0;
		width: 100%;
		display: flex;
		align-items: center;
		z-index: 30;
		transition:
			width 0.15s ease,
			right 0.15s ease;
	}
	.ts.wide .ts-field {
		width: min(26rem, calc(100vw - 2rem));
	}
	.ts-glass {
		position: absolute;
		left: 0.6rem;
		color: var(--muted);
		pointer-events: none;
		z-index: 1;
	}
	.ts-field :global(.box) {
		flex: 1 1 auto;
		min-width: 0;
	}
	.ts-field :global(input) {
		padding-left: 2rem;
		height: 2rem;
		background: var(--surface-2);
	}
	.ts-key {
		position: absolute;
		right: 0.55rem;
		padding: 0 0.35rem;
		border: 1px solid var(--border);
		border-radius: 4px;
		font-size: 0.75rem;
		color: var(--muted);
		pointer-events: none;
	}
	.ts-close {
		margin-left: 0.5rem;
		white-space: nowrap;
	}
	/* the results under the box */
	.ts-panel {
		position: absolute;
		top: calc(100% + 0.4rem);
		right: 0;
		width: min(34rem, calc(100vw - 2rem));
		max-height: calc(100vh - 5.5rem);
		overflow-y: auto;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: 10px;
		box-shadow: 0 12px 32px rgb(0 0 0 / 0.35);
		z-index: 40;
	}
	/* the menu in the drawer (the bar couldn't hold it): the box takes the room it left; too
	   little room for one (a narrow window): a 🔍 that opens it */
	:global(header.drawer-mode) .ts {
		flex: 1 1 auto;
		width: auto;
		max-width: 26rem;
		min-width: 2.2rem;
	}
	.ts {
		container: ts / inline-size;
	}
	@container ts (max-width: 7rem) {
		.ts-open {
			display: inline-flex;
		}
		.ts-field,
		.ts-key {
			display: none;
		}
		.ts.wide .ts-field {
			display: flex;
		}
	}
	/* phones: the 🔍 opens the search over the whole page: the box at the top, its results
	   under it */
	@media (max-width: 640px) {
		:global(header.drawer-mode) .ts.sheet {
			max-width: none; /* (the whole screen: the bar's width limit isn't the search screen's) */
		}
		:global(header.drawer-mode) .ts:not(.sheet) {
			flex: 0 0 auto;
			width: 2.2rem;
		}
		.ts:not(.sheet) .ts-open {
			display: inline-flex;
		}
		.ts:not(.sheet) .ts-field,
		.ts-key {
			display: none;
		}
		.ts.sheet {
			position: fixed;
			inset: 0;
			width: auto;
			height: auto;
			z-index: 70;
			background: var(--bg);
			display: flex;
			flex-direction: column;
			padding: calc(0.6rem + env(safe-area-inset-top, 0px)) max(0.75rem, env(safe-area-inset-right, 0px)) 0 max(0.75rem, env(safe-area-inset-left, 0px));
		}
		.ts.sheet .ts-open {
			display: none;
		}
		.ts.sheet .ts-field {
			display: flex;
			position: relative;
			width: 100%;
		}
		.ts.sheet .ts-panel {
			position: static;
			width: auto;
			max-height: none;
			flex: 1;
			margin: 0.6rem -0.75rem 0;
			border: 0;
			border-top: 1px solid var(--border);
			border-radius: 0;
			box-shadow: none;
			background: var(--bg);
		}
	}
</style>
