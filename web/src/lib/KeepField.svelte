<script lang="ts" module>
	// How long a title is kept, as the Add dialogs ask it: for good (the default), until
	// it's watched (movies and shows: a media server says so), or for some days
	export type KeepChoice = 'forever' | 'watched' | '7' | '14' | '30';
	export const DAYS = ['7', '14', '30'] as const;

	/** The add request's `keep` (nothing for good). */
	export function keepBody(choice: KeepChoice): { keep?: { mode: string; days?: number } } {
		if (choice === 'forever') return {};
		if (choice === 'watched') return { keep: { mode: 'watched' } };
		return { keep: { mode: 'days', days: Number(choice) } };
	}
	/** Until watched: only what a media server can tell (movies, shows). */
	export const watchable = (kind: string) => kind === 'movie' || kind === 'series';

	// the media server that would say it's watched ("": none connected), asked once
	let watchingApp: Promise<string> | null = null;
	export function watchApp(): Promise<string> {
		watchingApp ??= get<{ app: string }>('/keep/watching').then(
			(r) => r.app,
			() => {
				watchingApp = null; // (asked again next time)
				return '';
			}
		);
		return watchingApp;
	}
</script>

<script lang="ts">
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { get } from './api.ts';

	let { kind, value = $bindable('forever') }: { kind: string; value: KeepChoice } = $props();
	// until watched: offered once a media server is known to be connected
	let app = $state<string | null>(null);
	$effect(() => {
		if (watchable(kind)) watchApp().then((a) => (app = a));
	});
	const offered = $derived(watchable(kind) && !!app);
	$effect(() => {
		if (value === 'watched' && !offered) value = 'forever';
	});
</script>

<label class="field keep">
	{tx.keep_label}
	<select bind:value>
		<option value="forever">{tx.keep_for_good_choice}</option>
		{#if offered}<option value="watched">{tx.keep_until_ive_watched}</option>{/if}
		{#each DAYS as d (d)}<option value={d}>{tx.keep_for_n_days(Number(d))}</option>{/each}
	</select>
	{#if value === 'watched'}
		<span class="muted small">{kind === 'series' ? tx.keep_watched_hint_series : tx.keep_watched_hint}</span>
	{:else if value !== 'forever'}
		<span class="muted small">{tx.keep_days_hint(Number(value))}</span>
	{:else if watchable(kind) && app === ''}
		<span class="muted small">{tx.keep_watched_needs_server}</span>
	{/if}
</label>

<style>
	.keep {
		display: grid;
		gap: 0.3rem;
	}
	.keep select {
		width: auto;
		max-width: 100%;
		justify-self: start;
	}
</style>
