<script lang="ts">
	// Add's search box (every type's, plugin types' too): your past searches of this type
	// listed under it while it has the focus, the ones with the words typed so far when
	// there are some; one chosen searches again. ↑ ↓ move through them, Enter picks, Esc closes;
	// ✕ forgets one, Clear all of this type's.
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { forgetSearch, loadSearches, searches } from './searchHistory.svelte.ts';

	let {
		kind,
		value = $bindable(''),
		placeholder = '',
		label,
		onpick,
		input = $bindable(null),
		quiet = false,
		onkeys
	}: {
		kind: string;
		value?: string;
		placeholder?: string;
		label: string;
		onpick: (q: string) => void;
		input?: HTMLInputElement | null; // (the field itself: focused by a shortcut)
		quiet?: boolean; // (results shown under it: the past searches not listed)
		onkeys?: (e: KeyboardEvent) => void; // (keys the list doesn't take: ↓ into the results)
	} = $props();

	const id = `past-${Math.random().toString(36).slice(2, 8)}`;
	let open = $state(false);
	let at = $state(-1);
	$effect(() => loadSearches(kind));
	const shown = $derived.by(() => {
		const w = value.trim().toLowerCase();
		const all = searches[kind] ?? [];
		return (w ? all.filter((x) => x.toLowerCase().includes(w) && x.toLowerCase() !== w) : all).slice(0, 8);
	});
	const listed = $derived(open && !quiet && shown.length > 0);

	function choose(q: string) {
		value = q;
		open = false;
		at = -1;
		onpick(q);
	}
	function keys(e: KeyboardEvent) {
		if (e.key === 'Escape' && listed) {
			e.preventDefault();
			e.stopPropagation();
			open = false;
			at = -1; // (opened again: from the top)
		} else if (e.key === 'ArrowDown' && shown.length && !quiet) {
			e.preventDefault();
			open = true;
			at = (at + 1) % shown.length;
		} else if (e.key === 'ArrowUp' && listed) {
			e.preventDefault();
			at = at <= 0 ? shown.length - 1 : at - 1;
		} else if (e.key === 'Enter' && listed && at >= 0) {
			e.preventDefault();
			choose(shown[at]);
		} else onkeys?.(e);
	}
</script>

<div class="box grow">
	<input
		class="grow"
		bind:this={input}
		bind:value
		{placeholder}
		aria-label={label}
		autocomplete="off"
		aria-controls={listed ? id : undefined}
		onfocus={() => (open = true)}
		onblur={() => ((open = false), (at = -1))}
		oninput={() => ((open = true), (at = -1))}
		onkeydown={keys}
	/>
	{#if listed}
		<!-- (a press here keeps the box's focus: the list stays until one is chosen) -->
		<div class="past" role="presentation" onmousedown={(e) => e.preventDefault()}>
			<ul role="listbox" {id} aria-label={tx.recent_searches}>
				{#each shown as q, i (q)}
					<li role="option" id="{id}-{i}" aria-selected={i === at} class:at={i === at}>
						<button type="button" class="again" tabindex="-1" onclick={() => choose(q)}>
							<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></svg>
							<span>{q}</span>
						</button>
						<button type="button" class="forget" tabindex="-1" aria-label={tx.forget_search(q)} title={tx.forget_search(q)} onclick={() => forgetSearch(kind, q)}>✕</button>
					</li>
				{/each}
			</ul>
			{#if !value.trim()}<button type="button" class="link small clear" tabindex="-1" onclick={() => forgetSearch(kind)}>{tx.clear_recent_searches}</button>{/if}
		</div>
	{/if}
</div>

<style>
	.box {
		position: relative;
		display: flex;
		min-width: 0;
	}
	.box input {
		min-width: 0;
		width: 100%;
	}
	.past {
		position: absolute;
		top: calc(100% + 4px);
		left: 0;
		right: 0;
		z-index: 60;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: var(--radius, 8px);
		box-shadow: 0 6px 20px rgb(0 0 0 / 0.25);
		padding: 0.3rem;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li {
		display: flex;
		align-items: center;
		border-radius: 6px;
	}
	li.at,
	li:hover {
		background: color-mix(in srgb, var(--text) 8%, transparent);
	}
	.again {
		flex: 1;
		min-width: 0;
		display: flex;
		align-items: center;
		gap: 0.5rem;
		padding: 0.45rem 0.5rem;
		border: 0;
		background: none;
		color: var(--text);
		text-align: left;
		font: inherit;
		cursor: pointer;
	}
	.again svg {
		flex: none;
		color: var(--muted);
	}
	.again span {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.forget {
		flex: none;
		border: 0;
		background: none;
		color: var(--muted);
		padding: 0.45rem 0.6rem;
		min-height: 0;
		cursor: pointer;
	}
	.again:hover:not(:disabled),
	.forget:hover:not(:disabled) {
		background: none;
	}
	.forget:hover {
		color: var(--text);
	}
	.clear {
		display: block;
		margin: 0.2rem 0.5rem 0.15rem auto;
	}
</style>
