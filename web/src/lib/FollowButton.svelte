<script lang="ts">
	// Follow someone from their page: a director's, writer's or actor's new and upcoming work
	// arrives like a followed list's (added, or waiting for a yes, as Settings say); an artist
	// is added for their new albums only.
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, del, get, post, type S } from './api.ts';

	let { tmdbId = 0, knownFor = null, mbid = null }: { tmdbId?: number; knownFor?: string | null; mbid?: string | null } = $props();
	type Role = 'directing' | 'writing' | 'acting';
	const ROLES: Role[] = ['directing', 'writing', 'acting'];
	const fromKnown = (k: string | null): Role => (k === 'Directing' ? 'directing' : k === 'Writing' ? 'writing' : 'acting');
	let role = $state<Role>('acting');
	let lists = $state<S['ListOut'][]>([]);
	let busy = $state(false);
	let error = $state('');
	let said = $state('');
	$effect(() => {
		role = fromKnown(knownFor);
	});
	const following = $derived(lists.filter((l) => l.kind === 'tmdb_person' && l.ref.startsWith(`${tmdbId}:`)));
	const words: Record<Role, () => string> = { directing: () => tx.follow_directing, writing: () => tx.follow_writing, acting: () => tx.follow_acting };
	async function load() {
		if (!tmdbId) return;
		const got = await get<S['ListOut'][]>('/watchlist/lists').catch(() => lists);
		lists = Array.isArray(got) ? got : [];
	}
	$effect(() => {
		void tmdbId;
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
	const follow = () => act(() => post('/watchlist/lists', { url: `https://www.themoviedb.org/person/${tmdbId}#${role}` }));
	const unfollow = (l: S['ListOut']) => act(() => del(`/watchlist/lists/${l.id}`));
	async function followArtist() {
		busy = true;
		error = '';
		try {
			await post('/music/artists', { mbid, monitor_mode: 'future' });
			said = tx.follow_artist_done;
		} catch (e) {
			if (e instanceof ApiError && e.status === 409) said = tx.follow_artist_already;
			else error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
	const roleOf = (l: S['ListOut']) => (l.ref.split(':')[1] || '') as Role | '';
</script>

{#if mbid}
	<span class="follow">
		{#if said}<span class="muted small" role="status">{said}</span>
		{:else}<button class="small" onclick={followArtist} disabled={busy} title={tx.follow_artist_hint}>{tx.follow_new_albums}</button>{/if}
		{#if error}<span class="error small">{error}</span>{/if}
	</span>
{:else if tmdbId}
	<span class="follow">
		{#each following as l (l.id)}
			<span class="small">{tx.following_role(roleOf(l) ? words[roleOf(l) as Role]() : tx.follow_known_for)}</span>
			<button class="small link" onclick={() => unfollow(l)} disabled={busy}>{tx.unfollow}</button>
		{/each}
		{#if !following.some((l) => roleOf(l) === role)}
			<select class="small" bind:value={role} aria-label={tx.follow_what}>
				{#each ROLES as r (r)}<option value={r}>{words[r]()}</option>{/each}
			</select>
			<button class="small primary" onclick={follow} disabled={busy} title={tx.follow_hint}>{tx.follow_person}</button>
		{/if}
		{#if error}<span class="error small">{error}</span>{/if}
	</span>
{/if}

<style>
	.follow {
		display: inline-flex;
		flex-wrap: wrap;
		gap: 0.4rem;
		align-items: center;
	}
	.error {
		color: var(--error);
	}
</style>
