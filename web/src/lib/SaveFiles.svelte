<script lang="ts">
	// Save to your device (Can save files): what of a title in the library there is to
	// save, each with a Save button (a movie's versions, each episode, an album as one zip,
	// subtitles beside a video). A Save link is only yours and works for a day; a dropped
	// download picks up where it left off.
	import { ago, ApiError, bytes, get, post, type S } from '#lib/api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { modalHistory } from '#lib/modalHistory.svelte.ts';

	let { titleId, name, onclose }: { titleId: string; name: string; onclose: () => void } = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let items = $state<S['SavableOut'][] | null>(null);
	let error = $state('');
	let busy = $state('');
	const mh = modalHistory('save');

	$effect(() => {
		if (dialog && !dialog.open) {
			mh.opened();
			dialog.showModal();
		}
	});
	$effect(() => mh.onBack(() => dialog?.close()));
	$effect(() => {
		get<S['SavableOut'][]>('/requests/files', { title_id: titleId })
			.then((got) => (items = got))
			.catch((e) => ((error = e instanceof ApiError ? e.message : String(e)), (items = [])));
	});
	const groups = $derived.by(() => {
		const by = new Map<string, S['SavableOut'][]>();
		for (const x of items ?? []) by.set(x.target === 'album' ? '' : x.group, [...(by.get(x.target === 'album' ? '' : x.group) ?? []), x]);
		return [...by.entries()];
	});

	async function save(target: 'file' | 'sub' | 'album', id: string, part: string | null = null) {
		busy = `${target}:${id}:${part ?? ''}`;
		error = '';
		try {
			const link = await post<S['SaveLink']>('/requests/files/link', { title_id: titleId, target, id, part });
			// the browser downloads it (its own progress; resumes where it can)
			const a = document.createElement('a');
			a.href = link.url;
			a.download = link.name;
			document.body.append(a);
			a.click();
			a.remove();
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = '';
		}
	}
</script>

<dialog bind:this={dialog} class="save" onclose={onclose} aria-label={tx.save_name(name)}>
	<div class="stack">
		<h2>{tx.save_name(name)}</h2>
		<p class="small muted">{tx.save_to_device_hint}</p>
		{#if error}<p class="notice error">{error}</p>{/if}
		{#if items === null}
			<p class="muted">{tx.loading}</p>
		{:else if items.length === 0 && !error}
			<p class="muted">{tx.nothing_to_save_yet}</p>
		{:else}
			{#each groups as [group, list] (group)}
				<section>
					{#if group}<h3 class="small">{group}</h3>{/if}
					<ul>
						{#each list as x (x.id)}
							<li>
								<div class="what">
									<strong>{x.label}</strong>
									<span class="small muted">{bytes(x.size)}{#if x.saved_at} · {tx.saved_when(ago(x.saved_at))}{/if}</span>
									{#if x.subtitles.length}
										<span class="subs small">
											{tx.subtitles_word}:
											{#each x.subtitles as sub (sub.suffix)}
												<button class="link" disabled={!!busy} onclick={() => save('sub', x.id, sub.suffix)}>{sub.suffix}</button>
											{/each}
										</span>
									{/if}
								</div>
								<button class="small" class:primary={!x.saved_at} disabled={!!busy} onclick={() => save(x.target, x.id)}>
									{busy === `${x.target}:${x.id}:` ? tx.saving_word : tx.save_word}
								</button>
							</li>
						{/each}
					</ul>
				</section>
			{/each}
		{/if}
		<div class="row end"><button type="button" onclick={() => dialog?.close()}>{tx.close}</button></div>
	</div>
</dialog>

<style>
	dialog.save {
		width: min(32rem, calc(100vw - 2rem));
	}
	h2 {
		margin: 0;
		overflow-wrap: anywhere;
	}
	h3 {
		margin: 0.5rem 0 0.25rem;
		color: var(--muted);
		font-weight: 600;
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
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
		padding: 0.45rem 0.6rem;
		border: 1px solid var(--border);
		border-radius: 8px;
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 0.1rem;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.subs {
		display: flex;
		flex-wrap: wrap;
		gap: 0.25rem 0.5rem;
		align-items: baseline;
		color: var(--muted);
	}
	button.link {
		background: none;
		border: 0;
		padding: 0;
		color: var(--accent);
		text-decoration: underline;
		cursor: pointer;
		font: inherit;
	}
</style>
