<script lang="ts">
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, get, patch } from './api.ts';

	// Settings > Library > Watch once: a title kept until it's watched has its files deleted
	// (to the recycle folder) this many days after it's watched; each episode of a show on
	// its own. Every movie and show kept that way, the same. And what then: a kept movie
	// whose time is up leaves the library too (or stays, not monitored); an ended show too,
	// once nothing of it is left.
	let days = $state<number | null>(null);
	let remove = $state(true);
	let busy = $state(false);
	let error = $state('');
	let saved = $state(false);

	$effect(() => {
		get<{ config: { storage?: { keep_after_watched_days?: number; keep_remove_when_deleted?: boolean } } }>('/system/config')
			.then((c) => {
				days = c.config.storage?.keep_after_watched_days ?? 2;
				remove = c.config.storage?.keep_remove_when_deleted ?? true;
			})
			.catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
	});

	async function save(n: number) {
		if (!(n >= 1 && n <= 60)) return;
		if (await store({ keep_after_watched_days: n })) days = n;
	}
	async function saveRemove(on: boolean) {
		if (await store({ keep_remove_when_deleted: on })) remove = on;
	}
	async function store(storage: Record<string, unknown>): Promise<boolean> {
		busy = true;
		error = '';
		saved = false;
		try {
			await patch('/system/config', { storage });
			saved = true;
			return true;
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
			return false;
		} finally {
			busy = false;
		}
	}
</script>

<div class="card stack">
	<h3>{tx.keep_until_watched_title}</h3>
	<p class="muted small">{tx.keep_until_watched_about}</p>
	{#if days !== null}
		<label class="inline small">
			{tx.keep_after_watched_days}
			<input class="days" type="number" min="1" max="60" value={days} disabled={busy} onchange={(e) => save(Number(e.currentTarget.value))} />
		</label>
		<label class="field small">
			{tx.keep_after_deleted}
			<select value={remove ? 'remove' : 'stay'} disabled={busy} onchange={(e) => saveRemove(e.currentTarget.value === 'remove')}>
				<option value="remove">{tx.keep_after_deleted_remove}</option>
				<option value="stay">{tx.keep_after_deleted_stay}</option>
			</select>
			<span class="muted">{tx.keep_after_deleted_shows}</span>
		</label>
	{/if}
	{#if saved}<p class="muted small">{tx.saved_dot}</p>{/if}
	{#if error}<p class="notice error small">{error}</p>{/if}
</div>

<style>
	h3,
	p {
		margin: 0;
	}
	input.days {
		width: 4.5rem;
	}
	.field {
		display: grid;
		gap: 0.3rem;
		justify-items: start;
	}
	.field select {
		max-width: 100%;
	}
</style>
