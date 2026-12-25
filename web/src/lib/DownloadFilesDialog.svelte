<script lang="ts">
	// A download's files: as its client has them (how far along each is), or, once it's
	// gone from the downloader, what's left of it in the download folder.
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, bytes, get, type S } from '#lib/api.ts';
	import Path from '#lib/Path.svelte';

	let { download, onclose }: { download: { id: string; name: string } | null; onclose: () => void } = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let files = $state<S['DownloadFileOut'][] | null>(null);
	let error = $state('');
	const total = $derived((files ?? []).reduce((n, f) => n + f.size, 0));

	$effect(() => {
		const d = download;
		if (!d) {
			if (dialog?.open) dialog.close();
			return;
		}
		files = null;
		error = '';
		if (dialog && !dialog.open) dialog.showModal();
		get<S['DownloadFileOut'][]>(`/downloads/${d.id}/files`)
			.then((f) => (files = f))
			.catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
	});
</script>

<dialog class="dl-files" bind:this={dialog} {onclose} aria-labelledby="dl-files-title">
	{#if download}
		<header>
			<h2 id="dl-files-title">{tx.files_of(download.name)}</h2>
			<button class="x" onclick={() => dialog?.close()} aria-label={tx.close} title={tx.close}>✕</button>
		</header>
		<div class="body">
			{#if error}<p class="notice error">{error}</p>
			{:else if files === null}<p class="muted">{tx.loading}</p>
			{:else if files.length === 0}<p class="muted">{tx.no_files_to_show}</p>
			{:else}
				<p class="small muted">{tx.files_total(files.length, bytes(total))}</p>
				<ul>
					{#each files as f (f.path)}
						<li>
							<span class="path"><Path path={f.path} /></span>
							<span class="small muted meta"
								>{bytes(f.size)}{#if f.progress != null && f.progress < 1}
									· {Math.floor(f.progress * 100)}%{/if}</span
							>
						</li>
					{/each}
				</ul>
			{/if}
		</div>
	{/if}
</dialog>

<style>
	dialog.dl-files {
		width: min(44rem, calc(100vw - 2rem));
		max-height: min(80vh, 48rem);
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
		border-bottom: 1px solid var(--border);
	}
	h2 {
		margin: 0;
		font-size: 1.05rem;
		overflow-wrap: anywhere;
		min-width: 0;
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
	.body {
		padding: 0.75rem 1rem 1rem;
		display: grid;
		gap: 0.5rem;
	}
	.body p {
		margin: 0;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.4rem;
	}
	li {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: 0.1rem 0.75rem;
		padding-bottom: 0.4rem;
		border-bottom: 1px solid var(--border);
		font-size: 0.85rem;
	}
	li:last-child {
		border-bottom: 0;
	}
	.path {
		min-width: 0;
		flex: 1 1 18rem;
		overflow-wrap: anywhere;
	}
	.meta {
		flex: none;
		white-space: nowrap;
	}
</style>
