<script lang="ts" module>
	import type { S } from './api.ts';
	// What the window lists releases for: a movie, an episode, a season, a whole show, an
	// album or a plugin's item. ``load`` asks the indexers; ``best`` (a season or a whole
	// show) downloads the best for every episode still to get, as a search would.
	export type ReleasesTab = {
		label?: string;
		have?: string;
		load: () => Promise<S['InteractiveOut']>;
		// Upload torrent: your .torrent file or magnet link, judged for the same thing
		upload?: (form: FormData) => Promise<S['InteractiveOut']>;
		best?: { hint: string; run: () => unknown };
	};
	// With versions, one tab each ("1080p", "2160p"): the releases for that version
	export type ReleasesAsk = ReleasesTab & { heading: string; tabs?: ReleasesTab[] };
</script>

<script lang="ts">
	// Choose a release: every release the indexers have for it, the accepted ones first
	// (the one a search would pick marked Best), the rejected ones folded away with why.
	// The newest ask wins: one asked earlier that answers later is dropped.
	import { untrack } from 'svelte';
	import { srv } from '#lib/i18n/serverText.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, bytes } from './api.ts';

	let {
		ask,
		busy = false,
		onGrab,
		onclose
	}: {
		ask: ReleasesAsk | null;
		busy?: boolean;
		onGrab: (r: S['ReleaseOut'], result: S['InteractiveOut']) => unknown;
		onclose: () => void;
	} = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let result = $state<S['InteractiveOut'] | null>(null);
	let error = $state('');
	// a download that couldn't start (taken already, the release gone): said here, in the
	// window, not on the page behind it
	let grabError = $state('');
	let tab = $state(0);
	let asked: ReleasesAsk | null = null;
	const cur = $derived<ReleasesTab | null>(ask ? (ask.tabs?.[tab] ?? ask) : null);

	$effect(() => {
		const a = ask;
		if (a !== asked) {
			asked = a;
			tab = 0;
		}
		const t = tab;
		const c = a ? (a.tabs?.[t] ?? a) : null;
		if (!a || !c) {
			if (dialog?.open) dialog.close();
			return;
		}
		// Asked once per window and tab: what loading reads (the page's title, its episodes,
		// refreshed every few seconds) mustn't ask again, emptying the list each time
		untrack(() => {
			result = null;
			error = '';
			uploading = false;
			mine = null;
			magnet = '';
			if (dialog && !dialog.open) dialog.showModal();
		});
		untrack(() => c.load())
			.then((r) => {
				if (ask === a && tab === t) result = r;
			})
			.catch((e) => {
				if (ask === a && tab === t) error = e instanceof ApiError ? e.message : String(e);
			});
	});

	// Upload torrent: shown instead of the search results until "Back to the search results"
	let uploading = $state(false);
	let magnet = $state('');
	let mine = $state<S['InteractiveOut'] | null>(null);
	let checking = $state(false);
	async function check(form: FormData) {
		const c = cur;
		if (!c?.upload) return;
		checking = true;
		error = '';
		try {
			const r = await c.upload(form);
			if (cur === c) mine = r;
		} catch (e) {
			if (cur === c) error = e instanceof ApiError ? e.message : String(e);
		} finally {
			checking = false;
		}
	}
	function pickFile(e: Event & { currentTarget: HTMLInputElement }) {
		const f = e.currentTarget.files?.[0];
		e.currentTarget.value = '';
		if (!f) return;
		const form = new FormData();
		form.append('torrent', f);
		void check(form);
	}
	function useMagnet(e: SubmitEvent) {
		e.preventDefault();
		if (!magnet.trim()) return;
		const form = new FormData();
		form.append('magnet', magnet.trim());
		void check(form);
	}
	const shown = $derived(mine ?? result);
	async function take(r: S['ReleaseOut']) {
		if (!shown) return;
		grabError = '';
		try {
			await onGrab(r, shown);
		} catch (e) {
			grabError = srv(e instanceof ApiError ? e.message : String(e));
		}
	}
	$effect(() => {
		void ask;
		void tab;
		grabError = ''; // (another window or tab: nothing to say yet)
	});
	const accepted = $derived(shown ? shown.releases.filter((r) => r.accepted) : []);
	// the rejected: the fewest reasons first (the nearest to being taken), then the most
	// seeders (or grabs): what's worth downloading anyway at the top
	const reach = (r: S['ReleaseOut']) => r.candidate.seeders ?? r.candidate.grabs ?? 0;
	const rejected = $derived(
		shown ? shown.releases.filter((r) => !r.accepted).sort((a, b) => a.rejections.length - b.rejections.length || reach(b) - reach(a)) : []
	);
	const best = $derived(mine ? null : (result?.picks?.[0] ?? accepted[0]?.release_id ?? null));

	function covers(r: S['ReleaseOut']): string {
		const eps = (r.episodes ?? []) as number[][];
		if (eps.length === 0) return '';
		const pad = (n: number) => String(n).padStart(2, '0');
		const [s0, e0] = eps[0];
		const last = eps[eps.length - 1];
		if (last[0] !== s0) return `S${pad(s0)}–S${pad(last[0])}`;
		const range = eps.length === 1 ? `S${pad(s0)}E${pad(e0)}` : `S${pad(s0)}E${pad(e0)}–E${pad(last[1])}`;
		return r.season_pack ? tx.season_pack_suffix(range) : range;
	}
	function facts(r: S['ReleaseOut']): string {
		const c = r.candidate;
		const people =
			c.protocol === 'usenet' ? (c.grabs != null ? `${c.grabs} grabs` : '') : c.seeders != null ? tx.n_seeders(c.seeders) : '';
		const score = r.format_score ? ` (${r.format_score > 0 ? '+' : ''}${r.format_score})` : '';
		return [covers(r), `${r.quality}${score}`, bytes(c.size), people, c.source_name].filter(Boolean).join(' · ');
	}
	const close = () => dialog?.close();
</script>

{#snippet row(r: S['ReleaseOut'])}
	<li class="rel" class:off={!r.accepted}>
		<div class="what">
			<div class="name" title={r.candidate.title}>
				{#if r.candidate.protocol === 'usenet'}<span class="badge usenet" title={tx.an_nzb_for_sabnzbd_or_nzbget}>{tx.usenet}</span>{/if}
				{#if r.dubbed}<span class="badge usenet dubbed" title={tx.dubbed_hint}>{tx.dubbed}</span>{/if}
				{r.candidate.title}
			</div>
			<div class="facts">{facts(r)}</div>
			{#each r.rejections as rej}<div class="why">{srv(rej.message)}</div>{/each}
		</div>
		{#if r.release_id === best}<span class="best">{tx.best_pick}</span>{/if}
		<button
			class="small"
			class:primary={r.release_id === best}
			onclick={() => take(r)}
			disabled={busy}
			title={r.accepted ? '' : tx.rejected_grab_anyway}>{tx.download}</button
		>
	</li>
{/snippet}

<dialog class="releases" bind:this={dialog} onclose={onclose} aria-labelledby="releases-title">
	{#if ask}
		<header>
			<h2 id="releases-title">{ask.heading}</h2>
			<button class="x" onclick={close} aria-label={tx.close} title={tx.close}>✕</button>
		</header>
		{#if ask.tabs && ask.tabs.length > 1}
			<div class="tabs" role="tablist">
				{#each ask.tabs as t, i (i)}<button role="tab" aria-selected={tab === i} class:on={tab === i} onclick={() => (tab = i)}>{t.label}</button>{/each}
			</div>
		{/if}
		{#if cur?.have}<p class="have">{cur.have}</p>{/if}
		{#if cur?.upload}
			<div class="upload">
				{#if !uploading && !mine}
					<button type="button" class="link" onclick={() => (uploading = true)}>{tx.upload_torrent}</button>
				{:else if mine}
					<p class="muted small">{tx.your_torrent_checked}</p>
					<button type="button" class="link" onclick={() => ((mine = null), (uploading = false), (error = ''))}>{tx.back_to_search_results}</button>
				{:else}
					<form class="up-row" onsubmit={useMagnet}>
						<input class="grow" bind:value={magnet} placeholder={tx.paste_a_magnet_link} aria-label={tx.paste_a_magnet_link} />
						<button disabled={checking || !magnet.trim()}>{tx.use_it}</button>
					</form>
					<div class="up-row">
						<label class="button file">{tx.pick_a_torrent_file}<input type="file" accept=".torrent,application/x-bittorrent" onchange={pickFile} hidden /></label>
						<button type="button" class="link" onclick={() => ((uploading = false), (magnet = ''))}>{tx.cancel}</button>
						{#if checking}<span class="muted small">{tx.checking_ellipsis}</span>{/if}
					</div>
				{/if}
			</div>
		{/if}
		{#if grabError}<p class="notice error" role="alert">{grabError}</p>{/if}
		{#if error}
			<p class="notice error">{error}</p>
		{:else if !shown}
			<p class="muted pad">{tx.searching_every_indexer}</p>
		{:else}
			{#each shown.failures as f}<p class="notice warn">{f.indexer_name}: {f.error}</p>{/each}
			{#if cur?.best && accepted.length && !mine}
				<div class="bulk">
					<button class="primary" onclick={() => (cur?.best?.run(), close())} disabled={busy}>{tx.download_the_best}</button>
					<span>{cur.best.hint}</span>
				</div>
			{/if}
			{#if shown.releases.length === 0}
				<p class="muted pad">{tx.no_releases_found(shown.indexers_searched === 0 ? tx.add_an_indexer_in_settings : '')}</p>
			{:else}
				{#if accepted.length}
					<ul class="list">{#each accepted as r (r.release_id)}{@render row(r)}{/each}</ul>
				{:else if !mine}
					<p class="muted pad">{tx.none_accepted}</p>
				{/if}
				{#if rejected.length}
					<details class="rejected" open={!accepted.length}>
						<summary>{tx.rejected_n(rejected.length)}</summary>
						<ul class="list">{#each rejected as r (r.release_id)}{@render row(r)}{/each}</ul>
					</details>
				{/if}
			{/if}
			{#if !mine}
				<p class="count">
					{tx.result_from_indexer_the_best_are(shown.releases.length, shown.releases.length === 1 ? '' : 's', shown.indexers_searched, shown.indexers_searched === 1 ? '' : 's')}
				</p>
			{/if}
		{/if}
	{/if}
</dialog>

<style>
	dialog.releases {
		width: min(46rem, calc(100vw - 2rem));
		padding: 0;
	}
	header {
		position: sticky;
		top: 0;
		z-index: 1;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 1rem;
		padding: 0.8rem 0.8rem 0.6rem 1rem;
		background: var(--surface);
	}
	h2 {
		margin: 0;
		font-size: 1.1rem;
		overflow-wrap: anywhere;
	}
	.x {
		flex: none;
		width: 2rem;
		height: 2rem;
		padding: 0;
		border: 0;
		border-radius: 50%;
		background: none;
		color: var(--muted);
		font-size: 1rem;
	}
	.x:hover {
		background: var(--surface-2);
		color: var(--text);
	}
	.upload {
		display: grid;
		gap: 0.4rem;
		padding: 0 1rem 0.7rem;
		justify-items: start;
	}
	.up-row {
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem;
		align-items: center;
		width: 100%;
	}
	.up-row .grow {
		flex: 1 1 14rem;
		min-width: 0;
	}
	.upload .link {
		border: 0;
		background: none;
		color: var(--accent);
		padding: 0.2rem 0;
		min-height: 0;
	}
	.file {
		cursor: pointer;
	}
	.tabs {
		display: flex;
		flex-wrap: wrap;
		gap: 0.35rem;
		padding: 0 1rem 0.7rem;
	}
	.tabs button {
		padding: 0.25rem 0.8rem;
		border-radius: 999px;
		font-size: 0.85rem;
		min-height: 0;
	}
	.tabs button.on {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--accent-text);
	}
	.have,
	.pad {
		margin: 0;
		padding: 0 1rem 0.75rem;
		font-size: 0.85rem;
	}
	.have {
		color: var(--muted);
	}
	.notice {
		margin: 0 1rem 0.6rem;
	}
	.bulk {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.4rem 0.8rem;
		padding: 0.75rem 1rem;
		border-top: 1px solid var(--border);
	}
	.bulk span {
		color: var(--muted);
		font-size: 0.82rem;
	}
	.list {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.rel {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto auto;
		align-items: center;
		gap: 0.75rem;
		padding: 0.6rem 1rem;
		border-top: 1px solid var(--border);
	}
	.what {
		min-width: 0;
	}
	.name {
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		font-size: 0.9rem;
	}
	.off .name {
		color: var(--muted);
	}
	.facts,
	.why {
		font-size: 0.78rem;
		margin-top: 0.1rem;
	}
	.facts {
		color: var(--muted);
	}
	.why {
		color: var(--warn);
	}
	.best {
		font-size: 0.72rem;
		font-weight: 700;
		color: var(--ok);
		border: 1px solid currentColor;
		border-radius: 999px;
		padding: 0.05rem 0.45rem;
		white-space: nowrap;
	}
	.usenet {
		margin-right: 0.25rem;
		vertical-align: 1px;
	}
	/* (a dub: not the original audio; ranked after copies as good that have it) */
	.dubbed {
		color: var(--muted);
	}
	.rel button {
		white-space: nowrap;
	}
	.rejected {
		border-top: 1px solid var(--border);
	}
	.rejected summary {
		cursor: pointer;
		padding: 0.6rem 1rem;
		color: var(--muted);
		font-size: 0.85rem;
	}
	.count {
		margin: 0;
		padding: 0.6rem 1rem 0.8rem;
		border-top: 1px solid var(--border);
		color: var(--muted);
		font-size: 0.78rem;
	}
	/* phones: the name may take two lines; the Best mark goes (its button says it) */
	@media (max-width: 640px) {
		.rel {
			grid-template-columns: minmax(0, 1fr) auto;
		}
		.best {
			display: none;
		}
		.name {
			white-space: normal;
			overflow-wrap: anywhere;
			display: -webkit-box;
			-webkit-line-clamp: 2;
			line-clamp: 2;
			-webkit-box-orient: vertical;
		}
	}
</style>
