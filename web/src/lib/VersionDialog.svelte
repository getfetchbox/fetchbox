<script lang="ts" module>
	// Adding a version (a choice of the title's kind's other profiles, each with roughly
	// how much more space it takes) or removing one (its files kept or recycled).
	export type VersionChoice = { profileId: string; name: string; size: number | null };
	export type VersionAsk =
		| {
				mode: 'add';
				heading: string;
				what: string;
				note: string;
				choices: VersionChoice[] | null; // null while the sizes load
				add: (profileId: string) => unknown;
		  }
		| { mode: 'remove'; heading: string; remove: (deleteFiles: boolean) => unknown };
</script>

<script lang="ts">
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { bytes } from './api.ts';

	let { ask, busy = false, onclose }: { ask: VersionAsk | null; busy?: boolean; onclose: () => void } = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let picked = $state('');
	let recycle = $state(false);

	$effect(() => {
		const a = ask;
		if (!a) {
			if (dialog?.open) dialog.close();
			return;
		}
		recycle = false;
		if (dialog && !dialog.open) dialog.showModal();
	});
	$effect(() => {
		if (ask?.mode === 'add' && ask.choices && !ask.choices.some((c) => c.profileId === picked)) picked = ask.choices[0]?.profileId ?? '';
	});
	const close = () => dialog?.close();
	function go(e: SubmitEvent) {
		e.preventDefault();
		if (!ask) return;
		if (ask.mode === 'add') {
			if (picked) ask.add(picked);
		} else ask.remove(recycle);
		close();
	}
</script>

<dialog class="version" bind:this={dialog} onclose={onclose} aria-labelledby="version-title">
	{#if ask}
		<form onsubmit={go}>
			<header>
				<h2 id="version-title">{ask.heading}</h2>
				<button type="button" class="x" onclick={close} aria-label={tx.close} title={tx.close}>✕</button>
			</header>
			<div class="body">
				{#if ask.mode === 'add'}
					<p>{ask.what}</p>
					{#if ask.choices === null}
						<p class="muted">{tx.loading}</p>
					{:else if ask.choices.length === 0}
						<p class="notice">{tx.no_other_profiles}</p>
					{:else}
						{#each ask.choices as c (c.profileId)}
							<label class="opt" class:on={picked === c.profileId}>
								<input type="radio" name="profile" value={c.profileId} bind:group={picked} />
								<span><b>{c.name}</b>{#if c.size}<span class="muted">{tx.about_more(bytes(c.size))}</span>{/if}</span>
							</label>
						{/each}
						<p>{ask.note}</p>
					{/if}
				{:else}
					<p>{tx.remove_version_note}</p>
					<label class="opt" class:on={!recycle}><input type="radio" name="files" checked={!recycle} onchange={() => (recycle = false)} /><span>{tx.version_keep_files}</span></label>
					<label class="opt" class:on={recycle}><input type="radio" name="files" checked={recycle} onchange={() => (recycle = true)} /><span>{tx.version_recycle_files}</span></label>
				{/if}
			</div>
			<footer>
				<button type="button" onclick={close}>{tx.cancel}</button>
				{#if ask.mode === 'add'}
					<button class="primary" type="submit" disabled={busy || !ask.choices?.length || !picked}>{tx.add_version}</button>
				{:else}
					<button class="danger" type="submit" disabled={busy}>{tx.remove}</button>
				{/if}
			</footer>
		</form>
	{/if}
</dialog>

<style>
	dialog.version {
		width: min(30rem, calc(100vw - 2rem));
		padding: 0;
	}
	header {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 1rem;
		padding: 0.8rem 0.8rem 0.6rem 1rem;
		border-bottom: 1px solid var(--border);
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
	}
	.body {
		padding: 0.8rem 1rem;
	}
	.body p {
		margin: 0.2rem 0 0.7rem;
		color: var(--muted);
		font-size: 0.88rem;
	}
	.opt {
		display: flex;
		align-items: flex-start;
		gap: 0.6rem;
		padding: 0.6rem 0.7rem;
		margin-bottom: 0.5rem;
		border: 1px solid var(--border);
		border-radius: var(--radius);
		cursor: pointer;
	}
	.opt.on {
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 10%, transparent);
	}
	.opt b {
		display: block;
	}
	.opt .muted {
		font-size: 0.82rem;
	}
	footer {
		display: flex;
		justify-content: flex-end;
		gap: 0.5rem;
		padding: 0.7rem 1rem 0.9rem;
		border-top: 1px solid var(--border);
	}
</style>
