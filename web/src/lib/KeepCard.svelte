<script lang="ts">
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, get, patch } from './api.ts';

	// Settings > Library > Watch once: a title kept until it's watched has its files deleted
	// (to the recycle folder) this many days after it's watched; each episode of a show on
	// its own. Every movie and show kept that way, the same.
	let days = $state<number | null>(null);
	let busy = $state(false);
	let error = $state('');
	let saved = $state(false);

	$effect(() => {
		get<{ config: { storage?: { keep_after_watched_days?: number } } }>('/system/config')
			.then((c) => (days = c.config.storage?.keep_after_watched_days ?? 2))
			.catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
	});

	async function save(n: number) {
		if (!(n >= 1 && n <= 60)) return;
		busy = true;
		error = '';
		saved = false;
		try {
			await patch('/system/config', { storage: { keep_after_watched_days: n } });
			days = n;
			saved = true;
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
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
</style>
