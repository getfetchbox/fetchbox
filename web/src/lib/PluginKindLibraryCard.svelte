<script lang="ts">
	import FoldCard from './FoldCard.svelte';
	import { srv } from '#lib/i18n/serverText.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import Path from './Path.svelte';
	import { ApiError, get, patch, post, put, type S } from './api.ts';
	import FolderTest from './FolderTest.svelte';

	// A plugin's media kind (Comics, Books) in Settings > Library: its library folder, how
	// its files are named (its plugin's naming, or another made of its tokens), what that
	// gives, and renaming files already there to it: as Movies and TV have.
	let { kind, onChanged }: { kind: S['MediaKindOut']; onChanged: () => void } = $props();

	let naming = $state<S['KindNamingOut'] | null>(null);
	let dest = $state<S['DestinationOut'] | null>(null);
	let draft = $state('');
	let samples = $state<string[]>([]);
	let previewError = $state('');
	let editing = $state(false);
	let folder = $state('');
	let busy = $state('');
	let error = $state('');
	let message = $state('');
	let allowRename = $state(false);
	let renames = $state<S['RenameStepOut'][] | null>(null);
	let showRenames = $state(false);

	async function load() {
		try {
			naming = await get<S['KindNamingOut']>(`/plugins/kinds/${kind.id}/naming`);
			draft = naming.pattern;
			samples = naming.samples;
			const all = await get<S['DestinationOut'][]>('/destinations');
			dest = all.find((d) => d.id === naming!.folder.destination_id) ?? null;
			const cfg = await get<{ config: { storage?: { rename_existing?: boolean } } }>('/system/config');
			allowRename = cfg.config.storage?.rename_existing === true;
			renames = await get<S['RenameStepOut'][]>(`/plugins/kinds/${kind.id}/rename`);
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
	$effect(() => {
		void kind.id;
		load();
	});

	// examples as you type (a moment after)
	let timer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		const p = draft;
		if (!naming || p === naming.pattern) {
			previewError = '';
			if (naming) samples = naming.samples;
			return;
		}
		clearTimeout(timer);
		timer = setTimeout(async () => {
			try {
				const got = await post<S['KindNamingOut']>(`/plugins/kinds/${kind.id}/naming/preview`, { pattern: p });
				if (draft === p) {
					samples = got.samples;
					previewError = '';
				}
			} catch (e) {
				if (draft === p) previewError = e instanceof ApiError ? e.message : String(e);
			}
		}, 400);
		return () => clearTimeout(timer);
	});

	async function act(name: string, fn: () => Promise<unknown>, done = '') {
		busy = name;
		error = message = '';
		try {
			await fn();
			if (done) message = done;
			onChanged();
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = '';
		}
	}
	const saveFolder = (e: SubmitEvent) => {
		e.preventDefault();
		act('folder', async () => {
			await patch(`/destinations/${dest!.id}`, { path: folder.trim() }, dest!.etag);
			editing = false;
			await load();
		}, tx.library_folder_saved(dest!.name));
	};
	const saveNaming = (pattern: string | null) =>
		act('naming', async () => {
			naming = await put<S['KindNamingOut']>(`/plugins/kinds/${kind.id}/naming`, { pattern });
			draft = naming.pattern;
			samples = naming.samples;
			renames = await get<S['RenameStepOut'][]>(`/plugins/kinds/${kind.id}/rename`);
		}, tx.naming_saved_new_files);
	const rename = () =>
		act('rename', async () => {
			const r = await post<S['RenameOut']>(`/plugins/kinds/${kind.id}/rename`, {});
			renames = await get<S['RenameStepOut'][]>(`/plugins/kinds/${kind.id}/rename`);
			if (r.failed.length) throw new ApiError(0, r.failed.map((f) => `${f.current}: ${f.error}`).join('; '));
		});
	const dirty = $derived(!!naming && draft.trim() !== naming.pattern);
</script>

<FoldCard title={kind.name} summary={dest?.path ?? ''} status={dest?.status ?? null} statusNote={dest?.status_message ?? ''}>
	<div class="stack">
	{#if error}<p class="notice error">{error}</p>{/if}
	{#if message}<p class="notice">{message}</p>{/if}
	{#if naming && dest}
		<div class="field">
			<div class="label">{tx.folder}</div>
			{#if !editing}
				<div class="row">
					<Path path={dest.path} />
					<button class="small" onclick={() => ((folder = dest!.path), (editing = true))}>{tx.change_2}</button>
				</div>
			{:else}
				<form class="row" onsubmit={saveFolder}>
					<input class="grow" bind:value={folder} required aria-label={tx.folder} />
					<button class="primary" disabled={!!busy}>{tx.save}</button>
					<button type="button" onclick={() => (editing = false)}>{tx.cancel}</button>
				</form>
				<FolderTest path={folder} />
			{/if}
		</div>
		<label class="field">
			<span class="label">{tx.naming}</span>
			<input class="mono" bind:value={draft} spellcheck="false" aria-label={tx.naming} />
			<span class="muted small">{tx.kind_naming_tokens(naming.tokens.map((t) => `{${t}}`).join(' '))}</span>
		</label>
		{#if previewError}
			<p class="notice error small">{previewError}</p>
		{:else}
			<div class="samples small">
				{#each samples as s (s)}<div class="mono">{s}</div>{/each}
			</div>
		{/if}
		<div class="row">
			<button class="primary" onclick={() => saveNaming(draft.trim())} disabled={!dirty || !!busy || !!previewError}>{tx.save_naming}</button>
			{#if naming.chosen}<button onclick={() => saveNaming(null)} disabled={!!busy}>{tx.kind_naming_plugins(kind.name)}</button>{/if}
			{#if dirty}<button onclick={() => (draft = naming!.pattern)} disabled={!!busy}>{tx.undo_changes}</button>{/if}
		</div>
		{#if allowRename && renames && renames.length > 0}
			<div class="notice warn stack">
				<span>{tx.file_already_in_the_library_different(renames.length, renames.length === 1 ? '' : 's', renames.length === 1 ? 'has' : 'have')}</span>
				<div class="row">
					<button class="small" onclick={() => (showRenames = !showRenames)}>{showRenames ? tx.hide : tx.show}</button>
					<button class="small primary" onclick={rename} disabled={!!busy}>{tx.rename}</button>
				</div>
				{#if showRenames}
					<ul class="small renames">
						{#each renames as r (r.file_id)}<li><span class="mono">{r.current}</span> → <span class="mono">{r.new}</span></li>{/each}
					</ul>
				{/if}
			</div>
		{/if}
	{/if}
	</div>
</FoldCard>

<style>
	.mono {
		font-family: var(--mono, ui-monospace, monospace);
		overflow-wrap: anywhere;
	}
	.samples {
		display: grid;
		gap: 0.2rem;
		color: var(--muted);
	}
	.renames {
		margin: 0;
		padding-left: 1.1rem;
		display: grid;
		gap: 0.2rem;
	}
</style>
