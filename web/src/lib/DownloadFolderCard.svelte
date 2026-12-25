<script lang="ts">
	// Where Fetchbox's own downloads (built-in torrents, direct files) stay while they
	// download and seed: never the library, which only gets the finished files. (What
	// downloads that are over left behind is cleaned up in the Queue, under "Not linked to
	// anything".)
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { srv } from '#lib/i18n/serverText.ts';
	import { ApiError, bytes, get, patch, type S } from '#lib/api.ts';
	import Path from '#lib/Path.svelte';

	let { onchange }: { onchange?: () => void } = $props();

	type Folder = { path: string; default: string; free: number | null; custom: boolean; separate_drives: boolean };
	let folder = $state<Folder | null>(null);
	let value = $state('');
	let busy = $state('');
	let error = $state(''); // saving the folder
	let saved = $state('');

	async function load() {
		const f = await get<Folder | null>('/downloads/folder');
		folder = f;
		value = f?.custom ? f.path : '';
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

<style>
	.card {
		margin-top: 1rem;
	}
	h3,
	p {
		margin: 0;
	}
</style>
