<script lang="ts" module>
	export type Scoring = {
		preset: string;
		groups: Record<string, boolean>;
		scores: Record<string, number>;
		custom: Record<string, unknown>[];
		min_score: number | null;
		upgrade_until: boolean;
		until_score: number | null;
	};
	export const NO_SCORING = (): Scoring => ({ preset: '', groups: {}, scores: {}, custom: [], min_score: null, upgrade_until: false, until_score: null });
</script>

<script lang="ts">
	// Download rules > Release scoring (movies, TV): TRaSH Guides' formats and scores, as
	// Sonarr's and Radarr's. A preset (one of TRaSH's quality profiles) with its extras
	// switched on or off; scores of your own and formats pasted as JSON under Scores; a
	// release name tried against it all. Off: releases are chosen as before.
	import { ApiError, get, post, type S } from './api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';

	let { kind, scoring = $bindable(), onsave, busy = false, upgrades = 'auto' }: { kind: 'movie' | 'series'; scoring: Scoring; onsave: () => void; busy?: boolean; upgrades?: 'off' | 'ask' | 'auto' } = $props();

	let guides = $state<S['GuidesOut'] | null>(null);
	let error = $state('');
	$effect(() => {
		const k = kind;
		guides = null;
		get<S['GuidesOut']>(`/release-scoring/${k}`)
			.then((g) => k === kind && (guides = g))
			.catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
	});
	const preset = $derived(guides?.presets.find((p) => p.id === scoring.preset) ?? null);
	const standard = $derived(guides?.presets.filter((p) => p.standard) ?? []);
	const more = $derived(guides?.presets.filter((p) => !p.standard) ?? []);
	// the preset's extras (TRaSH's groups for it), and any other one switched on
	const groups = $derived((guides?.groups ?? []).filter((g) => g.presets.includes(scoring.preset) || scoring.groups[g.id]));
	const groupOn = (g: S['ScoringGroupOut']) => scoring.groups[g.id] ?? (g.default && g.presets.includes(scoring.preset));
	function setGroup(g: S['ScoringGroupOut'], on: boolean) {
		const def = g.default && g.presets.includes(scoring.preset);
		const next = { ...scoring.groups };
		if (on === def) delete next[g.id];
		else next[g.id] = on;
		scoring.groups = next;
	}
	function choose(id: string) {
		// another preset: its own extras and scores (yours from before were for the last one)
		scoring.preset = id;
		scoring.groups = {};
		scoring.scores = Object.fromEntries(Object.entries(scoring.scores).filter(([k]) => k.startsWith('custom:')));
		scoring.min_score = null;
		scoring.until_score = null;
	}
	// "Quality Profile that covers:\n- WEBDL: 1080p" -> "Quality Profile that covers: WEBDL: 1080p"
	const about = (t: string) => {
		const lines = t.split('\n').map((l) => l.trim()).filter(Boolean);
		const head = (lines.find((l) => !l.startsWith('-')) ?? '').replace(/:$/, '');
		const items = lines.filter((l) => l.startsWith('-')).map((l) => l.replace(/^-\s*/, ''));
		return (items.length ? `${head}: ${items.join(' · ')}` : lines.join(' ')).slice(0, 300);
	};
	// the extras under their sections, TRaSH's most useful first
	const ORDER = ['Required', 'Unwanted', 'Release Groups', 'Streaming Services', 'HDR Formats', 'Audio', 'Optional'];
	const sections = $derived.by(() => {
		const by = new Map<string, S['ScoringGroupOut'][]>();
		for (const g of groups) by.set(g.section, [...(by.get(g.section) ?? []), g]);
		const rank = (s: string) => (ORDER.indexOf(s) < 0 ? ORDER.length : ORDER.indexOf(s));
		return [...by.entries()].sort((a, b) => rank(a[0]) - rank(b[0]));
	});

	// what it all scores, worked out by the server (before it's saved)
	let resolved = $state<S['ResolvedOut'] | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		const k = kind;
		const body = $state.snapshot(scoring);
		clearTimeout(timer);
		timer = setTimeout(async () => {
			try {
				resolved = await post<S['ResolvedOut']>(`/release-scoring/${k}/resolve`, body);
			} catch {
				resolved = null;
			}
		}, 250);
	});
	const on = $derived(!!(scoring.preset || scoring.custom.length || Object.keys(scoring.scores).length));
	function setScore(key: string, v: string) {
		const n = Number.parseInt(v, 10);
		if (Number.isNaN(n)) return;
		scoring.scores = { ...scoring.scores, [key]: n };
	}
	const resetScores = () => (scoring.scores = Object.fromEntries(Object.entries(scoring.scores).filter(([k]) => k.startsWith('custom:'))));
	// a format the preset hasn't: at TRaSH's score
	const addable = $derived((guides?.formats ?? []).filter((f) => !resolved?.formats.some((x) => x.key === f.id)));
	function addFormat(id: string) {
		const f = guides?.formats.find((x) => x.id === id);
		if (f) scoring.scores = { ...scoring.scores, [f.id]: f.score };
	}
	// a format pasted as JSON (Radarr's, Sonarr's or TRaSH's)
	let pasted = $state('');
	let pasteNote = $state('');
	async function paste() {
		pasteNote = '';
		let raw: Record<string, unknown>;
		try {
			raw = JSON.parse(pasted);
		} catch {
			pasteNote = tx.scoring_not_json;
			return;
		}
		try {
			const r = await post<S['PasteOut']>(`/release-scoring/${kind}/paste`, { format: raw });
			if (!r.supported) {
				pasteNote = tx.scoring_cant_read(r.name, r.problem);
				return;
			}
			scoring.custom = [...scoring.custom, raw];
			pasted = '';
			pasteNote = tx.scoring_added(r.name);
		} catch (e) {
			pasteNote = e instanceof ApiError ? e.message : String(e);
		}
	}
	function removeCustom(key: string) {
		const n = Number(key.slice('custom:'.length));
		scoring.custom = scoring.custom.filter((_, i) => i !== n);
		// (the later ones move up: their own scores with them)
		const next: Record<string, number> = {};
		for (const [k, v] of Object.entries(scoring.scores)) {
			if (!k.startsWith('custom:')) next[k] = v;
			else {
				const i = Number(k.slice('custom:'.length));
				if (i < n) next[k] = v;
				else if (i > n) next[`custom:${i - 1}`] = v;
			}
		}
		scoring.scores = next;
	}

	// a release name tried against it (and the type's Prefer words), as a title would score it
	let trial = $state('');
	let tried = $state<S['TryOut'][]>([]);
	let tryTimer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		const t = trial.trim();
		const k = kind;
		const body = $state.snapshot(scoring);
		clearTimeout(tryTimer);
		if (!t) {
			tried = [];
			return;
		}
		tryTimer = setTimeout(async () => {
			try {
				tried = await post<S['TryOut'][]>(`/release-scoring/${k}/try`, { scoring: body, titles: [t] });
			} catch {
				tried = [];
			}
		}, 350);
	});

	let updating = $state(false);
	async function update() {
		updating = true;
		error = '';
		try {
			await post<S['GuidesOut']>('/release-scoring/update', {});
			guides = await get<S['GuidesOut']>(`/release-scoring/${kind}`);
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			updating = false;
		}
	}
	const fmt = (n: number) => (n > 0 ? `+${n}` : `${n}`);
</script>

<div class="card stack scoring">
	<h3>{tx.scoring_title}</h3>
	<p class="muted small">{tx.scoring_hint}</p>
	{#if error}<p class="notice error small">{error}</p>{/if}
	<label class="field"
		><span>{tx.scoring_preset}</span>
		<select value={scoring.preset} onchange={(e) => choose(e.currentTarget.value)} disabled={!guides}>
			<option value="">{tx.scoring_off}</option>
			{#if standard.length}<optgroup label={tx.scoring_recommended}>{#each standard as p (p.id)}<option value={p.id}>{p.name}</option>{/each}</optgroup>{/if}
			{#if more.length}<optgroup label={tx.scoring_more}>{#each more as p (p.id)}<option value={p.id}>{p.name}</option>{/each}</optgroup>{/if}
		</select></label
	>
	{#if preset}<p class="muted small about">{about(preset.description)}</p>{/if}

	{#if on}
		{#if groups.length}
			<fieldset class="extras">
				<legend>{tx.scoring_extras}</legend>
				{#each sections as [section, list] (section)}
					<div class="section">
						{#if section}<span class="sname muted small">{section}</span>{/if}
						<div class="checks">
							{#each list as g (g.id)}
								<label class="check extra" title={about(g.description)}
									><input type="checkbox" checked={groupOn(g)} onchange={(e) => setGroup(g, e.currentTarget.checked)} />
									{g.name}</label
								>
							{/each}
						</div>
					</div>
				{/each}
			</fieldset>
		{/if}
		<div class="limits">
			<label class="field"
				><span>{tx.scoring_min}</span>
				<input type="number" class="score" value={scoring.min_score ?? ''} placeholder={String(preset?.min_score ?? 0)} oninput={(e) => (scoring.min_score = e.currentTarget.value === '' ? null : Number(e.currentTarget.value))} /></label
			>
			{#if upgrades === 'off'}
				<label class="check muted" title={tx.scoring_upgrade_needs_upgrades}
					><input type="checkbox" checked={false} disabled />
					{tx.scoring_upgrade}</label
				>
			{:else}
				<label class="check"
					><input type="checkbox" bind:checked={scoring.upgrade_until} />
					{tx.scoring_upgrade}</label
				>
			{/if}
			{#if scoring.upgrade_until && upgrades !== 'off'}
				<label class="field"
					><span>{tx.scoring_until}</span>
					<input type="number" class="score" value={scoring.until_score ?? ''} placeholder={String(preset?.until_score ?? '')} oninput={(e) => (scoring.until_score = e.currentTarget.value === '' ? null : Number(e.currentTarget.value))} /></label
				>
			{/if}
			{#if !scoring.upgrade_until || upgrades === 'off'}<p class="muted small hint">{tx.scoring_upgrade_off_hint}</p>{/if}
		</div>

		<details>
			<summary>{tx.scoring_scores(resolved?.formats.length ?? 0)}</summary>
			<p class="muted small">{tx.scoring_scores_hint}</p>
			{#if resolved?.unread.length}<p class="notice error small">{resolved.unread.join(' · ')}</p>{/if}
			<div class="formats" role="table" aria-label={tx.scoring_scores(resolved?.formats.length ?? 0)}>
				{#each resolved?.formats ?? [] as f (f.key)}
					<div class="frow" role="row">
						<span class="fname" role="cell">{f.name}{#if f.origin === 'pasted'}<span class="badge">{tx.scoring_pasted}</span>{:else if f.origin === 'yours'}<span class="badge">{tx.scoring_yours}</span>{/if}</span>
						<input role="cell" class="score" type="number" value={f.score} aria-label={tx.scoring_score_of(f.name)} onchange={(e) => setScore(f.key, e.currentTarget.value)} />
						{#if f.origin === 'pasted'}<button type="button" class="small x" aria-label={tx.remove} onclick={() => removeCustom(f.key)}>✕</button>{:else}<span></span>{/if}
					</div>
				{/each}
			</div>
			<div class="row wrap">
				<select onchange={(e) => (addFormat(e.currentTarget.value), (e.currentTarget.value = ''))} aria-label={tx.scoring_add}>
					<option value="">{tx.scoring_add}</option>
					{#each addable as f (f.id)}<option value={f.id}>{f.name} ({fmt(f.score)})</option>{/each}
				</select>
				{#if Object.keys(scoring.scores).some((k) => !k.startsWith('custom:'))}<button type="button" class="link" onclick={resetScores}>{tx.scoring_reset}</button>{/if}
			</div>
			<label class="field"
				><span>{tx.scoring_paste}</span>
				<textarea rows="4" class="mono" bind:value={pasted} placeholder={'{ "name": "…", "specifications": [ … ] }'}></textarea></label
			>
			<div class="row wrap">
				<button type="button" class="small" onclick={paste} disabled={!pasted.trim()}>{tx.scoring_paste_add}</button>
				{#if pasteNote}<span class="muted small">{pasteNote}</span>{/if}
			</div>
		</details>
	{/if}

	<div class="preview stack">
		<div class="row"><strong>{tx.try_them}</strong><input class="grow" placeholder={tx.scoring_try_placeholder} bind:value={trial} /></div>
		{#each tried as r (r.title)}
			<div class="small line">
				{#if r.taken}<span class="badge ok">{fmt(r.score)}</span>{:else}<span class="badge warn">{r.allowed ? fmt(r.score) : tx.scoring_not_on_list}</span>{/if}
				<span class="mono">{r.title}</span>
				<span class="muted">{[r.quality, r.matched.map((m) => `${m.name} ${fmt(m.score)}`).join(', '), r.allowed && !r.taken ? tx.scoring_not_taken : ''].filter(Boolean).join(' · ')}</span>
			</div>
		{/each}
	</div>

	<div class="row wrap foot">
		<button class="primary narrow" onclick={onsave} disabled={busy}>{tx.save}</button>
		{#if guides}<span class="muted small">{tx.scoring_from(guides.updated)} <button type="button" class="link small" onclick={update} disabled={updating}>{updating ? tx.reading_ellipsis : tx.scoring_update}</button></span>{/if}
	</div>
</div>

<style>
	/* as Download rules' other cards: the same gap above and below, headings and fields */
	.scoring {
		margin: 0.75rem 0;
	}
	h3 {
		margin: 0;
		font-size: 1rem;
	}
	.card p {
		margin: 0;
	}
	.field {
		display: grid;
		gap: 0.25rem;
		max-width: 32rem;
	}
	.narrow {
		justify-self: start;
	}
	.about {
		margin-top: -0.35rem;
	}
	details {
		border-top: 1px solid var(--border);
		padding-top: 0.75rem;
	}
	details {
		min-width: 0;
	}
	details[open] {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 0.6rem;
	}
	/* (a list's widest option, a long format name, mustn't widen the card on a phone) */
	details select,
	details textarea {
		max-width: 100%;
		min-width: 0;
	}
	summary {
		cursor: pointer;
		font-weight: 600;
		font-size: 0.92rem;
	}
	.preview {
		border-top: 1px solid var(--border);
		padding-top: 0.75rem;
	}
	.preview .row {
		align-items: center;
		gap: 0.6rem;
	}
	.preview input {
		min-width: 0;
	}
	.extras {
		border: 1px solid var(--border);
		border-radius: var(--radius);
		padding: 0.6rem 0.85rem 0.75rem;
		display: grid;
		gap: 0.45rem;
		min-width: 0;
	}
	.extras legend {
		padding: 0 0.3rem;
		font-weight: 600;
		font-size: 0.9rem;
	}
	.section {
		display: grid;
		gap: 0.25rem;
	}
	.sname {
		text-transform: uppercase;
		letter-spacing: 0.04em;
		font-size: 0.72rem;
	}
	.checks {
		display: flex;
		flex-wrap: wrap;
		gap: 0.3rem 1.1rem;
	}
	.extra {
		align-items: baseline;
	}
	.limits {
		display: grid;
		gap: 0.55rem;
	}
	.limits .hint {
		margin-top: -0.25rem;
	}
	.score {
		width: 7rem;
		max-width: 100%;
	}
	.formats {
		display: grid;
		gap: 0.3rem;
		margin: 0.5rem 0 0.75rem;
		max-height: 24rem;
		overflow: auto;
	}
	.frow {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 7rem 2rem;
		gap: 0.5rem;
		align-items: center;
	}
	.fname {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.badge {
		margin-left: 0.4rem;
	}
	.row.wrap {
		flex-wrap: wrap;
	}
	.line {
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem;
		align-items: baseline;
		min-width: 0;
	}
	.line .mono {
		overflow-wrap: anywhere;
		min-width: 0;
	}
	.foot {
		align-items: center;
		gap: 0.75rem;
		border-top: 1px solid var(--border);
		padding-top: 0.75rem;
	}
	textarea.mono {
		font-size: 0.8rem;
	}
</style>
