<script lang="ts">
	// Follow a movie series (a TMDB collection): its new films arrive like a followed list's.
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, del, get, post, type S } from './api.ts';

	let { id }: { id: number } = $props();
	let lists = $state<S['ListOut'][]>([]);
	let busy = $state(false);
	let error = $state('');
	const mine = $derived(lists.find((l) => l.kind === 'tmdb_collection' && l.ref === String(id)));
	async function load() {
		const got = await get<S['ListOut'][]>('/watchlist/lists').catch(() => lists);
		lists = Array.isArray(got) ? got : [];
	}
	$effect(() => {
		void id;
		load();
	});
	async function act(fn: () => Promise<unknown>) {
		busy = true;
		error = '';
		try {
			await fn();
			await load();
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
</script>

{#if mine}
	<span class="small muted">{tx.following_series}</span>
	<button type="button" class="small link" onclick={() => act(() => del(`/watchlist/lists/${mine.id}`))} disabled={busy}>{tx.unfollow}</button>
{:else}
	<button type="button" class="small" onclick={() => act(() => post('/watchlist/lists', { url: `https://www.themoviedb.org/collection/${id}` }))} disabled={busy} title={tx.follow_series_hint}>{tx.follow_series}</button>
{/if}
{#if error}<span class="small error">{error}</span>{/if}

<style>
	.error {
		color: var(--error);
	}
</style>
