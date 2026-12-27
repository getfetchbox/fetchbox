<script lang="ts">
	import { titleName } from '#lib/i18n/titles.svelte.ts';
	import { activityLine, srv } from '#lib/i18n/serverText.ts';
	import { i18n, tx  } from '#lib/i18n/index.svelte.ts';
	import { ask } from '#lib/dialogs.svelte.ts';
	import { ago, ApiError, del, get, type S } from '#lib/api.ts';

	// Activity: what Fetchbox did, newest first (the activity log), and the releases it
	// won't grab again (the blocklist), each with Unblock.
	type Entry = S['ActivityOut'];
	type Block = S['BlockOut'];
	let tab = $state<'history' | 'blocklist'>('history');
	let entries = $state<Entry[] | null>(null);
	let cursor = $state<string | null>(null);
	let blocks = $state<Block[] | null>(null);
	let names = $state<Record<string, string>>({}); // title id -> name, for links
	let category = $state('');
	let problems = $state(false);
	// Fetchbox's own housekeeping (starting, stopping, health back and forth, details read
	// again by itself): left out of Everything unless asked for; searches, grabs, imports
	// and every problem always show
	let housekeeping = $state(false);
	const ROUTINE = new Set(['started', 'stopping', 'health_changed']);
	const routine = (e: Entry) =>
		e.outcome !== 'failure' && ((e.category === 'system' && ROUTINE.has(e.action)) || (e.category === 'title' && e.action === 'updated' && e.actor === 'system'));
	const shown = $derived(!entries ? null : category || housekeeping ? entries : entries.filter((e) => !routine(e)));
	let error = $state('');
	let busy = $state(false);

	// What there is to filter by (the log's categories, in words)
	const CATEGORIES: [string, string][] = $derived([
		['', tx.cat_everything],
		['title', tx.cat_titles],
		['search', tx.cat_searches],
		['release', tx.cat_grabs],
		['download', tx.cat_downloads],
		['import', tx.cat_imports],
		['file', tx.cat_files],
		['library', tx.cat_library],
		['plugin', tx.cat_plugins],
		['source', tx.cat_indexers],
		['storage', tx.cat_folders],
		['system', tx.cat_system],
		['job', tx.cat_jobs]
	]);

	async function loadHistory(more = false) {
		busy = true;
		error = '';
		try {
			const params: Record<string, string | number> = { limit: 100 };
			if (category) params['filter[category]'] = category;
			if (problems) params['filter[outcome]'] = 'failure';
			if (more && cursor) params.cursor = cursor;
			const page = await get<S['ActivityPage']>('/activity', params);
			entries = more && entries ? [...entries, ...page.items] : page.items;
			cursor = page.next_cursor ?? null;
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
	async function loadBlocks() {
		try {
			blocks = await get<Block[]>('/blocklist');
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
	async function loadNames() {
		try {
			const page = await get<S['TitlePage']>('/titles', { limit: 500 });
			names = Object.fromEntries(page.items.map((t) => [t.id, t.year ? `${titleName(t)} (${t.year})` : titleName(t)]));
		} catch {
			names = {};
		}
	}
	$effect(() => {
		loadNames();
		loadBlocks();
	});
	$effect(() => {
		// again whenever a filter changes
		void category;
		void problems;
		loadHistory();
	});

	// the title an entry is about, if it's one still in the library
	function titleOf(e: Entry): string | null {
		const id = e.subject_type === 'title' ? e.subject_id : ((e.data?.title_id as string | undefined) ?? null);
		return id && names[id] ? id : null;
	}
	const label = (c: string) => CATEGORIES.find(([k]) => k === c)?.[1] ?? c;

	// Routine runs fold into one line, opened to see each: automatic searches in a row
	// that found nothing to take (three or more), and health changing back and forth
	type Row = { one: Entry } | { key: string; items: Entry[] };
	const FOLD: Record<string, number> = { search: 3, health: 2 }; // (the fewest folded)
	function foldOf(e: Entry): string | null {
		if (e.outcome === 'failure') return null;
		if (e.category === 'search' && e.action === 'completed' && e.data?.mode === 'automatic' && !e.data?.accepted) return 'search';
		if (e.category === 'system' && e.action === 'health_changed') return 'health';
		return null;
	}
	const rows = $derived.by(() => {
		const out: Row[] = [];
		let run: Entry[] = [];
		let key: string | null = null;
		const flush = () => {
			if (key && run.length >= FOLD[key]) out.push({ key, items: run });
			else out.push(...run.map((one) => ({ one })));
			run = [];
		};
		for (const e of shown ?? []) {
			const k = foldOf(e);
			if (k !== key || !k) {
				flush();
				key = k;
			}
			if (k) run.push(e);
			else out.push({ one: e });
		}
		flush();
		return out;
	});
	let opened = $state<Record<string, boolean>>({});
	// what a folded run says: the searches' titles (a show once, not each episode)
	function foldLine(key: string, items: Entry[]): string {
		if (key === 'health') return `${activityLine(items[0])} · ${tx.changed_n_times(items.length)}`;
		const names = [...new Set(items.map((e) => String(e.data?.name ?? '').replace(/\s+S\d+(E\d+)?$/i, '')))].filter(Boolean);
		const shown = names.slice(0, 3).join(', ') + (names.length > 3 ? ` ${tx.and_n_more(names.length - 3)}` : '');
		return tx.searches_nothing(shown, items.length);
	}

	async function unblock(b: Block) {
		const what = b.release_title ?? b.info_hash ?? tx.this_release;
		if (!(await ask(tx.unblock_confirm(what), tx.unblock))) return;
		try {
			await del(`/blocklist/${b.id}`);
			blocks = (blocks ?? []).filter((x) => x.id !== b.id);
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
</script>

{#snippet line(e: Entry, inner: boolean)}
	{@const tid = titleOf(e)}
	<tr class:failed={e.outcome === 'failure'} class:inner>
		<td class="when muted small" title={new Date(e.created_at).toLocaleString(i18n.locale)}>{ago(e.created_at)}</td>
		<td class="what">{#if !inner}<span class="badge">{label(e.category)}</span>{/if}</td>
		<td>
			{activityLine(e)}
			{#if tid}<a class="small" href="/title/{tid}">{names[tid]}</a>{/if}
		</td>
		<td class="who muted small">{srv(e.actor ?? '')}</td>
	</tr>
{/snippet}

<main>
	<div class="spread">
		<h1>{tx.activity}</h1>
		<div class="row tabs" role="tablist">
			<button role="tab" aria-selected={tab === 'history'} class:active={tab === 'history'} onclick={() => (tab = 'history')}>{tx.history}</button>
			<button role="tab" aria-selected={tab === 'blocklist'} class:active={tab === 'blocklist'} onclick={() => (tab = 'blocklist')}>
				{tx.blocklist}{#if blocks?.length} ({blocks.length}){/if}
			</button>
		</div>
	</div>
	{#if error}<p class="notice error">{error}</p>{/if}

	{#if tab === 'history'}
		<div class="row small filters">
			<select bind:value={category} aria-label={tx.what}>
				{#each CATEGORIES as [value, name] (value)}<option {value}>{name}</option>{/each}
			</select>
			<label class="inline"><input type="checkbox" bind:checked={problems} /> {tx.only_problems}</label>
			{#if !category}<label class="inline"><input type="checkbox" bind:checked={housekeeping} /> {tx.show_housekeeping}</label>{/if}
		</div>
		{#if entries === null}
			<p class="muted">{tx.loading}</p>
		{:else if !shown?.length && !cursor}
			<p class="muted">{tx.nothing_yet_2(category || problems ? tx.for_that : '')}</p>
		{:else}
			<div class="table-wrap">
				<table class="log">
					<tbody>
						{#each rows as r ('one' in r ? r.one.id : `fold-${r.items[0].id}`)}
							{#if 'one' in r}
								{@render line(r.one, false)}
							{:else}
								{@const first = r.items[0]}
								{@const id = first.id}
								<tr class="fold">
									<td class="when muted small" title={new Date(first.created_at).toLocaleString(i18n.locale)}>{ago(first.created_at)}</td>
									<td class="what"><span class="badge">{label(first.category)}</span></td>
									<td>
										{foldLine(r.key, r.items)}
										<button class="link small" aria-expanded={!!opened[id]} onclick={() => (opened[id] = !opened[id])}>{opened[id] ? tx.hide : tx.show}</button>
									</td>
									<td class="who muted small">{srv(first.actor ?? '')}</td>
								</tr>
								{#if opened[id]}{#each r.items as e (e.id)}{@render line(e, true)}{/each}{/if}
							{/if}
						{/each}
					</tbody>
				</table>
			</div>
			{#if cursor}<button onclick={() => loadHistory(true)} disabled={busy}>{busy ? tx.loading : tx.older}</button>{/if}
		{/if}
	{:else if blocks === null}
		<p class="muted">{tx.loading}</p>
	{:else if blocks.length === 0}
		<p class="muted">{tx.nothing_is_blocklisted_a_release_is}</p>
	{:else}
		<p class="muted small">{tx.releases_fetchbox_won_t_grab_again}</p>
		<div class="table-wrap">
			<table class="log">
				<tbody>
					{#each blocks as b (b.id)}
						<tr>
							<td class="when muted small" title={new Date(b.created_at).toLocaleString(i18n.locale)}>{ago(b.created_at)}</td>
							<td>
								<span class="release">{b.release_title ?? b.info_hash ?? b.guid ?? '?'}</span>
								{#if b.title_id && names[b.title_id]}<a class="small" href="/title/{b.title_id}">{names[b.title_id]}</a>{/if}
								{#if b.reason}<div class="muted small">{b.reason}</div>{/if}
							</td>
							<td class="act"><button class="small" onclick={() => unblock(b)}>{tx.unblock}</button></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</main>

<style>
	.filters {
		margin: 0.5rem 0 0.75rem;
	}
	.log {
		width: 100%;
	}
	.log td {
		vertical-align: middle;
	}
	.log a {
		margin-left: 0.4rem;
	}
	.when {
		white-space: nowrap;
		width: 6rem;
	}
	.what {
		width: 6.5rem;
	}
	.who {
		white-space: nowrap;
		text-align: right;
	}
	.act {
		text-align: right;
		width: 6rem;
	}
	.release {
		overflow-wrap: anywhere;
	}
	/* a folded run's lines, opened: quieter, under it */
	tr.inner td {
		color: var(--muted);
		font-size: 0.9em;
	}
	tr.inner td:nth-child(3) {
		padding-left: 1rem;
	}
	button.link {
		background: none;
		border: 0;
		padding: 0;
		margin-left: 0.5rem;
		font: inherit;
		color: var(--accent);
		cursor: pointer;
	}
	button.link:hover {
		text-decoration: underline;
	}
	tr.failed td:not(.when) {
		color: var(--error, #e5484d);
	}
	@media (max-width: 640px) {
		.who,
		.what {
			display: none;
		}
	}
</style>
