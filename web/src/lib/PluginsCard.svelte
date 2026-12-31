<script lang="ts">
	import { srv } from '#lib/i18n/serverText.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ask } from '#lib/dialogs.svelte.ts';
	import PluginSettingsForm from './PluginSettingsForm.svelte';
	import { ApiError, del, get, patch, post, upload, type S } from './api.ts';
	import { session } from './session.svelte.ts';
	// where .whl files copied by hand are installed from (a NAS share, a Docker volume)
	const dropFolder = $derived.by(() => {
		const d = session.host?.data_dir;
		if (!d) return null;
		const sep = d.includes('\\') && !d.includes('/') ? '\\' : '/'; // as this system writes paths
		return [d.replace(/[\\/]+$/, ''), 'plugins', 'drop'].join(sep);
	});

	// Plugins: what's installed, on or off, what each uses, its settings; install from a
	// wheel file. Plugins run with Fetchbox's full access, so the install and the first time
	// one is turned on say so plainly.
	type P = S['PluginOut'];
	let plugins = $state<P[] | null>(null);
	let error = $state('');
	let busy = $state('');
	// each plugin updated by itself from Fetchbox's latest release (Settings: updates.plugins)
	let autoUpdate = $state<Record<string, boolean>>({});
	let checking = $state(true); // (updates are only found while checking for them is on)
	let autoKnown = $state(false); // (the boxes show once the saved choice is known)
	$effect(() => {
		get<S['ConfigOut']>('/system/config')
			.then((c) => {
				const u = (c.config as { updates?: { check?: boolean; plugins?: Record<string, boolean> } }).updates;
				autoUpdate = { ...(u?.plugins ?? {}) };
				checking = u?.check ?? true;
				autoKnown = true;
			})
			.catch(() => {});
	});
	async function setAuto(p: P, on: boolean) {
		try {
			await patch('/system/config', { updates: { plugins: { [p.id]: on } } });
			autoUpdate = { ...autoUpdate, [p.id]: on };
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
	let open = $state<Record<string, boolean>>({});

	// The plugins Fetchbox's releases carry, to install from here
	let directory = $state<S['DirectoryPluginOut'][]>([]);
	const available = $derived(directory.filter((d) => !d.installed && !(plugins ?? []).some((p) => p.id === d.id)));
	async function load() {
		try {
			plugins = await get<P[]>('/plugins');
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
		const listed = await get<S['DirectoryPluginOut'][]>('/plugins/directory').catch(() => directory);
		directory = Array.isArray(listed) ? listed : [];
	}
	const reaches = (d: S['DirectoryPluginOut']) =>
		d.permissions.length
			? d.permissions
					.map((x) => (x.id !== 'network' ? srv(x.words) : `${srv(x.words)} (${d.hosts.length ? tx.plugin_only_hosts(d.hosts.join(', ')) : tx.plugin_any_host})`))
					.join(' · ')
			: tx.nothing_beyond_fetchbox;
	async function installListed(d: S['DirectoryPluginOut']) {
		const ok = await ask(tx.turn_on_plugin_confirm(d.name, reaches(d), TRUST), tx.install);
		if (ok) await act(d.id, () => post('/plugins/install-url', { url: d.url }));
	}
	$effect(() => {
		load();
	});

	const TRUST = $derived(tx.plugins_trust);
	const uses = (p: P) =>
		p.permissions.length
			? p.permissions
					.map((x) =>
						x.id !== 'network' ? srv(x.words) : `${srv(x.words)} (${p.hosts?.length ? tx.plugin_only_hosts(p.hosts.join(', ')) : tx.plugin_any_host})`
					)
					.join(' · ')
			: tx.nothing_beyond_fetchbox;

	function status(p: P): [string, string] {
		if (p.running) return [tx.plugin_running, 'ok'];
		if (!p.approved) return [tx.plugin_not_approved, 'warn'];
		if (!p.enabled) return [tx.plugin_off, 'muted'];
		if (p.settings.some((s) => s.missing.length)) return [tx.plugin_needs_settings, 'warn'];
		return [tx.plugin_not_running, 'error'];
	}

	async function act(name: string, fn: () => Promise<unknown>) {
		busy = name;
		error = '';
		try {
			await fn();
			await load();
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = '';
		}
	}

	// A plugin's actions for the whole library: run as a job; its result shown when done
	let running = $state<Record<string, boolean>>({});
	let results = $state<Record<string, string>>({});
	async function runLibrary(p: P, a: P['actions'][number]) {
		const key = `${p.id}/${a.addon}/${a.method}`;
		running[key] = true;
		results[key] = tx.working_ellipsis;
		try {
			const r = await post<S['PluginJobOut']>(`/plugins/${p.id}/actions/${a.addon}/${a.method}`, {});
			if (!r.job_id) {
				results[key] = tx.already_running;
				return;
			}
			for (;;) {
				await new Promise((ok) => setTimeout(ok, 1500));
				const j = await get<S['JobOut']>(`/jobs/${r.job_id}`);
				if (j.status === 'succeeded') {
					const res = (j.result ?? {}) as Record<string, unknown>;
					results[key] = typeof res.message === 'string' ? res.message : typeof res.skipped === 'string' ? res.skipped : tx.done;
					break;
				}
				if (j.status === 'failed' || j.status === 'cancelled') {
					results[key] = j.error ?? tx.it_failed;
					break;
				}
			}
		} catch (e) {
			results[key] = e instanceof ApiError ? e.message : String(e);
		} finally {
			running[key] = false;
		}
	}

	async function toggle(p: P) {
		if (!p.enabled && !p.approved) {
			const ok = await ask(tx.turn_on_plugin_confirm(p.name, uses(p), TRUST), tx.turn_on);
			if (!ok) return;
		}
		await act(p.id, () => patch(`/plugins/${p.id}`, { enabled: !p.enabled }));
	}

	// a newer version in Fetchbox's latest release: replaces this one, settings kept, on or
	// off as it was
	async function update(p: P) {
		if (!p.update) return;
		await act(p.id, () => post(`/plugins/${p.id}/update`));
	}

	async function remove(p: P) {
		const ok = await ask(tx.remove_plugin_confirm(p.name), tx.remove, true);
		if (ok) await act(p.id, () => del(`/plugins/${p.id}`));
	}

	let url = $state('');
	async function fromUrl(e: SubmitEvent) {
		e.preventDefault();
		const u = url.trim();
		if (!u) return;
		const ok = await ask(tx.install_plugin_at_confirm(u, TRUST), tx.install);
		if (ok) {
			await act('install', () => post('/plugins/install-url', { url: u }));
			if (!error) url = '';
		}
	}

	async function onFile(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		const ok = await ask(tx.install_file_confirm(file.name, TRUST), tx.install);
		if (ok) await act('install', () => upload('/plugins/install', file));
	}
</script>

<div class="card stack">
	<p class="muted small">
		{tx.plugins_add_to_fetchbox_subtitles_a(TRUST)}
		<a href="https://github.com/getfetchbox/fetchbox/blob/main/docs/plugin-list.md" target="_blank" rel="noreferrer">{tx.available_plugins}</a>
		·
		<a href="https://github.com/getfetchbox/fetchbox/blob/main/docs/plugins.md" target="_blank" rel="noreferrer">{tx.writing_plugins}</a>
	</p>
	<label class="small">{tx.install_from_a_file_whl} <input type="file" accept=".whl" onchange={onFile} disabled={!!busy} /></label>
	<form class="row small" onsubmit={fromUrl}>
		<input class="grow" type="url" bind:value={url} placeholder={tx.or_its_address_https_fetchbox_comics} aria-label={tx.plugin_address} />
		<button disabled={!url.trim() || !!busy}>{tx.install}</button>
	</form>
	{#if dropFolder}
		<p class="muted small">
			{tx.or_copy_the_whl_into} <code>{dropFolder}</code>{tx.it_s_installed_within_a_minute}
		</p>
	{/if}
	{#if error}<p class="notice error small">{error}</p>{/if}
	{#if available.length}
		<section class="stack" aria-labelledby="more-plugins">
			<h3 id="more-plugins" class="small">{tx.more_plugins}</h3>
			{#each available as d (d.id)}
				<div class="plugin stack listed">
					<div class="spread">
						<div><strong>{d.name}</strong> <span class="muted small">{d.version}</span></div>
						<button class="small primary" onclick={() => installListed(d)} disabled={!!busy}>{busy === d.id ? tx.installing_ellipsis : tx.install}</button>
					</div>
					{#if d.description}<p class="small">{srv(d.description)}</p>{/if}
					<p class="muted small">
						{reaches(d)}{#if d.kinds.length}{tx.adds(' · ', d.kinds.join(', '))}{/if}{d.needs.length ? ` · ${tx.plugin_needs(d.needs.join(', '))}` : ''}
					</p>
				</div>
			{/each}
		</section>
	{/if}
	{#if plugins === null}
		<p class="muted small">{tx.loading}</p>
	{:else if plugins.length === 0}
		<p class="muted small">{tx.no_plugins_installed}</p>
	{:else}
		{#each plugins as p (p.id)}
			{@const [label, tone] = status(p)}
			<div class="plugin stack">
				<div class="spread">
					<div>
						<strong>{p.name}</strong>
						{#if p.version}<span class="muted small">{p.version}</span>{/if}
						<span class="pill {tone} small">{label}</span>
						{#if p.update}<span class="pill warn small">{tx.available(p.update.version)}</span>{/if}
					</div>
					<div class="row">
						{#if p.update}<button class="small primary" onclick={() => update(p)} disabled={!!busy} title={tx.install_from_fetchbox_s_latest_release(p.update.version)}>{busy === p.id ? tx.updating_ellipsis : tx.update_to(p.update.version)}</button>{/if}
						<button class="small" onclick={() => toggle(p)} disabled={!!busy || !p.api_supported}>{p.enabled ? tx.turn_off : tx.turn_on}</button>
						<button class="small danger" onclick={() => remove(p)} disabled={!!busy}>{tx.remove}</button>
					</div>
				</div>
				{#if p.description}<p class="small">{srv(p.description)}</p>{/if}
				{#if autoKnown}<label class="check small auto"
					><input type="checkbox" checked={autoUpdate[p.id] ?? false} disabled={!checking} onchange={(e) => setAuto(p, e.currentTarget.checked)} />
					{tx.update_automatically}</label
				>{/if}
				<p class="muted small">
					{uses(p)}{#if p.contributes.length}{tx.adds(' · ', p.contributes.map((c) => c.name).join(', '))}{/if}
					{#if p.homepage} · <a href={p.homepage} target="_blank" rel="noreferrer">{tx.homepage}</a>{/if}
				</p>
				{#if p.running && p.isolation}
					<p class="muted small">{p.isolation.confined ? tx.plugin_kept_apart : tx.plugin_own_process}</p>
					{#if p.isolation.refused}
						<p class="notice warn small">{tx.plugin_refused(p.isolation.refused, p.isolation.refusals.at(-1)?.what ?? '')}</p>
					{/if}
				{/if}
				{#if p.running}
					{#each p.actions.filter((a) => a.on === 'library') as a (`${a.addon}/${a.method}`)}
						{@const key = `${p.id}/${a.addon}/${a.method}`}
						<div class="row small">
							<button class="small" onclick={() => runLibrary(p, a)} disabled={!!running[key]}>{srv(a.label)}</button>
							{#if results[key]}<span class="muted">{results[key]}</span>{/if}
						</div>
					{/each}
				{/if}
				{#if !p.api_supported}
					<p class="notice warn small">{tx.written_for_plugin_api_this_fetchbox(p.api)}</p>
				{:else if p.error && p.enabled}
					<p class="notice warn small">{p.error}</p>
				{/if}
				{#each p.settings.filter((s) => s.schema) as part (part.id)}
					<details bind:open={open[`${p.id}/${part.id}`]}>
						<summary>{p.settings.length > 1 ? tx.part_settings(srv(part.name)) : tx.settings_word}{#if part.missing.length}<span class="dot" title={tx.settings_needed}></span>{/if}</summary>
						<PluginSettingsForm plugin={p.id} {part} onsaved={load} />
					</details>
				{/each}
			</div>
		{/each}
	{/if}
</div>

<style>
	.plugin {
		border-top: 1px solid var(--border);
		padding-top: 0.75rem;
	}
	/* its description and what it uses read as one block, not three spaced-out lines */
	.plugin p {
		margin: 0;
	}
	.pill {
		display: inline-block;
		white-space: nowrap; /* a tag stays on one line */
		margin-left: 0.4rem;
		padding: 0.1rem 0.5rem;
		border-radius: 999px;
		border: 1px solid var(--border);
	}
	.pill.ok {
		color: var(--ok, #3fb37f);
	}
	.pill.warn {
		color: var(--warn, #d9a441);
	}
	.pill.error {
		color: var(--danger, #e5534b);
	}
	.dot {
		display: inline-block;
		width: 0.5rem;
		height: 0.5rem;
		margin-left: 0.4rem;
		border-radius: 50%;
		background: var(--warn, #d9a441);
	}
	summary {
		cursor: pointer;
	}
</style>
