<script lang="ts" module>
	// One choice in a row's ⋯ menu; '-' draws a line between groups (none at the ends,
	// never two together, so a group that's empty leaves nothing behind).
	export type RowAction = { label: string; run: () => unknown; danger?: boolean; disabled?: boolean; title?: string };
	export type RowItem = RowAction | '-' | null | false | undefined;
</script>

<script lang="ts">
	// A row's ⋯ menu: what can be done to it, listed only when it can be. Drawn over the
	// page (fixed), so a table that scrolls sideways never cuts it off; below the button,
	// or above when there's no room; it follows the button as the page scrolls, and closes
	// on a choice, a click elsewhere, Escape, or its button scrolling out of sight.
	import { tick } from 'svelte';
	import { tx } from '#lib/i18n/index.svelte.ts';

	let { items, label = tx.more_actions, disabled = false }: { items: RowItem[]; label?: string; disabled?: boolean } = $props();

	const shown = $derived.by(() => {
		const out: (RowAction | '-')[] = [];
		for (const it of items) {
			if (!it) continue;
			if (it === '-') {
				if (out.length && out[out.length - 1] !== '-') out.push('-');
			} else out.push(it);
		}
		while (out.length && out[out.length - 1] === '-') out.pop();
		return out;
	});

	let open = $state(false);
	let button = $state<HTMLButtonElement | null>(null);
	let menu = $state<HTMLDivElement | null>(null);
	let left = $state(0);
	let top = $state(0);

	async function place(focus = true) {
		await tick();
		if (!button || !menu) return;
		const b = button.getBoundingClientRect();
		const w = menu.offsetWidth;
		const h = menu.offsetHeight;
		const gap = 6;
		left = Math.max(8, Math.min(b.right - w, window.innerWidth - w - 8));
		top = b.bottom + gap + h <= window.innerHeight - 8 ? b.bottom + gap : Math.max(8, b.top - gap - h);
		if (focus) menu.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({ preventScroll: true });
	}
	function toggle() {
		open = !open;
		if (open) place();
	}
	function close(refocus = false) {
		if (!open) return;
		open = false;
		if (refocus) button?.focus({ preventScroll: true });
	}
	function choose(a: RowAction) {
		close();
		a.run();
	}
	function keys(e: KeyboardEvent) {
		if (!open || !menu) return;
		if (e.key === 'Escape') {
			e.preventDefault();
			close(true);
			return;
		}
		if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
		e.preventDefault();
		const all = [...menu.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')];
		const at = all.indexOf(document.activeElement as HTMLButtonElement);
		const next = e.key === 'ArrowDown' ? (at + 1) % all.length : (at - 1 + all.length) % all.length;
		all[next]?.focus();
	}
	$effect(() => {
		if (!open) return;
		const away = (e: Event) => {
			const t = e.target as Node | null;
			if (t && (menu?.contains(t) || button?.contains(t))) return;
			close();
		};
		// the page scrolled: the menu follows its button; gone off screen, it closes
		const moved = (e: Event) => {
			if (e.target instanceof Node && menu?.contains(e.target)) return;
			const b = button?.getBoundingClientRect();
			if (!b || b.bottom < 0 || b.top > window.innerHeight) close();
			else place(false);
		};
		document.addEventListener('pointerdown', away, true);
		window.addEventListener('scroll', moved, true);
		window.addEventListener('resize', moved);
		return () => {
			document.removeEventListener('pointerdown', away, true);
			window.removeEventListener('scroll', moved, true);
			window.removeEventListener('resize', moved);
		};
	});
</script>

<svelte:window onkeydown={keys} />

{#if shown.length}
	<button
		type="button"
		class="small dots"
		bind:this={button}
		onclick={toggle}
		aria-haspopup="menu"
		aria-expanded={open}
		aria-label={label}
		title={label}
		{disabled}>⋯</button
	>
	{#if open}
		<div class="row-menu" role="menu" bind:this={menu} style:left="{left}px" style:top="{top}px">
			{#each shown as it, i (i)}
				{#if it === '-'}<hr />
				{:else}<button type="button" role="menuitem" class:danger={it.danger} title={it.title} disabled={it.disabled} onclick={() => choose(it)}>{it.label}</button>{/if}
			{/each}
		</div>
	{/if}
{/if}

<style>
	.dots {
		min-width: 2.1rem;
		font-weight: 700;
		letter-spacing: 0.05em;
		line-height: 1.2;
	}
	.row-menu {
		position: fixed;
		z-index: 40;
		min-width: 13rem;
		max-width: min(22rem, calc(100vw - 16px));
		display: grid;
		padding: 0.3rem;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: var(--radius);
		box-shadow: var(--shadow, 0 8px 28px rgb(0 0 0 / 0.35));
		white-space: normal;
		text-align: left;
		font-size: 0.95rem; /* the same in every row, whatever size the row's text is */
		font-weight: 400;
	}
	.row-menu button {
		text-align: left;
		border: 0;
		background: none;
		padding: 0.5rem 0.65rem;
		border-radius: calc(var(--radius) - 2px);
		color: var(--text);
		font: inherit;
		cursor: pointer;
		white-space: normal;
	}
	.row-menu button:hover:not(:disabled),
	.row-menu button:focus-visible {
		background: var(--surface-2);
		outline: none;
	}
	.row-menu button:disabled {
		color: var(--muted);
		cursor: default;
	}
	.row-menu .danger {
		color: var(--error);
	}
	.row-menu hr {
		border: 0;
		border-top: 1px solid var(--border);
		margin: 0.25rem 0.2rem;
	}
</style>
