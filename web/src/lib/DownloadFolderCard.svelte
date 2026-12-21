<script lang="ts">
	// Where Fetchbox's own downloads (built-in torrents, direct files) stay while they
	// download and seed: never the library, which only gets the finished files. Below it,
	// what downloads that are over left behind (an older version's .incomplete folders in
	// the library folders), to clean up.
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { srv } from '#lib/i18n/serverText.ts';
	import { ask } from '#lib/dialogs.svelte.ts';
	import { ApiError, bytes, get, patch, post, type S } from '#lib/api.ts';
	import Path from '#lib/Path.svelte';

	let { onchange }: { onchange?: () => void } = $props();

	type Folder = { path: string; default: string; free: number | null; custom: boolean; separate_drives: boolean };
	type Leftover = { path: string; size: number };
	let folder = $state<Folder | null>(null);
	let value = $state('');
	let leftovers = $state<Leftover[] | null>(null);
	let busy = $state('');
	let error = $state(''); // saving the folder
	let cleanError = $state('');
	let saved = $state('');
	let cleaned = $state('');
	let showAll = $state(false);
	const total = $derived((leftovers ?? []).reduce((n, l) => n + l.size, 0));
	const SHOWN = 8;

	async function load() {
		const f = await get<Folder | null>('/downloads/folder');
		folder = f;
		value = f?.custom ? f.path : '';
		leftovers = await get<Leftover[]>('/downloads/leftovers');
	}
	$effect(() => {
		load().catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
	});

	async function save(e: SubmitEvent) {
		e.preventDefault();
		busy = 'save';
		error = saved = '';
		try {
			const clients = await get<S['ClientOut'][]>('/download-clients');
			const engine = clients.find((c) => c.kind === 'builtin');
			if (!engine) return;
			await patch(`/download-clients/${engine.id}`, { policy: { save_path: value.trim() || null } }, engine.etag);
			await load();
			saved = tx.download_folder_saved;
			onchange?.();
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			busy = '';
		}
	}

	async function clean() {
		const list = leftovers ?? [];
		if (!list.length) return;
		if (!(await ask(tx.clean_up_confirm(list.length, bytes(total)), tx.clean_up, true))) return;
		busy = 'clean';
		cleanError = cleaned = '';
		try {
			const r = await post<{ deleted: number; freed: number; failed: string[] }>('/downloads/leftovers/clean', { paths: list.map((l) => l.path) });
			cleaned = tx.cleaned_up(r.deleted, bytes(r.freed));
			if (r.failed.length) cleanError = r.failed.join('\n');
			await load();
			onchange?.();
		} catch (err) {
			cleanError = err instanceof ApiError ? err.message : String(err);
		} finally {
			busy = '';
		}
	}
</script>

{#if folder}
	<form class="card stack" onsubmit={save}>
		<h3>{tx.download_folder}</h3>
		<p class="small muted">{tx.download_folder_intro}</p>
		<p class="small where"><Path path={folder.path} />{#if folder.free !== null}<span class="muted"> · {tx.free_on_its_drive(bytes(folder.free))}</span>{/if}</p>
		<p class="small muted">{folder.separate_drives ? tx.other_drive_note : tx.same_drive_note}</p>
		<label class="field">
			{tx.download_folder}
			<input bind:value placeholder={tx.download_folder_placeholder(folder.default)} spellcheck="false" autocapitalize="off" />
			<span class="small muted">{tx.download_folder_change_note}</span>
		</label>
		{#if error}<p class="notice error">{srv(error)}</p>{/if}
		<div class="row">
			<button class="primary" disabled={!!busy}>{tx.save}</button>
			{#if saved}<span class="small muted" role="status">{saved}</span>{/if}
		</div>
	</form>
{/if}

<!-- only when there's something to clean up (or it was just cleaned): no card otherwise -->
{#if leftovers?.length || cleaned || cleanError}
	<div class="card stack" id="leftovers">
		<h3>{tx.leftover_downloads}</h3>
		<p class="small muted">{tx.leftovers_intro}</p>
		{#if leftovers?.length}
			<ul class="left">
				{#each showAll ? leftovers : leftovers.slice(0, SHOWN) as l (l.path)}
					<li><Path path={l.path} /> <span class="muted small">{bytes(l.size)}</span></li>
				{/each}
			</ul>
			{#if leftovers.length > SHOWN}
				<button class="link small" type="button" onclick={() => (showAll = !showAll)}>{showAll ? tx.show_fewer : tx.show_all_n(leftovers.length)}</button>
			{/if}
			<div class="row">
				<button class="danger" type="button" onclick={clean} disabled={!!busy}>{tx.clean_up}</button>
				<span class="small muted">{tx.leftovers_total(leftovers.length, bytes(total))}</span>
			</div>
		{/if}
		{#if cleaned}<p class="small muted" role="status">{cleaned}</p>{/if}
		{#if cleanError}<p class="notice error">{srv(cleanError)}</p>{/if}
	</div>
{/if}

<style>
	.card {
		margin-top: 1rem;
	}
	h3,
	p {
		margin: 0;
	}
	.left {
		margin: 0;
		padding-left: 1.1rem;
		display: grid;
		gap: 0.25rem;
		min-width: 0;
	}
	.left li {
		overflow-wrap: anywhere;
		font-size: 0.85rem;
	}
</style>
