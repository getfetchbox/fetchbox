<script lang="ts" module>
	export type PickItem = { key: string; label: string; detail?: string; locked?: { label: string; here: boolean } }; // (locked: yours already, said so, ticked for good: here, or looked for)
	export type PickGroup = { key: string; label: string; items: PickItem[] };
</script>

<script lang="ts">
	// What of an album or a show to get, ticked (Add's dialog): a Select all over everything
	// (all ticked, none, or some: –), and over each group (a season, a disc) its own, as the
	// Queue's and a show's seasons are; a group of many opens to its items. One group alone
	// (an album on one disc): just its items.
	import { tx } from '#lib/i18n/index.svelte.ts';

	let {
		groups,
		chosen = $bindable(),
		disabled = false,
		label
	}: { groups: PickGroup[]; chosen: Set<string>; disabled?: boolean; label: string } = $props();

	const every = $derived(groups.flatMap((g) => g.items.map((i) => i.key)));
	const count = $derived(every.filter((k) => chosen.has(k)).length);
	const inGroup = (g: PickGroup) => g.items.filter((i) => chosen.has(i.key)).length;
	const fixed = $derived(new Set(groups.flatMap((g) => g.items.filter((i) => i.locked).map((i) => i.key))));
	const set = (keys: string[], on: boolean) => {
		const next = new Set(chosen);
		for (const k of keys) {
			if (on || fixed.has(k)) next.add(k);
			else next.delete(k);
		}
		chosen = next;
	};
	// a group opens by itself when only some of it is ticked (what was picked shows)
	let open = $state<Record<string, boolean>>({});
	const isOpen = (g: PickGroup) => open[g.key] ?? (inGroup(g) > 0 && inGroup(g) < g.items.length);
</script>

<div class="picklist" role="group" aria-label={label}>
	<label class="inline check all">
		<input
			type="checkbox"
			checked={every.length > 0 && count === every.length}
			indeterminate={count > 0 && count < every.length}
			onchange={(e) => set(every, e.currentTarget.checked)}
			disabled={disabled || fixed.size === every.length}
		/>
		{count && count < every.length ? tx.n_selected(count) : tx.select_all}
	</label>
	{#if groups.length === 1}
		<ul>
			{#each groups[0].items as i (i.key)}
				<li>
					<label class="inline check">
						<input type="checkbox" checked={chosen.has(i.key) || !!i.locked} onchange={(e) => set([i.key], e.currentTarget.checked)} disabled={disabled || !!i.locked} />
						<span class="name">{i.label}</span>{#if i.detail}<span class="muted small">{i.detail}</span>{/if}{#if i.locked}<span class="mine small" class:here={i.locked.here}>{i.locked.label}</span>{/if}
					</label>
				</li>
			{/each}
		</ul>
	{:else}
		{#each groups as g (g.key)}
			{@const n = inGroup(g)}
			<div class="group">
				<div class="group-head">
					<label class="inline check">
						<input
							type="checkbox"
							aria-label={g.label}
							checked={n > 0 && n === g.items.length}
							indeterminate={n > 0 && n < g.items.length}
							onchange={(e) => set(
								g.items.map((i) => i.key),
								e.currentTarget.checked
							)}
							disabled={disabled || g.items.every((i) => i.locked)}
						/>
						<span class="name">{g.label}</span>
					</label>
					<button type="button" class="link small" aria-expanded={isOpen(g)} onclick={() => (open[g.key] = !isOpen(g))}>
						{n === g.items.length ? tx.picked_all(g.items.length) : tx.picked_some(n, g.items.length)}
						{isOpen(g) ? '▴' : '▾'}
					</button>
				</div>
				{#if isOpen(g)}
					<ul>
						{#each g.items as i (i.key)}
							<li>
								<label class="inline check">
									<input type="checkbox" checked={chosen.has(i.key) || !!i.locked} onchange={(e) => set([i.key], e.currentTarget.checked)} disabled={disabled || !!i.locked} />
									<span class="name">{i.label}</span>{#if i.detail}<span class="muted small">{i.detail}</span>{/if}{#if i.locked}<span class="mine small" class:here={i.locked.here}>{i.locked.label}</span>{/if}
								</label>
							</li>
						{/each}
					</ul>
				{/if}
			</div>
		{/each}
	{/if}
</div>

<style>
	.picklist {
		display: grid;
		gap: 0.35rem;
		max-height: 18rem;
		overflow-y: auto;
		padding: 0.5rem 0.6rem;
		border: 1px solid var(--border);
		border-radius: var(--radius);
		background: var(--surface-2);
	}
	.all {
		font-weight: 600;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0 0 0 1.4rem;
		display: grid;
		gap: 0.2rem;
	}
	.picklist > ul {
		padding-left: 0;
	}
	li label,
	.group-head label {
		gap: 0.45rem;
		min-width: 0;
	}
	.name {
		overflow-wrap: anywhere;
	}
	.muted.small {
		margin-left: 0.35rem;
		white-space: nowrap;
	}
	.mine {
		margin-left: 0.45rem;
		color: var(--accent);
		white-space: nowrap;
	}
	.mine.here {
		color: var(--ok);
	}
	.group {
		display: grid;
		gap: 0.2rem;
	}
	.group-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem;
		flex-wrap: wrap;
	}
	.group-head button {
		white-space: nowrap;
	}
</style>
