<script lang="ts">
	import { localUrl } from '#lib/i18n/links.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { goto } from '$app/navigation';
	import MediaServersCard from '#lib/MediaServersCard.svelte';
	import { ApiError, bytes, get, patch, post, type S } from '#lib/api.ts';
	import { defaultProfileId } from '#lib/kinds.ts';

	// First-run setup: one step at a time, every step optional (Skip), the whole thing too
	// (Skip setup). Each step uses the same endpoints as Settings, so what's done here is
	// what Settings shows. Run it again any time from Settings > System.
	type Status = S['SetupStatus'];
	const STEPS = $derived([tx.step_welcome, tx.step_library_folders, tx.step_movies_tv, tx.step_quality, tx.step_indexer, tx.step_media_server, tx.step_done]);
	let step = $state(0);
	let status = $state<Status | null>(null);
	let destinations = $state<S['DestinationOut'][]>([]);
	let skipped = $state<Set<number>>(new Set());
	let saved = $state<Set<number>>(new Set()); // steps done here (folders saved, the engine chosen)
	let busy = $state(false);
	let error = $state('');
	let note = $state('');

	async function load() {
		try {
			[status, destinations] = await Promise.all([get<Status>('/system/setup'), get<S['DestinationOut'][]>('/destinations')]);
			if (!Object.keys(paths).length) paths = Object.fromEntries(status.folders.map((f) => [f.id, f.path]));
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
	$effect(() => {
		load();
		get<{ path: string; free: number | null } | null>('/downloads/folder').then((f) => (dlFolder = f)).catch(() => {});
	});
	let dlFolder = $state<{ path: string; free: number | null } | null>(null); // where downloads stay

	// whether a step has something set up (a ✓ beside it)
	const done = (i: number): boolean => {
		const s = status;
		if (!s) return false;
		return [false, saved.has(1), true, saved.has(3), s.indexers > 0, s.media_servers > 0, false][i] ?? false;
	};
	const go = (i: number) => ((step = i), (error = ''), (note = ''));
	// the media server step: one added there (its card) shows here as soon as it's saved
	$effect(() => {
		if (step !== 5) return;
		const t = setInterval(load, 3000);
		return () => clearInterval(t);
	});
	const skip = () => ((skipped = new Set([...skipped, step])), go(step + 1));

	async function finish() {
		try {
			await patch('/system/config', { setup: { dismissed: true } });
		} catch {
			// not essential: it just may open again
		}
	}
	async function leave() {
		await finish();
		await goto('/');
	}

	async function run(what: () => Promise<void>) {
		busy = true;
		error = note = '';
		try {
			await what();
			await load();
		} catch (e) {
			error = e instanceof ApiError ? [e.message, ...e.fields.map((f) => f.message)].join(' · ') : String(e);
		} finally {
			busy = false;
		}
	}

	// 1. library folders
	let paths = $state<Record<string, string>>({});
	const KIND: Record<string, string> = $derived({ movie: tx.movies, series: tx.tv_shows, music: tx.tab_music });
	const ORDER = ['movie', 'series', 'music'];
	const saveFolders = () =>
		run(async () => {
			for (const f of status?.folders ?? []) {
				const p = (paths[f.id] ?? '').trim();
				if (p && p !== f.path) await patch(`/destinations/${f.id}`, { path: p }, f.etag);
			}
			saved = new Set([...saved, 1]);
			go(step + 1);
		});

	// 2. movies and TV information: a TMDB key (the fuller experience) and a TheTVDB key
	// (anime by absolute episode), both optional; whichever is filled in is saved
	let tmdbKey = $state('');
	let tvdbKey = $state('');
	let tvdbPin = $state('');
	const saveKeys = () =>
		run(async () => {
			const tmdb = tmdbKey.trim();
			const tvdb = tvdbKey.trim();
			await patch('/system/config', {
				...(tmdb ? { tmdb: { api_key: tmdb } } : {}),
				...(tvdb ? { tvdb: { api_key: tvdb, pin: tvdbPin.trim() || null } } : {})
			});
			go(step + 1);
		});

	// 3. quality: the list new movies and shows get (1080p unless chosen)
	type Video = 'movie' | 'series';
	let profiles = $state<S['ProfileOut'][]>([]);
	let quality = $state<Record<Video, string>>({ movie: '', series: '' });
	$effect(() => {
		if ((step !== 3 && step !== STEPS.length - 1) || profiles.length) return; // (and Done's summary)
		Promise.all([
			get<S['ProfileOut'][]>('/quality-profiles'),
			get<S['ConfigOut']>('/system/config')
		])
			.then(([p, c]) => {
				profiles = p;
				for (const k of ['movie', 'series'] as const) quality[k] = defaultProfileId(k, p, c.config.rules as object);
			})
			.catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
	});
	const listsOf = (k: Video) => profiles.filter((p) => p.kind === k);
	const saveQuality = () =>
		run(async () => {
			const rules = Object.fromEntries(
				(['movie', 'series'] as const).map((k) => [k, { default_profile_id: quality[k] || null }])
			);
			await patch('/system/config', { rules });
			saved = new Set([...saved, 3]);
			go(step + 1);
		});

	// 4. indexer (Prowlarr)
	let prowlarr = $state({ url: '', api_key: '' });
	const addIndexer = () =>
		run(async () => {
			const ix = await post<S['IndexerOut']>('/indexers', {
				kind: 'prowlarr',
				name: 'Prowlarr',
				settings: { url: prowlarr.url.trim(), api_key: prowlarr.api_key.trim() || null }
			});
			const t = await post<S['TestResult']>(`/indexers/${ix.id}/test`);
			note = t.ok ? tx.prowlarr_added(t.message) : '';
			if (!t.ok) throw new Error(tx.added_test_failed(t.message));
		});
</script>

<!-- every step's way on: Skip while nothing's set up in it, Continue once something is -->
{#snippet next(set: boolean)}
	{#if set}<button onclick={() => go(step + 1)}>{tx.continue_word}</button>{:else}<button onclick={skip}>{tx.skip}</button>{/if}
{/snippet}

<main class="setup">
	<div class="spread">
		<h1>{tx.set_up_fetchbox}</h1>
		{#if step < STEPS.length - 1}<button class="link" onclick={leave}>{tx.skip_setup}</button>{/if}
	</div>
	<ol class="steps" aria-label={tx.steps}>
		{#each STEPS as name, i (name)}
			<li class:current={i === step} class:past={i < step}>
				<button class="link" onclick={() => go(i)}>
					<span class="mark">{done(i) && i > 0 && i < STEPS.length - 1 ? '✓' : i + 1}</span>
					{name}
				</button>
			</li>
		{/each}
	</ol>
	{#if error}<p class="notice error">{error}</p>{/if}
	{#if note}<p class="notice">{note}</p>{/if}

	<div class="card stack">
		{#if step === 0}
			<h2>{tx.welcome}</h2>
			<p>
				{tx.fetchbox_finds_the_movies_shows_and}
			</p>
			<p class="muted">{tx.every_step_is_optional_skip_any}</p>
			<div class="row">
				<button class="primary" onclick={() => go(1)}>{tx.start}</button>
				<button onclick={leave}>{tx.skip_setup}</button>
			</div>
		{:else if step === 1}
			<h2>{tx.library_folders}</h2>
			<p class="muted">{tx.where_each_kind_goes_point_them}</p>
			{#each [...(status?.folders ?? [])].sort((a, b) => ORDER.indexOf(a.media_kind) - ORDER.indexOf(b.media_kind)) as f (f.id)}
				<label class="field">
					<span>{KIND[f.media_kind] ?? f.name}</span>
					<input bind:value={paths[f.id]} spellcheck="false" aria-label={tx.folder_2(KIND[f.media_kind] ?? f.name)} />
				</label>
			{/each}
			{#if dlFolder}<p class="small muted" style="overflow-wrap: anywhere">{tx.setup_download_folder(dlFolder.path, bytes(dlFolder.free))}</p>{/if}
			<div class="row">
				<button class="primary" onclick={saveFolders} disabled={busy}>{tx.save_and_continue}</button>
				{@render next(false)}
			</div>
		{:else if step === 2}
			<h2>{tx.movies_and_tv_information}</h2>
			<p class="muted"><strong>{tx.nothing_to_do_here_unless_you}</strong> {tx.without_a_key_shows_come_from}</p>
			<fieldset class="pair">
				<legend>TMDB</legend>
				<p class="muted small">
					<strong>{tx.optional_3}</strong> {tx.a_free_tmdb_key_gives_the}
					<a href={localUrl('https://www.themoviedb.org/settings/api')} target="_blank" rel="noreferrer">{tx.themoviedb_org_settings_api}</a> {tx.and_paste_the_api_key_v3}
				</p>
				{#if status?.tmdb}<p class="ok small">{tx.a_tmdb_key_is_set}</p>{/if}
				<label class="field"><span>{tx.tmdb_api_key}</span><input type="password" bind:value={tmdbKey} autocomplete="off" spellcheck="false" /></label>
			</fieldset>
			<fieldset class="pair">
				<legend>TheTVDB</legend>
				<p class="muted small">
					<strong>{tx.anime_optional}</strong> {tx.releases_numbered_by_absolute_episode_show}
					<a href="https://thetvdb.com/api-information" target="_blank" rel="noreferrer">{tx.thetvdb_com_api_information}</a>
					{tx.setup_tvdb_pin_note}
				</p>
				{#if status?.tvdb}<p class="ok small">{tx.a_tvdb_key_is_set}</p>{/if}
				<div class="key-row">
					<label class="field grow"><span>{tx.tvdb_api_key}</span><input type="password" bind:value={tvdbKey} autocomplete="off" spellcheck="false" /></label>
					<label class="field pin"><span>{tx.pin} <span class="muted">{tx.if_needed}</span></span><input type="password" bind:value={tvdbPin} autocomplete="off" spellcheck="false" /></label>
				</div>
			</fieldset>
			<div class="row">
				<button class="primary" onclick={saveKeys} disabled={busy || !(tmdbKey.trim() || tvdbKey.trim())}>{tx.save_and_continue}</button>
				{@render next(!!(status?.tmdb || status?.tvdb))}
			</div>
		{:else if step === 3}
			<h2>{tx.setup_quality}</h2>
			<p class="muted">{tx.setup_quality_hint}</p>
			{#each [['movie', tx.movies], ['series', tx.tv_shows]] as const as [k, label] (k)}
				<fieldset class="pair">
					<legend>{label}</legend>
					<label class="field"
						><span>{tx.setup_quality_list}</span>
						<select bind:value={quality[k]} disabled={!profiles.length}>
							{#each listsOf(k) as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
						</select></label
					>
				</fieldset>
			{/each}
			<p class="muted small">{tx.setup_quality_later}</p>
			<div class="row">
				<button class="primary" onclick={saveQuality} disabled={busy || !profiles.length}>{tx.save_and_continue}</button>
				{@render next(false)}
			</div>
		{:else if step === 4}
			<h2>{tx.indexer}</h2>
			<p class="muted">
				<strong>{tx.recommended}</strong> {tx.fetchbox_searches_indexers_for_releases_with} <a href="https://prowlarr.com" target="_blank" rel="noreferrer">{tx.prowlarr}</a>
				{tx.it_uses_every_indexer_prowlarr_has}
			</p>
			{#if status?.indexers}<p class="ok small">{tx.indexer_set_up(status.indexers, status.indexers === 1 ? '' : 's')}</p>{/if}
			<label class="field"><span>{tx.prowlarr_address}</span><input bind:value={prowlarr.url} placeholder={tx.http_192_168_1_10_9696} spellcheck="false" /></label>
			<label class="field"
				><span>{tx.prowlarr_api_key} <span class="muted small">{tx.prowlarr_settings_general_security}</span></span><input
					bind:value={prowlarr.api_key}
					autocomplete="off"
					spellcheck="false"
				/></label
			>
			<div class="row">
				<button class="primary" onclick={addIndexer} disabled={busy || !prowlarr.url.trim()}>{busy ? tx.testing_ellipsis : tx.add_and_test}</button>
				{@render next(!!status?.indexers)}
			</div>
		{:else if step === 5}
			<h2>{tx.media_server}</h2>
			<p class="muted">{tx.plex_jellyfin_or_emby_fetchbox_asks}</p>
			<MediaServersCard {destinations} />
			<div class="row">
				<!-- (the card saves a server as it's added: this goes on, once there's one) -->
				<button class="primary" onclick={() => go(step + 1)} disabled={!status?.media_servers}>{tx.save_and_continue}</button>
				<button onclick={skip}>{tx.skip}</button>
			</div>
		{:else}
			<h2>{tx.done}</h2>
			<ul class="summary">
				<li>{tx.movies_and_tv_information_2(status?.tmdb ? tx.tmdb_parens : tx.tvmaze_wikidata_parens)}</li>
				<li>{tx.setup_quality_done(profiles.find((p) => p.id === quality.movie)?.name ?? '1080p', profiles.find((p) => p.id === quality.series)?.name ?? '1080p')}</li>
				<li>{tx.indexer_2(status?.indexers ? '✓' : '·', status?.indexers ? '' : tx.skipped_public_domain)}</li>
				<li>{tx.downloads_2(status?.download_clients ? tx.setup_your_client : tx.setup_builtin_engine)}</li>
				<li>{tx.media_server_2(status?.media_servers ? '✓' : '·', status?.media_servers ? '' : tx.setup_skipped)}</li>
			</ul>
			<p class="muted small">{tx.all_of_it_is_in_settings}</p>
			<div class="row">
				<button class="primary" onclick={async () => (await finish(), goto('/add'))}>{tx.add_your_first_title}</button>
				<button onclick={leave}>{tx.go_to_the_library}</button>
			</div>
		{/if}
	</div>
</main>

<style>
	.pair {
		border: 1px solid var(--border);
		border-radius: var(--radius);
		padding: 0.6rem 0.9rem 0.85rem;
		display: grid;
		gap: 0.6rem;
		min-width: 0;
	}
	.pair legend {
		padding: 0 0.3rem;
		font-weight: 600;
	}
	.pair select {
		max-width: 100%;
	}
	.key-row {
		display: flex;
		flex-wrap: wrap;
		gap: 0.6rem;
	}
	.key-row .grow {
		flex: 1 1 14rem;
		min-width: 0;
	}
	.key-row .pin {
		flex: 0 1 9rem;
		min-width: 0;
	}
	.key-row input {
		width: 100%;
		box-sizing: border-box;
	}
	.setup {
		max-width: 46rem;
	}
	.setup .card {
		gap: 0.85rem;
	}
	.setup .card h2,
	.setup .card p {
		margin: 0;
	}
	.steps {
		list-style: none;
		padding: 0;
		margin: 0.5rem 0 1rem;
		display: flex;
		flex-wrap: wrap;
		gap: 0.25rem 1rem;
	}
	.steps li {
		color: var(--muted);
	}
	.steps li.current {
		color: var(--text);
		font-weight: 600;
	}
	.steps .mark {
		display: inline-grid;
		place-items: center;
		width: 1.4rem;
		height: 1.4rem;
		border-radius: 999px;
		border: 1px solid var(--border);
		font-size: 0.8rem;
		margin-right: 0.2rem;
	}
	.steps li.current .mark {
		border-color: var(--accent);
		color: var(--accent);
	}
	.field {
		display: grid;
		gap: 0.3rem;
	}
	.summary {
		list-style: none;
		padding: 0;
		display: grid;
		gap: 0.35rem;
	}
	button.link {
		background: none;
		border: 0;
		padding: 0;
		color: inherit;
		font: inherit;
		cursor: pointer;
	}
</style>
