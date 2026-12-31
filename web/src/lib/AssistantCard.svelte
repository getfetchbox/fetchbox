<script lang="ts">
	// Settings > Apps & API keys: connect an AI assistant (Claude Desktop and others) through
	// Fetchbox's MCP server, fetchbox-mcp. Makes its key, shows the configuration with this
	// Fetchbox's address and the key filled in, and says when an assistant last connected.
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ago, ApiError, get, post, type S } from './api.ts';

	type K = S['ApiKeyOut'];
	const PACKAGE = 'https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox-mcp.tar.gz';
	let keys = $state<K[]>([]);
	let access = $state<'full' | 'read'>('full');
	let key = $state('');
	let copied = $state(false);
	let error = $state('');
	let busy = $state(false);
	const READ = ['media:read', 'discovery:read', 'downloads:read', 'library:read', 'profiles:read', 'storage:read'];
	const address = typeof location === 'undefined' ? '' : location.origin;
	// the keys an assistant used (fetchbox-mcp names itself in each request)
	const used = $derived(
		keys
			.filter((k) => !k.revoked_at && (k.last_used_by ?? '').startsWith('fetchbox-mcp') && k.last_used_at)
			.sort((a, b) => (b.last_used_at ?? '').localeCompare(a.last_used_at ?? ''))
	);
	const config = $derived(
		JSON.stringify(
			{
				mcpServers: {
					fetchbox: {
						command: 'uvx',
						args: ['--refresh-package', 'fetchbox-mcp', '--from', PACKAGE, 'fetchbox-mcp'],
						env: { FETCHBOX_URL: address, FETCHBOX_API_KEY: key || 'fb_…' }
					}
				}
			},
			null,
			2
		)
	);

	async function load() {
		try {
			const got = await get<K[]>('/auth/keys');
			keys = Array.isArray(got) ? got : [];
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
	$effect(() => {
		load();
	});
	async function make() {
		busy = true;
		error = '';
		try {
			const k = await post<S['ApiKeyCreated']>('/auth/keys', { name: tx.assistant_key_name, scopes: access === 'full' ? ['*'] : READ });
			key = k.key;
			copied = false;
			await load();
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
	async function copy() {
		try {
			await navigator.clipboard.writeText(config);
			copied = true;
		} catch {
			copied = false;
		}
	}
</script>

<div class="card stack" id="assistant">
	<h3>{tx.connect_an_ai_assistant}</h3>
	<p class="muted small">
		{tx.assistant_intro}
		<a href="https://github.com/getfetchbox/fetchbox/blob/main/docs/mcp.md" target="_blank" rel="noreferrer">{tx.how}</a>
	</p>
	{#if used.length}
		<p class="notice connected small" role="status">{tx.assistant_connected(ago(used[0].last_used_at ?? ''), used[0].name)}</p>
	{:else}
		<p class="muted small" role="status">{tx.assistant_not_yet}</p>
	{/if}
	<ol class="steps small">
		<li>{tx.assistant_step_uv} <a href="https://docs.astral.sh/uv/getting-started/installation/" target="_blank" rel="noreferrer">uv</a></li>
		<li class="stack">
			<span>{tx.assistant_step_key}</span>
			<div class="row">
				<label class="check"><input type="radio" bind:group={access} value="full" /> {tx.assistant_full}</label>
				<label class="check"><input type="radio" bind:group={access} value="read" /> {tx.assistant_read}</label>
				<button class="small primary" onclick={make} disabled={busy}>{key ? tx.assistant_new_key : tx.assistant_make_key}</button>
			</div>
		</li>
		<li class="stack">
			<span>{tx.assistant_step_config}</span>
			<pre class="config" aria-label={tx.assistant_config}>{config}</pre>
			<div class="row"><button class="small" onclick={copy} disabled={!key}>{copied ? tx.copied_check : tx.copy_cap}</button>{#if !key}<span class="muted small">{tx.assistant_make_first}</span>{/if}</div>
		</li>
		<li>{tx.assistant_step_restart}</li>
	</ol>
	{#if error}<p class="notice error small">{error}</p>{/if}
</div>

<style>
	.connected {
		background: var(--ok-bg);
	}
	.steps {
		margin: 0;
		padding-left: 1.2rem;
		display: grid;
		gap: 0.6rem;
	}
	.config {
		margin: 0;
		padding: 0.6rem;
		max-width: 100%;
		overflow-x: auto;
		background: var(--surface-2);
		border: 1px solid var(--border);
		border-radius: 6px;
		font-size: 0.8rem;
		white-space: pre;
	}
	.check {
		display: inline-flex;
		gap: 0.3rem;
		align-items: center;
	}
</style>
