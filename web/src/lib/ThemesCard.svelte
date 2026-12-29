<script lang="ts">
	// Settings > Appearance: colour themes of your own, beside the built-in ones, for anyone
	// signed in to pick in the top bar. One starts as a copy of any theme; each of its
	// colours set with the browser's colour picker, as hex, or as red, green and blue. The
	// page shows it as it's edited; a pair hard to read (text on its background) is said.
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, del, post, put } from './api.ts';
	import { ask } from './dialogs.svelte.ts';
	import { colorsOf, contrast, custom, customId, hexOf, loadThemes, themeBlock, TOKENS, type Theme, type Token } from './customThemes.svelte.ts';
	import { allThemes, applyTheme, currentTheme } from './themes.ts';

	type Draft = { id: string | null; name: string; scheme: 'dark' | 'light'; colors: Record<Token, string> };
	let editing = $state<Draft | null>(null);
	let from = $state('dark'); // what a new one starts as
	let error = $state('');
	let busy = $state(false);
	let message = $state('');

	$effect(() => {
		void loadThemes();
	});

	const LABEL: Record<Token, string> = $derived({
		bg: tx.tok_bg,
		surface: tx.tok_surface,
		'surface-2': tx.tok_surface_2,
		border: tx.tok_border,
		text: tx.tok_text,
		muted: tx.tok_muted,
		accent: tx.tok_accent,
		'accent-text': tx.tok_accent_text,
		ok: tx.tok_ok,
		warn: tx.tok_warn,
		error: tx.tok_error,
		ready: tx.tok_ready,
		'ok-bg': tx.tok_ok_bg,
		'warn-bg': tx.tok_warn_bg,
		'error-bg': tx.tok_error_bg,
		'ready-bg': tx.tok_ready_bg,
		'info-bg': tx.tok_info_bg
	});

	// ---- the page as it's edited ------------------------------------------------------------
	const PREVIEW = 'custom-preview';
	let before = '';
	function preview(d: Draft | null) {
		let el = document.getElementById('fetchbox-theme-preview');
		if (!d) {
			el?.remove();
			if (before) document.documentElement.setAttribute('data-theme', before);
			before = '';
			return;
		}
		if (!before) before = document.documentElement.getAttribute('data-theme') || currentTheme();
		if (!el) {
			el = document.createElement('style');
			el.id = 'fetchbox-theme-preview';
			document.head.append(el);
		}
		el.textContent = themeBlock(`:root[data-theme='${PREVIEW}']`, d.scheme, d.colors);
		document.documentElement.setAttribute('data-theme', PREVIEW);
	}
	$effect(() => {
		const d = editing;
		if (d) preview({ ...d, colors: { ...d.colors } });
	});
	$effect(() => () => preview(null)); // (leaving Settings while editing: the page as it was)

	function start(t: Theme | null) {
		error = '';
		message = '';
		if (t) {
			editing = { id: t.id, name: t.name, scheme: t.scheme, colors: { ...(t.colors as Record<Token, string>) } };
			return;
		}
		const base = allThemes().find((x) => x.id === from) ?? allThemes()[0];
		// (one of yours: its colours as saved; a built-in's: as the page has them)
		const mine = custom.list.find((x) => customId(x.id) === base.id);
		const got = mine ? { colors: { ...(mine.colors as Record<Token, string>) }, scheme: mine.scheme } : colorsOf(base.id);
		editing = { id: null, name: freeName(tx.theme_copy_of(base.name)), scheme: got.scheme, colors: got.colors };
	}
	// a name no theme has (however written): "Nord copy", "Nord copy 2"
	const key = (s: string) => s.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
	function freeName(name: string): string {
		const taken = new Set([...allThemes().map((t) => key(t.name)), 'dark', 'light']);
		if (!taken.has(key(name))) return name;
		let n = 2;
		while (taken.has(key(`${name} ${n}`))) n++;
		return `${name} ${n}`;
	}
	function cancel() {
		editing = null;
		preview(null);
	}
	async function save(e: SubmitEvent) {
		e.preventDefault();
		const d = editing;
		if (!d) return;
		busy = true;
		error = '';
		try {
			const body = { name: d.name, scheme: d.scheme, colors: d.colors };
			const saved = d.id ? await put<Theme>(`/themes/${d.id}`, body) : await post<Theme>('/themes', body);
			await loadThemes();
			editing = null;
			preview(null);
			// a theme just made or changed: in use here, as it was being looked at
			applyTheme(customId(saved.id));
			message = tx.theme_saved(saved.name);
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			busy = false;
		}
	}
	async function remove(t: Theme) {
		if (!(await ask(tx.delete_theme_confirm(t.name), tx.delete, true))) return;
		try {
			await del(`/themes/${t.id}`);
			await loadThemes();
			// (the one in use here: back to Dark)
			if (document.documentElement.getAttribute('data-theme') === customId(t.id)) applyTheme('dark');
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		}
	}

	// ---- one colour, three ways -------------------------------------------------------------
	const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
	function setHex(t: Token, v: string) {
		const h = hexOf(v.startsWith('#') ? v : `#${v}`);
		if (h && editing) editing.colors[t] = h;
	}
	function setPart(t: Token, i: number, v: string) {
		if (!editing) return;
		const n = Math.max(0, Math.min(255, Math.round(Number(v))));
		if (!Number.isFinite(n)) return;
		const parts = rgb(editing.colors[t]);
		parts[i] = n;
		editing.colors[t] = `#${parts.map((x) => x.toString(16).padStart(2, '0')).join('')}`;
	}
	// Enter in a colour's box: that colour, not the whole theme saved
	function enter(e: KeyboardEvent, apply: () => void) {
		if (e.key !== 'Enter') return;
		e.preventDefault();
		apply();
	}
	// pairs that must read well (WCAG AA: 4.5 for text, 3 for large or non-text)
	const PAIRS: [Token, Token, number][] = [
		['text', 'bg', 4.5],
		['text', 'surface', 4.5],
		['muted', 'surface', 3],
		['accent-text', 'accent', 4.5],
		['accent', 'bg', 3]
	];
	const hard = $derived(editing ? PAIRS.filter(([a, b, min]) => contrast(editing!.colors[a], editing!.colors[b]) < min) : []);
</script>

<div class="card stack">
	<p class="muted small">{tx.themes_intro}</p>
	{#if custom.list.length}
		<ul class="themes">
			{#each custom.list as t (t.id)}
				<li>
					<span class="swatch" aria-hidden="true">{#each [t.colors.bg, t.colors.accent, t.colors.text] as c, i (i)}<span style="background: {c}"></span>{/each}</span>
					<span class="name">{t.name}</span>
					<span class="muted small">{t.scheme === 'light' ? tx.theme_light : tx.theme_dark}</span>
					<span class="acts">
						<button type="button" class="small" onclick={() => start(t)} disabled={!!editing}>{tx.edit}</button>
						<button type="button" class="small danger" onclick={() => remove(t)} disabled={!!editing}>{tx.delete}</button>
					</span>
				</li>
			{/each}
		</ul>
	{/if}
	{#if message}<p class="notice ok small">{message}</p>{/if}
	{#if !editing}
		<div class="row new">
			<label class="field inline">
				{tx.start_from}
				<select bind:value={from}>
					{#each allThemes() as t (t.id)}<option value={t.id}>{t.name}</option>{/each}
				</select>
			</label>
			<button type="button" class="primary" onclick={() => start(null)}>{tx.new_theme}</button>
		</div>
	{:else}
		<form class="stack editor" onsubmit={save} aria-label={editing.id ? tx.edit_theme(editing.name) : tx.new_theme}>
			<div class="row">
				<label class="field grow">
					{tx.name}
					<input bind:value={editing.name} maxlength="40" required spellcheck="false" />
				</label>
				<fieldset class="scheme">
					<legend class="small">{tx.theme_kind}</legend>
					<label class="inline check"><input type="radio" bind:group={editing.scheme} value="dark" /> {tx.theme_dark}</label>
					<label class="inline check"><input type="radio" bind:group={editing.scheme} value="light" /> {tx.theme_light}</label>
				</fieldset>
			</div>
			<p class="muted small">{tx.theme_preview_note}</p>
			<!-- (no × to empty a colour's boxes: each always has one) -->
			<div class="colors" data-noclear>
				{#each TOKENS as t (t)}
					{@const [r, g, b] = rgb(editing.colors[t])}
					<div class="color" role="group" aria-label={LABEL[t]}>
						<span class="label">{LABEL[t]}</span>
						<input type="color" value={editing.colors[t]} oninput={(e) => setHex(t, e.currentTarget.value)} aria-label={tx.colour_picker_for(LABEL[t])} />
						<input class="hex" value={editing.colors[t]} onchange={(e) => setHex(t, e.currentTarget.value)} onkeydown={(e) => enter(e, () => setHex(t, e.currentTarget.value))} maxlength="7" spellcheck="false" aria-label={tx.hex_for(LABEL[t])} />
						<span class="rgb">
							<input type="number" min="0" max="255" value={r} onchange={(e) => setPart(t, 0, e.currentTarget.value)} onkeydown={(e) => enter(e, () => setPart(t, 0, e.currentTarget.value))} aria-label={tx.red_for(LABEL[t])} />
							<input type="number" min="0" max="255" value={g} onchange={(e) => setPart(t, 1, e.currentTarget.value)} onkeydown={(e) => enter(e, () => setPart(t, 1, e.currentTarget.value))} aria-label={tx.green_for(LABEL[t])} />
							<input type="number" min="0" max="255" value={b} onchange={(e) => setPart(t, 2, e.currentTarget.value)} onkeydown={(e) => enter(e, () => setPart(t, 2, e.currentTarget.value))} aria-label={tx.blue_for(LABEL[t])} />
						</span>
					</div>
				{/each}
			</div>
			{#if hard.length}
				<p class="notice warn small">{tx.hard_to_read(hard.map(([a, b]) => tx.on_(LABEL[a], LABEL[b])).join('; '))}</p>
			{/if}
			{#if error}<p class="notice error small">{error}</p>{/if}
			<div class="row end">
				<button type="button" onclick={cancel}>{tx.cancel}</button>
				<button class="primary" disabled={busy || !editing.name.trim()}>{busy ? tx.saving_word : tx.save}</button>
			</div>
		</form>
	{/if}
	{#if error && !editing}<p class="notice error small">{error}</p>{/if}
</div>

<style>
	.themes {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.4rem;
	}
	.themes li {
		display: flex;
		align-items: center;
		gap: 0.6rem;
		flex-wrap: wrap;
	}
	.name {
		font-weight: 600;
		overflow-wrap: anywhere;
		min-width: 0;
	}
	.acts {
		margin-left: auto;
		display: flex;
		gap: 0.4rem;
	}
	.swatch {
		display: inline-flex;
		border: 1px solid var(--border);
		border-radius: 4px;
		overflow: hidden;
	}
	.swatch span {
		width: 0.8rem;
		height: 1.1rem;
	}
	.new {
		align-items: end;
		flex-wrap: wrap;
		gap: 0.6rem;
	}
	.scheme {
		border: 0;
		padding: 0;
		margin: 0;
		display: flex;
		gap: 0.8rem;
		align-items: center;
		flex-wrap: wrap;
	}
	.colors {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(100%, 21rem), 1fr));
		gap: 0.5rem 1rem;
	}
	.color {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto auto auto;
		align-items: center;
		gap: 0.4rem;
	}
	.label {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.color input[type='color'] {
		width: 2.2rem;
		height: 2rem;
		padding: 0.1rem;
	}
	.hex {
		width: 5.6rem;
		font-family: ui-monospace, monospace;
	}
	.rgb {
		display: inline-flex;
		gap: 0.2rem;
	}
	.rgb input {
		width: 3.4rem;
	}
	@media (max-width: 30rem) {
		/* a phone: its name, then the picker and hex, then red, green and blue */
		.color {
			grid-template-columns: auto minmax(0, 1fr);
		}
		.label,
		.rgb {
			grid-column: 1 / -1;
		}
		.hex {
			width: 100%;
		}
		.rgb input {
			flex: 1;
			width: auto;
			min-width: 0;
		}
	}
</style>
