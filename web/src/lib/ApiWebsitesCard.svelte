<script lang="ts">
	// Web pages on other websites using the API from a browser (CORS): none (as before),
	// any website (an API key is still needed), or only those listed. Never with the
	// browser's sign-in to Fetchbox: a page elsewhere can't act as whoever's signed in here.
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, get, patch } from '#lib/api.ts';

	type Mode = 'none' | 'any' | 'listed';
	let mode = $state<Mode>('none');
	let list = $state('');
	let busy = $state(false);
	let error = $state('');
	let saved = $state('');

	async function load() {
		const cfg = await get<{ config: { network?: { api_websites?: Mode; api_website_list?: string[] } } }>('/system/config');
		mode = cfg.config.network?.api_websites ?? 'none';
		list = (cfg.config.network?.api_website_list ?? []).join('\n');
	}
	$effect(() => {
		load().catch(() => {});
	});

	async function save(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		error = saved = '';
		try {
			const sites = list.split(/[\s,]+/).filter(Boolean);
			await patch('/system/config', { network: { api_websites: mode, api_website_list: sites } });
			await load();
			saved = tx.saved_dot;
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			busy = false;
		}
	}
</script>

<form class="card stack" onsubmit={save}>
	<h3>{tx.api_websites_title}</h3>
	<p class="small muted">{tx.api_websites_about}</p>
	<fieldset class="modes">
		<legend class="sr">{tx.api_websites_title}</legend>
		<label class="choice"><input type="radio" name="api-websites" value="none" bind:group={mode} /> <span><strong>{tx.api_websites_none}</strong><span class="small muted">{tx.api_websites_none_detail}</span></span></label>
		<label class="choice"><input type="radio" name="api-websites" value="any" bind:group={mode} /> <span><strong>{tx.api_websites_any}</strong><span class="small muted">{tx.api_websites_any_detail}</span></span></label>
		<label class="choice"><input type="radio" name="api-websites" value="listed" bind:group={mode} /> <span><strong>{tx.api_websites_listed}</strong><span class="small muted">{tx.api_websites_listed_detail}</span></span></label>
	</fieldset>
	{#if mode === 'listed'}
		<label class="field">
			{tx.api_websites_list_label}
			<textarea rows="3" bind:value={list} placeholder="http://example.com:5874" spellcheck="false" autocapitalize="off"></textarea>
			<span class="small muted">{tx.api_websites_list_hint}</span>
		</label>
	{/if}
	{#if error}<p class="notice error">{error}</p>{/if}
	<div class="row">
		<button class="primary" disabled={busy}>{tx.save}</button>
		{#if saved}<span class="small muted" role="status">{saved}</span>{/if}
	</div>
</form>

<style>
	h3 {
		margin: 0;
	}
	.modes {
		border: 0;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.55rem;
	}
	.choice {
		display: flex;
		align-items: flex-start;
		gap: 0.55rem;
		cursor: pointer;
	}
	.choice input {
		margin-top: 0.2rem;
		flex: none;
	}
	.choice > span {
		display: grid;
		gap: 0.1rem;
		min-width: 0;
	}
	.sr {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip-path: inset(50%);
	}
	textarea {
		font-family: var(--mono, monospace);
	}
</style>
