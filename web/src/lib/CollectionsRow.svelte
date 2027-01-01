<script lang="ts">
	// The Add page, before a search: complete your collections. Each film series, show or
	// artist you've started: how much is here ("5 of 7"); opened, what's missing, ticked, to
	// get in one go (films added; seasons and albums looked for, searched now).
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, get, patch, post, type S } from './api.ts';
	import Cover from './Cover.svelte';
	import RowArrows from './RowArrows.svelte';
	import { dragScroll, ends } from './sideRows.ts';

	// onpick: a missing one's name clicked (Add opens its dialog: a film or album; a show's
	// season, its page); without it, the name ticks its box
	let { kind, onpick }: { kind: 'movie' | 'series' | 'music'; onpick?: (c: S['CollectionOut'], m: S['MissingOut']) => void } = $props();
	type C = S['CollectionOut'];
	let data = $state<S['CollectionsOut'] | null>(null);
	let open = $state<string | null>(null);
	let picked = $state<Set<number>>(new Set());
	let busy = $state(false);
	let said = $state('');
	let error = $state('');
	let again: ReturnType<typeof setTimeout> | undefined;

	async function load(k: typeof kind) {
		clearTimeout(again);
		const got = await get<S['CollectionsOut']>('/discovery/collections', { kind: k }).catch(() => null);
		if (k !== kind) return;
		data = got && Array.isArray(got.items) ? got : null; // (anything else: no row)
		// films' series still being found: look again in a while (the row fills in place)
		if (got?.reading) again = setTimeout(() => load(k), 4000);
	}
	$effect(() => {
		const k = kind;
		open = null;
		said = '';
		load(k);
		return () => clearTimeout(again);
	});
	function toggle(c: C) {
		open = open === c.key ? null : c.key;
		picked = new Set(c.missing.map((_, i) => i));
		said = '';
		error = '';
	}
	function pick(i: number, on: boolean) {
		const next = new Set(picked);
		if (on) next.add(i);
		else next.delete(i);
		picked = next;
	}
	async function getPicked(c: C) {
		busy = true;
		error = '';
		const chosen = c.missing.filter((_, i) => picked.has(i));
		try {
			for (const m of chosen) {
				if (c.kind === 'movie' && m.tmdb_id) await post('/titles', { kind: 'movie', tmdb_id: m.tmdb_id });
				else if (c.kind === 'series' && m.season != null && c.title_id) {
					await patch(`/titles/${c.title_id}/seasons/${m.season}`, { monitored: true });
					await post(`/titles/${c.title_id}/seasons/${m.season}/search`).catch(() => {});
				} else if (c.kind === 'music' && m.wanted_id) {
					await patch(`/wanted/${m.wanted_id}`, { monitored: true });
					await post(`/wanted/${m.wanted_id}/search`).catch(() => {});
				}
			}
			said = tx.collection_got(chosen.length, c.name);
			open = null;
			await load(kind);
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
	const opened = $derived(data?.items.find((c) => c.key === open) ?? null);
</script>

{#if data && (data.items.length || data.reading)}
	<section class="collections" aria-labelledby="collections-title">
		<h2 class="group" id="collections-title">{tx.complete_your_collections}</h2>
		{#if said}<p class="small muted" role="status">{said}</p>{/if}
		{#if !data.items.length && data.reading}
			<p class="small muted">{tx.collections_reading}</p>
		{:else}
			<div class="track" use:ends>
			<div class="row-scroll scroller" class:square={kind === 'music'} use:dragScroll>
				{#each data.items as c (c.key)}
					<button type="button" class="col" class:on={open === c.key} aria-expanded={open === c.key} onclick={() => toggle(c)} aria-label={tx.collection_open(c.name, c.have, c.total)}>
						<span class="pic"><Cover src={c.poster_url} name={c.name} width="100%" ratio={kind === 'music' ? '1' : '2 / 3'} radius="0" /></span>
						<span class="name">{c.name}</span>
						<span class="count small muted">{tx.collection_count(c.have, c.total)}</span>
					</button>
				{/each}
			</div>
			<RowArrows />
			</div>
		{/if}
		{#if opened}
			<div class="panel stack" role="region" aria-label={opened.name}>
				<p class="small"><strong>{opened.name}</strong> · {tx.collection_missing(opened.missing.length)}{opened.on_server && data?.server ? ` · ${tx.collection_on_server(opened.on_server, data.server)}` : ''}</p>
				<ul class="missing">
					{#each opened.missing as m, i (i)}
						{@const label = m.year ? `${m.name} (${m.year})` : m.name}
						<li>
							{#if onpick}
								<span class="check small">
									<input type="checkbox" aria-label={label} checked={picked.has(i)} onchange={(e) => pick(i, e.currentTarget.checked)} />
									<button type="button" class="open-one" onclick={() => onpick(opened, m)}>{label}</button>
								</span>
							{:else}
								<label class="check small">
									<input type="checkbox" checked={picked.has(i)} onchange={(e) => pick(i, e.currentTarget.checked)} />
									{label}
								</label>
							{/if}
						</li>
					{/each}
				</ul>
				<div class="row">
					<button class="small primary" onclick={() => getPicked(opened)} disabled={busy || picked.size === 0}>{busy ? tx.getting_ellipsis : tx.collection_get(picked.size)}</button>
					<button class="small" onclick={() => (open = null)} disabled={busy}>{tx.close}</button>
				</div>
				{#if error}<p class="notice error small">{error}</p>{/if}
			</div>
		{/if}
	</section>
{/if}

<style>
	.collections {
		margin: 0 0 1.5rem;
	}
	.collections h2 {
		margin: 0 0 0.85rem;
		font-size: 1.1rem;
		line-height: 1.3;
	}
	.row-scroll {
		display: flex;
		gap: 0.75rem;
		overflow-x: auto;
		/* room for the open one's outline (a scrolling row cuts off what's past its
		   edges), taken back outside so the posters stay lined up (as Explore's rows) */
		padding: 5px 5px 0.4rem;
		margin: -5px -5px 0;
		scroll-padding-inline: 5px;
		/* as the rows around it: no scrollbar (‹ › instead: RowArrows), dragged with a mouse,
		   lining up on a poster */
		scroll-snap-type: x proximity;
		scrollbar-width: none;
	}
	.row-scroll::-webkit-scrollbar {
		display: none;
	}
	.row-scroll:global(.dragging) {
		scroll-snap-type: none;
		cursor: grabbing;
		user-select: none;
	}
	.track {
		position: relative;
	}
	/* (sized and named as the rows around it: In your library, New releases) */
	.col {
		flex: 0 0 auto;
		width: clamp(7.25rem, 22vw, 9.75rem);
		min-width: 0;
		white-space: normal; /* (buttons keep to one line: a long name ran into the next) */
		align-content: start;
		align-items: start;
		display: grid;
		gap: 0.25rem;
		text-align: left;
		background: none;
		border: 0;
		padding: 0;
		color: inherit;
		cursor: pointer;
		scroll-snap-align: start;
	}
	.pic {
		position: relative;
		display: block;
		border-radius: 8px;
		overflow: hidden;
	}
	/* (as Explore's posters: 2px out from the poster, round its corners) */
	.col.on .pic,
	.col:focus-visible .pic {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	/* (focus shown on the poster, as which is open is: not a box round poster and name) */
	.col:focus-visible {
		outline: none;
	}
	/* (the outline says which is open: no button background behind it) */
	.col:hover,
	.col:focus,
	.col:active,
	.col.on {
		background: none;
	}
	.panel p {
		margin: 0;
	}
	.square .col {
		width: clamp(8rem, 26vw, 10.5rem);
	}
	.name {
		margin-top: 0.2rem;
		font-size: 0.85rem;
		line-height: 1.3;
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	.count {
		font-size: 0.75rem;
	}
	.panel {
		margin-top: 0.75rem;
		padding: 0.75rem;
		border: 1px solid var(--border);
		border-radius: var(--radius, 8px);
		background: var(--surface);
	}
	.missing {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.3rem;
	}
	.check {
		display: inline-flex;
		gap: 0.4rem;
		align-items: center;
	}
	.open-one {
		background: none;
		border: 0;
		padding: 0;
		font: inherit;
		color: inherit;
		text-align: left;
		cursor: pointer;
		text-decoration: underline dotted;
		text-underline-offset: 0.2em;
	}
	.open-one:hover {
		color: var(--accent);
		text-decoration-style: solid;
	}
</style>
