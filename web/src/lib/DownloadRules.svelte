<script lang="ts">
	import { localKind } from '#lib/i18n/serverText.ts';
	import { server } from '#lib/serverWatch.svelte.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ApiError, del, get, patch, post, type S } from './api.ts';
	import { ask } from '#lib/dialogs.svelte.ts';
	import { defaultProfileId } from '#lib/kinds.ts';
	import SizeSlider, { type Sizes } from '#lib/SizeSlider.svelte';
	import ReleaseScoring, { NO_SCORING, type Scoring } from '#lib/ReleaseScoring.svelte';

	// Settings > Download rules: what gets downloaded, per media type and for everything.
	// Each type's own quality profiles (sizes in its own terms: per movie, per episode, per
	// album, per item), release-name words, and the defaults a new title gets. A title's own
	// choices still win.
	type Profile = S['ProfileOut'];
	type Quality = S['QualityOut'];
	type Pattern = { pattern: string; score: number; name?: string | null };
	type KindRules = {
		default_profile_id: string | null;
		never: string[];
		must: string[];
		prefer: string[];
		patterns: Pattern[];
		series_mode: string;
		minimum_availability: string;
		album_kinds: string[];
		search_on_add: boolean;
		choose_by?: string[]; // between copies that pass, what matters most first
		qualities?: string[];
		cutoff?: string | null;
		sizes?: Record<string, Sizes>; // a plugin type's, MB per item
		scoring?: Scoring; // movies and TV: release scoring (TRaSH Guides)
	};
	type Rules = { never: string[]; prefer_protocol: string; choose_by?: string[] | null; movie: KindRules; series: KindRules; music: KindRules; kinds: Record<string, KindRules> };
	type Search = { min_seeders: number; live_seeders: boolean; season_pack_share: number; automatic: boolean; missing_every_hours: number; upgrades: 'off' | 'ask' | 'auto'; upgrade_every_hours: number };
	type Kind = 'movie' | 'series' | 'music';

	// a plugin's media types (Comics): each gets a tab, from what the plugin declares
	let kinds = $state<S['MediaKindOut'][]>([]);
	$effect(() => {
		get<S['MediaKindOut'][]>('/plugins/kinds').then((k) => (kinds = k.map(localKind))).catch(() => {});
	});
	const TABS = $derived<[string, string][]>([
		['everything', tx.tab_all_types],
		['movie', tx.tab_movies], ['series', tx.tab_tv], ['music', tx.tab_music],
		...kinds.map((k) => [k.id, k.plural] as [string, string])
	]);
	let tab = $state('everything'); // (first: what applies to every type)
	// a type's tab: its name, to say its settings are for it only
	const tabName = $derived(TABS.find(([k]) => k === tab)?.[1] ?? '');
	// a link to one type's tab (Find a setting: /settings/rules#movie)
	$effect(() => {
		const pick = () => {
			const h = location.hash.slice(1);
			if (['everything', 'movie', 'series', 'music'].includes(h)) tab = h;
		};
		pick();
		addEventListener('hashchange', pick);
		return () => removeEventListener('hashchange', pick);
	});
	let rules = $state<Rules | null>(null);
	let search = $state<Search | null>(null);
	let profiles = $state<Profile[]>([]);
	let qualities = $state<Quality[]>([]);
	let kindsAll = $state<S['QualityKindOut'][]>([]); // what a list can hold, by family
	let titles = $state<{ kind: string; profile_id: string }[]>([]);
	let busy = $state('');
	let error = $state('');
	let message = $state('');
	const pluginKind = $derived(kinds.find((k) => k.id === tab) ?? null);
	// a plugin type's rules (made when first edited)
	$effect(() => {
		if (rules && pluginKind && !rules.kinds[pluginKind.id])
			rules.kinds[pluginKind.id] = { default_profile_id: null, never: [], must: [], prefer: [], patterns: [], series_mode: 'all', minimum_availability: 'released', album_kinds: ['album'], search_on_add: true, qualities: [], cutoff: null, sizes: {} };
	});
	const pk = $derived(rules && pluginKind ? (rules.kinds[pluginKind.id] ?? null) : null);
	const pluginItem = $derived(pluginKind?.levels[pluginKind.levels.length - 1] ?? 'item'); // "issue"

	async function load() {
		try {
			const [c, p, q, t, k] = await Promise.all([
				get<S['ConfigOut']>('/system/config'),
				get<Profile[]>('/quality-profiles'),
				get<Quality[]>('/qualities'),
				get<S['TitlePage']>('/titles', { limit: 500 }),
				get<S['QualityKindOut'][]>('/quality-kinds').catch(() => [] as S['QualityKindOut'][])
			]);
			kindsAll = k;
			rules = structuredClone(c.config.rules) as Rules;
			for (const k of ['movie', 'series'] as const) rules[k].scoring ??= NO_SCORING(); // (an older server's)
			search = structuredClone(c.config.search) as Search;
			profiles = p;
			qualities = q;
			titles = t.items.map((x) => ({ kind: x.kind, profile_id: x.profile_id }));
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
	$effect(() => {
		load();
	});

	async function act(name: string, fn: () => Promise<unknown>, done = '') {
		busy = name;
		error = message = '';
		try {
			await fn();
			message = done;
		} catch (e) {
			error = e instanceof ApiError ? [e.message, ...e.fields.map((f) => f.message)].join(' · ') : String(e);
		} finally {
			busy = '';
		}
	}

	const saveRules = () =>
		act('rules', async () => {
			await patch('/system/config', { rules, search });
			if (search) {
				server.automaticSearch = search.automatic; // (statuses follow at once)
				server.upgrades = search.upgrades;
			}
		}, tx.rules_saved);

	// ---- quality profiles ----------------------------------------------------------------

	const media = $derived(tab === 'music' ? 'music' : 'video');
	const mine = $derived(profiles.filter((p) => p.kind === tab)); // each type has its own
	const kr = $derived(rules && (tab === 'movie' || tab === 'series' || tab === 'music') ? rules[tab as Kind] : null);
	// what a new title gets: the one chosen here, else 1080p (Lossless), as the server picks
	const effectiveDefault = (kind: string) => defaultProfileId(kind, profiles, rules) || null;
	const others = (kind: Kind) => titles.filter((t) => t.kind === kind && t.profile_id !== effectiveDefault(kind)).length;

	// The tiers a profile can have: every tier any profile of this media has, best first
	const rank = (q: string) => qualities.findIndex((x) => x.name === q);
	// The tiers to choose from: the edited profile's own, then other profiles' that don't
	// overlap them (so a grouped tier like "Any"'s "1080p" doesn't sit beside WEB 1080p)
	const catalog = $derived.by(() => {
		const own: { name: string; qualities: string[] }[] = [];
		const rest = mine.flatMap((p) => p.ladder).sort((a, b) => a.qualities.length - b.qualities.length);
		const taken = new Set<string>();
		const out: { name: string; qualities: string[] }[] = [];
		for (const t of [...own, ...rest]) {
			if (out.some((x) => x.name === t.name) || t.qualities.some((q) => taken.has(q))) continue;
			t.qualities.forEach((q) => taken.add(q));
			out.push({ name: t.name, qualities: t.qualities });
		}
		return out.sort((a, b) => Math.max(...b.qualities.map(rank)) - Math.max(...a.qualities.map(rank)));
	});
	// sizes are stored per minute; shown in the type's own terms
	const MINUTES = $derived(tab === 'movie' ? 120 : 45);
	const per = $derived(tab === 'movie' ? tx.per_2h_movie : tab === 'series' ? tx.per_45m_episode : tx.per_45m_album);
	// the axis (GB): from the smallest to the largest anyone would want
	const AXIS = $derived<[number, number]>(tab === 'movie' ? [0.1, 200] : tab === 'series' ? [0.05, 80] : [10, 5000]);
	// music in MB per album (0.1 GB reads worse than 110 MB); video in GB
	const UNIT = $derived(tab === 'music' ? 'MB' : 'GB');
	const PER_UNIT = $derived(tab === 'music' ? 1 : 1024);
	// what releases usually are, GB for a 2-hour movie (TV: x 1.5 per minute) or per album
	const TYPICAL: Record<string, [number, number]> = {
		SDTV: [0.4, 1.5], DVD: [1.4, 4.4], 'WEBDL-480p': [0.6, 2], 'WEBRip-480p': [0.6, 2], 'Bluray-480p': [1, 3], 'Bluray-576p': [1.2, 4],
		'DVD-Remux': [4, 8], 'HDTV-720p': [1, 3], 'WEBDL-720p': [1.5, 4], 'WEBRip-720p': [1.5, 4], 'Bluray-720p': [3, 7],
		'HDTV-1080p': [2, 6], 'WEBDL-1080p': [3, 8], 'WEBRip-1080p': [2.5, 7], 'Bluray-1080p': [6, 15], 'Remux-1080p': [20, 35],
		'HDTV-2160p': [8, 20], 'WEBDL-2160p': [12, 25], 'WEBRip-2160p': [10, 22], 'Bluray-2160p': [30, 60], 'Remux-2160p': [50, 90],
		'MP3-128': [0.04, 0.06], 'MP3-192': [0.06, 0.09], 'MP3-256': [0.08, 0.12], 'MP3-320': [0.1, 0.15], 'MP3-VBR-V0': [0.08, 0.13],
		'MP3-VBR-V2': [0.06, 0.1], AAC: [0.06, 0.12], FLAC: [0.2, 0.45], ALAC: [0.2, 0.45], 'FLAC-24bit': [0.6, 2]
	};
	function typical(q: string): [number, number] | null {
		const t = TYPICAL[q];
		if (!t) return null;
		const k = tab === 'music' ? 1024 : (MINUTES / 120) * (tab === 'series' ? 1.5 : 1);
		return [t[0] * k, t[1] * k];
	}

	// ---- sizes: one per kind of copy, used by every resolution (list) of this type --------
	// Every list of this type gets the same size for a kind, so they're set once, here.
	const shared = $derived.by(() => {
		const rest = mine.flatMap((p) => p.ladder).sort((a, b) => a.qualities.length - b.qualities.length);
		const taken = new Set<string>();
		const out: { name: string; qualities: string[] }[] = [];
		for (const t of rest) {
			if (out.some((x) => x.name === t.name) || t.qualities.some((q) => taken.has(q))) continue;
			t.qualities.forEach((q) => taken.add(q));
			if (t.qualities.includes('Unknown')) continue; // (no size to set)
			out.push({ name: t.name, qualities: t.qualities });
		}
		return out.sort((a, b) => Math.max(...b.qualities.map(rank)) - Math.max(...a.qualities.map(rank)));
	});
	// and a kind put back on a list (Remux) that no list had: its size from its default
	const sized = $derived.by(() => {
		const taken = new Set(shared.flatMap((t) => t.qualities));
		const named = new Set(drafts.flatMap((d) => d.order));
		const more = kindsAll.filter((k) => k.media === media && named.has(k.name) && !shared.some((t) => t.name === k.name) && !k.qualities.some((q) => taken.has(q)));
		return [...shared, ...more.map((k) => ({ name: k.name, qualities: k.qualities }))];
	});
	type Mb = { min: number; preferred: number | null; max: number | null };
	let sharedSizes = $state<Record<string, Mb>>({});
	// each kind's size: from a list that allows it (the default list first), else its default
	$effect(() => {
		const out: Record<string, Mb> = {};
		const order = [...mine].sort((a, b) => Number(b.id === effectiveDefault(tab)) - Number(a.id === effectiveDefault(tab)));
		for (const t of shared) {
			const q = t.qualities[0];
			const from = order.find((p) => p.ladder.some((x) => x.name === t.name)) ?? order[0];
			const s = (from?.sizes as Record<string, S['SizeLimit']> | undefined)?.[q] ?? (from?.default_sizes as Record<string, S['SizeLimit']> | undefined)?.[q];
			if (s) out[t.name] = { min: s.min, preferred: s.preferred ?? null, max: s.max ?? null };
		}
		sharedSizes = out;
	});
	const sharedShown = (tier: string): Sizes => {
		const q = sized.find((t) => t.name === tier)?.qualities[0] ?? '';
		const d = (mine[0]?.default_sizes as Record<string, S['SizeLimit']> | undefined)?.[q];
		const s = sharedSizes[tier] ?? (d ? { min: d.min, preferred: d.preferred ?? null, max: d.max ?? null } : { min: 0, preferred: null, max: null });
		return { min: toGb(s.min) ?? 0, preferred: toGb(s.preferred), max: toGb(s.max) };
	};
	const setShared = (tier: string, v: Sizes) =>
		(sharedSizes = { ...sharedSizes, [tier]: { min: fromGb(v.min) ?? 0, preferred: fromGb(v.preferred), max: fromGb(v.max) } });
	// written to every list of this type, so they all agree
	const saveSizes = () =>
		act('sizes', async () => {
			for (const p of mine) {
				const sizes: Record<string, S['SizeLimit']> = { ...((p.sizes as Record<string, S['SizeLimit']> | undefined) ?? {}) };
				for (const t of sized) for (const q of t.qualities) if (sharedSizes[t.name]) sizes[q] = sharedSizes[t.name];
				await patch(`/quality-profiles/${p.id}`, { sizes }, p.etag);
			}
			await load();
		}, tx.sizes_saved);

	// MB per minute <-> GB for the type's runtime
	const toGb = (mbPerMin: number | null) => (mbPerMin == null ? null : (mbPerMin * MINUTES) / PER_UNIT);
	const fromGb = (gb: number | null) => (gb == null ? null : (gb * PER_UNIT) / MINUTES);

	// ---- each resolution's list: which kinds it takes, best first ---------------------------
	// (▲ ▼ change the order: of the copies found, the highest on the list wins, and it keeps
	// looking until it has the top one. ✕ takes one off: it shows greyed at the bottom, and a
	// tap puts it back)
	type Draft = { id: string; etag: string; name: string; order: string[]; hidden: string[] };
	let drafts = $state<Draft[]>([]);
	// Unknown (a release that doesn't say what it is): Any takes it, at the bottom, not shown
	const UNKNOWN = new Set(['Unknown', 'Unknown-Audio']);
	const isHidden = (t: { qualities: string[] }) => t.qualities.length > 0 && t.qualities.every((q) => UNKNOWN.has(q));
	$effect(() => {
		drafts = mine.map((p) => {
			const best = [...p.ladder].reverse();
			return { id: p.id, etag: p.etag, name: p.name, order: best.filter((t) => !isHidden(t)).map((t) => t.name), hidden: best.filter(isHidden).map((t) => t.name) };
		});
	});
	// each kind as this list has it (Any's grouped "1080p" too), else as the others do, else
	// as Fetchbox knows it (Remux)
	const tierOf = (p: Profile | undefined, n: string) => p?.ladder.find((t) => t.name === n) ?? catalog.find((t) => t.name === n) ?? kindsAll.find((k) => k.name === n && k.media === media);
	// the kinds off a list: the rest of its families' (a resolution's, Any's, music's), those
	// none of whose copies it already takes
	const offList = (d: Draft) => {
		const p = profiles.find((x) => x.id === d.id);
		const fams = new Set(kindsAll.filter((k) => k.media === media && d.order.includes(k.name)).map((k) => k.family));
		const taken = new Set(d.order.flatMap((n) => tierOf(p, n)?.qualities ?? []));
		return kindsAll.filter((k) => k.media === media && fams.has(k.family) && !d.order.includes(k.name) && !k.qualities.some((q) => taken.has(q)));
	};
	const addKind = (d: Draft, name: string) => (d.order = [...d.order, name]); // (at the bottom)
	const dropKind = (d: Draft, name: string) => (d.order = d.order.filter((n) => n !== name));
	function moveTier(d: Draft, name: string, dir: -1 | 1) {
		const i = d.order.indexOf(name);
		const j = i + dir;
		if (i < 0 || j < 0 || j >= d.order.length) return;
		const o = [...d.order];
		[o[i], o[j]] = [o[j], o[i]];
		d.order = o;
	}
	// one Save for the whole section: every resolution's list (its order: it stops once it has
	// the top one) and the sizes, the same for a kind wherever it's listed
	const saveAll = () =>
		act('lists', async () => {
			for (const d of drafts) {
				const p = profiles.find((x) => x.id === d.id)!;
				// worst first: the order reversed, then Unknown (hidden) at the very bottom
				const ladder = [...d.order, ...d.hidden].map((n) => tierOf(p, n)).filter((t): t is { name: string; qualities: string[] } => !!t).reverse();
				if (!d.order.length || ladder.length !== d.order.length + d.hidden.length) throw new Error(tx.choose_one_quality);
				const sizes: Record<string, S['SizeLimit']> = { ...((p.sizes as Record<string, S['SizeLimit']> | undefined) ?? {}) };
				for (const t of sized) for (const q of t.qualities) if (sharedSizes[t.name]) sizes[q] = sharedSizes[t.name];
				// (it stops upgrading at the top one)
				await patch(`/quality-profiles/${d.id}`, { name: d.name, ladder: ladder.map((t) => ({ name: t.name, qualities: t.qualities })), cutoff: d.order[0], sizes }, d.etag);
			}
			await load();
		}, tx.list_saved);
	const hasSize = (n: string) => sized.some((t) => t.name === n);

	// ---- choosing between copies: what matters most first (the server's names) ------------
	const CHOOSE = ['kind', 'prefer', 'seeders', 'indexer', 'size'];
	const chooseLabel = (k: string) =>
		({ kind: tx.choose_kind, prefer: tx.choose_prefer, seeders: tx.choose_seeders, indexer: tx.choose_indexer, size: tx.choose_size })[k] ?? k;
	// Release Pick Priority: one list for every type
	const chosen = $derived(rules ? [...new Set([...(rules.choose_by ?? []), ...CHOOSE])].filter((k) => CHOOSE.includes(k)) : CHOOSE);
	function moveChoice(k: string, dir: -1 | 1) {
		if (!rules) return;
		const o = [...chosen];
		const i = o.indexOf(k);
		const j = i + dir;
		if (j < 0 || j >= o.length) return;
		[o[i], o[j]] = [o[j], o[i]];
		rules.choose_by = o;
	}

	// the ones Fetchbox comes with: no name to edit, nothing to delete; one you made has both
	const BUILT_IN = new Set(['2160p', '1080p', '720p', '480p', 'Any', 'Lossless', 'High-quality lossy', 'Any audio']);
	const isCustom = (d: Draft) => !BUILT_IN.has(profiles.find((p) => p.id === d.id)?.name ?? '');
	// a custom one starts as a copy of the default one
	const newProfile = () =>
		act('new', async () => {
			const from = profiles.find((p) => p.id === effectiveDefault(tab)) ?? mine[0];
			const { id, etag, created_at, updated_at, default_sizes, ...spec } = from as Profile & Record<string, unknown>;
			void id, etag, created_at, updated_at, default_sizes;
			await post<Profile>('/quality-profiles', { ...spec, name: tx.custom_name(from.name) });
			await load();
		}, tx.custom_made);
	const removeProfile = async (d: Draft) => {
		if (!(await ask(tx.custom_delete_confirm(d.name), tx.delete, true))) return;
		await act('delete', async () => {
			await del(`/quality-profiles/${d.id}`, undefined, d.etag);
			await load();
		}, tx.deleted);
	};

	// ---- release names -------------------------------------------------------------------

	const lines = (v: string[]) => v.join('\n');
	const words = (v: string) => v.split(/[\n,]/).map((w) => w.trim()).filter(Boolean);
	let trial = $state('');
	let previewRows = $state<S['RulesPreviewRow'][]>([]);
	let previewTimer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		const kind = tab;
		const draft = $state.snapshot(rules);
		const t = trial.trim();
		if (!draft || kind === 'everything') return;
		clearTimeout(previewTimer);
		previewTimer = setTimeout(async () => {
			try {
				previewRows = await post<S['RulesPreviewRow'][]>('/download-rules/preview', { kind, rules: draft, ...(t ? { titles: [t] } : {}) });
			} catch {
				previewRows = [];
			}
		}, 400);
	});

	const MODES: [string, string][] = $derived([['all', tx.series_mode_all], ['future', tx.series_mode_future], ['first_season', tx.series_mode_first], ['latest_season', tx.series_mode_latest], ['none', tx.series_mode_none]]);
	const WHEN: [string, string][] = $derived([['released', tx.when_released], ['in_cinemas', tx.when_in_cinemas], ['announced', tx.when_announced]]);
	const ALBUMS: [string, string][] = $derived([['album', tx.albums_album], ['ep', tx.albums_ep], ['single', tx.albums_single], ['live', tx.albums_live], ['compilation', tx.albums_compilation], ['other', tx.albums_other]]);
</script>

<div class="tabs" role="tablist">
	{#each TABS as [k, label] (k)}
		<button role="tab" aria-selected={tab === k} class:active={tab === k} onclick={() => ((tab = k), (message = error = ''))}>{label}</button>
	{/each}
</div>
<!-- how far this tab's settings reach -->
<p class="muted small scope">
	{#if tab === 'everything'}{tx.all_types_intro}{:else}{tx.this_type_only(tabName)}
		<button type="button" class="link" onclick={() => ((tab = 'everything'), (message = error = ''))}>{tx.settings_for_every_type}</button>{/if}
</p>
{#if error}<p class="notice error">{error}</p>{/if}
{#if message}<p class="notice">{message}</p>{/if}

{#if rules && search && kr}
	{@const kind = tab as Kind}
	<!-- 1. default: the list a new title of this type gets -->
	<div class="card stack">
		<h3>{tx.default_heading}</h3>
		<label class="field"
			><span>{tx.default_quality_for_new(kind === 'movie' ? 'movies' : kind === 'series' ? 'shows' : 'artists')}</span>
			<select value={effectiveDefault(kind)} onchange={(e) => (kr.default_profile_id = e.currentTarget.value)}>
				{#each mine as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
			</select></label
		>
		{#if others(kind)}<p class="muted small">{tx.another_quality_chosen_on_its_page(others(kind), kind === 'movie' ? 'movie' : kind === 'series' ? 'show' : 'artist', others(kind) === 1 ? ' uses' : 's use')}</p>{/if}
		<button class="primary narrow" onclick={saveRules} disabled={!!busy}>{tx.save}</button>
	</div>

	<!-- 2. quality: each resolution's list, best first, and the sizes -->
	{#if drafts.length}
		<div class="card stack">
			<h3>{tx.quality}</h3>
			<div class="editor stack">
				<p class="muted small">{tx.quality_section_hint(per)}</p>
				{#each drafts as d (d.id)}
					<section class="res stack" aria-label={d.name}>
						{#if isCustom(d)}
							<label class="field"><span class="muted small">{tx.name}</span><input class="res-name" bind:value={d.name} /></label>
						{:else}
							<h4>{d.name}</h4>
						{/if}
						<div class="tiers" role="table" aria-label={d.name}>
							{#each d.order as n, i (n)}
								<div class="tier kind" role="row">
									<span class="arrows" role="cell">
										<button type="button" class="small arrow" title={tx.move_up_2} aria-label={tx.move_up(n)} disabled={i === 0} onclick={() => moveTier(d, n, -1)}>▲</button>
										<button type="button" class="small arrow" title={tx.move_down_2} aria-label={tx.move_down(n)} disabled={i === d.order.length - 1} onclick={() => moveTier(d, n, 1)}>▼</button>
									</span>
									<span class="qname" role="cell">{n}</span>
									<div class="sizes" role="cell">
										{#if hasSize(n)}
											<SizeSlider value={sharedShown(n)} lo={AXIS[0]} hi={AXIS[1]} unit={UNIT} label={n} typical={typical(catalog.find((t) => t.name === n)?.qualities[0] ?? '')} onchange={(v) => setShared(n, v)} />
										{:else}
											<span class="muted small">{tx.uses_each_kinds_size}</span>
										{/if}
									</div>
									<span class="xcell" role="cell"><button type="button" class="small x" title={tx.remove_kind(n)} aria-label={tx.remove_kind(n)} disabled={d.order.length === 1} onclick={() => dropKind(d, n)}>✕</button></span>
								</div>
							{/each}
						</div>
						<!-- off the list: greyed at the bottom, a tap puts one back (at the bottom) -->
						{#if offList(d).length}
							<div class="offs">
								{#each offList(d) as k (k.name)}
									<button type="button" class="tier kind off-row" title={tx.put_back(k.name)} aria-label={tx.put_back(k.name)} onclick={() => addKind(d, k.name)}>
										<span class="arrows"></span>
										<span class="qname">{k.name}</span>
										<span class="sizes muted small off-note">{tx.off_the_list}</span>
										<span class="xcell plus" aria-hidden="true">+</span>
									</button>
								{/each}
							</div>
						{/if}
						{#if isCustom(d)}<div class="row"><button class="link danger-link" onclick={() => removeProfile(d)} disabled={!!busy}>{tx.delete_this_one}</button></div>{/if}
					</section>
				{/each}
				<div class="row">
					<button class="primary" onclick={saveAll} disabled={!!busy}>{tx.save}</button>
					<button class="link" onclick={newProfile} disabled={!!busy}>{tx.make_a_custom_one}</button>
				</div>
			</div>
		</div>
	{/if}

	<!-- release scoring (TRaSH Guides): movies and TV -->
	{#if (kind === 'movie' || kind === 'series') && kr.scoring}
		<ReleaseScoring {kind} bind:scoring={kr.scoring} onsave={saveRules} busy={!!busy} upgrades={search?.upgrades ?? 'auto'} />
	{/if}

	<!-- 2. release names -->
	<div class="card stack">
		<h3>{tx.release_names}</h3>
		<p class="muted small">{tx.one_per_line_whole_words_any}</p>
		<div class="lists">
			<label class="field"><span>{tx.prefer_ranks_higher}</span><textarea rows="4" value={lines(kr.prefer)} onchange={(e) => (kr.prefer = words(e.currentTarget.value))} placeholder={tx.repack_atmos}></textarea></label>
			<label class="field"><span>{tx.never_this_type(tabName)}</span><textarea rows="4" value={lines(kr.never)} onchange={(e) => (kr.never = words(e.currentTarget.value))} placeholder="x265"></textarea></label>
			<label class="field"><span>{tx.must_include_one_of}</span><textarea rows="4" value={lines(kr.must)} onchange={(e) => (kr.must = words(e.currentTarget.value))} placeholder={tx.rarely_needed}></textarea></label>
		</div>
		<details>
			<summary>{tx.advanced_patterns(kr.patterns.length)}</summary>
			<p class="muted small">{tx.regular_expressions_each_with_a_score}</p>
			{#each kr.patterns as p, i (i)}
				<div class="row">
					<input class="grow mono" bind:value={p.pattern} placeholder={'\\bDV\\b'} />
					<input class="score" type="number" bind:value={p.score} />
					<input placeholder={tx.label} bind:value={p.name} />
					<button class="small" onclick={() => (kr.patterns = kr.patterns.filter((_, j) => j !== i))}>{tx.remove}</button>
				</div>
			{/each}
			<button class="small" onclick={() => (kr.patterns = [...kr.patterns, { pattern: '', score: 10, name: null }])}>{tx.add_a_pattern}</button>
		</details>
		<div class="preview stack">
			<div class="row"><strong>{tx.try_them}</strong><input class="grow" placeholder={tx.a_release_name_to_test_empty} bind:value={trial} /></div>
			{#each previewRows as r (r.title)}
				<div class="small line">
					{#if r.rejected}<span class="badge warn">{tx.never}</span>{:else}<span class="badge ok">{tx.ok}</span>{/if}
					<span class="mono">{r.title}</span>
					{#if r.rejected}<span class="muted">{r.rejected}</span>{:else if r.bonus}<span class="muted">+{r.bonus} ({r.matched.join(', ')})</span>{/if}
				</div>
			{:else}
				<p class="muted small">{tx.no_recent_releases_of_this_type}</p>
			{/each}
		</div>
		<button class="primary narrow" onclick={saveRules} disabled={!!busy}>{tx.save}</button>
	</div>

	<!-- 3. when adding -->
	<div class="card stack">
		<h3>{tx.when_adding}</h3>
		<p class="muted small">{tx.what_a_new_gets_from_the(kind === 'movie' ? 'movie' : kind === 'series' ? 'show' : 'artist')}</p>
		{#if kind === 'series'}
			<label class="field"><span>{tx.download}</span><select bind:value={kr.series_mode}>{#each MODES as [v, l] (v)}<option value={v}>{l}</option>{/each}</select></label>
		{:else if kind === 'movie'}
			<label class="field"><span>{tx.start_searching}</span><select bind:value={kr.minimum_availability}>{#each WHEN as [v, l] (v)}<option value={v}>{l}</option>{/each}</select></label>
		{:else}
			<div class="field">
				<span>{tx.which_releases}</span>
				<div class="row">
					{#each ALBUMS as [v, l] (v)}
						<label class="check"><input type="checkbox" checked={kr.album_kinds.includes(v)} onchange={(e) => (kr.album_kinds = e.currentTarget.checked ? [...kr.album_kinds, v] : kr.album_kinds.filter((x) => x !== v))} /> {l}</label>
					{/each}
				</div>
			</div>
		{/if}
		<label class="check"><input type="checkbox" bind:checked={kr.search_on_add} /> {tx.search_for_it_straight_away}</label>
		<button class="primary narrow" onclick={saveRules} disabled={!!busy}>{tx.save}</button>
	</div>
	{#if kind === 'series'}
		<div class="card stack">
			<h3>{tx.season_packs}</h3>
			<label class="field"><span>{tx.a_season_pack_when_this_share}</span><input type="number" min="5" max="100" step="5" value={Math.round(search.season_pack_share * 100)} onchange={(e) => search && (search.season_pack_share = Math.min(100, Math.max(5, Number(e.currentTarget.value) || 100)) / 100)} /></label>
			<button class="primary narrow" onclick={saveRules} disabled={!!busy}>{tx.save}</button>
		</div>
	{/if}
{:else if rules && pk && pluginKind}
	{@const all = pluginKind.qualities}
	{@const on = pk.qualities?.length ? pk.qualities : all}
	<div class="card stack">
		<h3>{tx.formats}</h3>
		<p class="muted small">{tx.which_formats_a_title_takes_best(pluginKind.name.toLowerCase())}</p>
		<div class="row">
			{#each all as q (q)}
				<label class="check"><input type="checkbox" checked={on.includes(q)} onchange={(e) => (pk.qualities = all.filter((x) => (x === q ? e.currentTarget.checked : on.includes(x))))} /> {q}</label>
			{/each}
		</div>
		<label class="field"
			><span>{tx.good_enough_at}</span>
			<select value={pk.cutoff && on.includes(pk.cutoff) ? pk.cutoff : on[0]} onchange={(e) => (pk.cutoff = e.currentTarget.value)}>
				{#each on as q (q)}<option value={q}>{q}</option>{/each}
			</select></label
		>
		<label class="check"><input type="checkbox" bind:checked={pk.search_on_add} /> {tx.search_for_a_new_title_straight}</label>
		<div class="tiers" role="table" aria-label={tx.sizes}>
			<div class="tier head plugin" role="row"><span role="columnheader">{tx.format}</span><span role="columnheader">{tx.sizes_mb_per(pluginItem)}</span></div>
			{#each all as q (q)}
				{@const declared = (pluginKind.sizes as Record<string, (number | null)[]> | undefined)?.[q]}
				{@const v = pk.sizes?.[q] ?? (declared ? { min: declared[0] ?? 0, preferred: null, max: declared[1] ?? null } : { min: 0, preferred: null, max: null })}
				<div class="tier plugin" class:off={!on.includes(q)} role="row">
					<span class="qname" role="cell">{q}{#if pk.sizes?.[q]} <button class="small link" onclick={() => { const { [q]: _gone, ...rest } = pk.sizes ?? {}; void _gone; pk.sizes = rest; }}>{declared ? tx.the_plugins : tx.any_size_lower}</button>{/if}</span>
					<div class="sizes" role="cell">
						<SizeSlider value={v} lo={1} hi={5000} unit="MB" label={q} disabled={!on.includes(q)} onchange={(nv) => (pk.sizes = { ...(pk.sizes ?? {}), [q]: nv })} />
					</div>
				</div>
			{/each}
		</div>
		<p class="muted small">{tx.sizes_are_mb_per_a_pack(pluginItem, pluginItem, pluginKind.sized ? tx.unset_plugin_says(pluginKind.name) : tx.unset_any_size)}</p>
		<button class="primary narrow" onclick={saveRules} disabled={!!busy}>{tx.save}</button>
	</div>
	<div class="card stack">
		<h3>{tx.release_names}</h3>
		<p class="muted small">{tx.one_per_line_whole_words_any_2}</p>
		<div class="lists">
			<label class="field"><span>{tx.prefer_ranks_higher}</span><textarea rows="4" value={lines(pk.prefer)} onchange={(e) => (pk.prefer = words(e.currentTarget.value))}></textarea></label>
			<label class="field"><span>{tx.never_this_type(tabName)}</span><textarea rows="4" value={lines(pk.never)} onchange={(e) => (pk.never = words(e.currentTarget.value))}></textarea></label>
			<label class="field"><span>{tx.must_include_one_of}</span><textarea rows="4" value={lines(pk.must)} onchange={(e) => (pk.must = words(e.currentTarget.value))}></textarea></label>
		</div>
		<div class="preview stack">
			<div class="row"><strong>{tx.try_them}</strong><input class="grow" placeholder={tx.a_release_name_to_test_empty} bind:value={trial} /></div>
			{#each previewRows as r (r.title)}
				<div class="small line">
					{#if r.rejected}<span class="badge warn">{tx.never}</span>{:else}<span class="badge ok">{tx.ok}</span>{/if}
					<span class="mono">{r.title}</span>
					{#if r.rejected}<span class="muted">{r.rejected}</span>{:else if r.bonus}<span class="muted">+{r.bonus} ({r.matched.join(', ')})</span>{/if}
				</div>
			{:else}
				<p class="muted small">{tx.no_recent_releases_of_this_type}</p>
			{/each}
		</div>
		<button class="primary narrow" onclick={saveRules} disabled={!!busy}>{tx.save}</button>
	</div>
{:else if rules && search && tab === 'everything'}
	<div class="card stack">
		<h3>{tx.never_every_type}</h3>
		<p class="muted small">{tx.releases_whose_names_contain_any_of}</p>
		<textarea rows="4" value={lines(rules.never)} onchange={(e) => (rules!.never = words(e.currentTarget.value))} placeholder={tx.cam_hdcam_ts}></textarea>
	</div>
	<!-- choosing between copies -->
	<div class="card stack">
		<h3>{tx.choosing_between_copies}</h3>
		<p class="muted small">{tx.choosing_between_copies_hint}</p>
		<label class="field"
			><span>{tx.between_equally_good_releases_prefer}</span>
			<select bind:value={rules.prefer_protocol}><option value="either">{tx.either}</option><option value="torrent">{tx.torrents}</option><option value="usenet">{tx.usenet}</option></select></label
		>
		<div class="tiers choose" role="list" aria-label={tx.choosing_between_copies}>
			{#each chosen as k, i (k)}
				<div class="tier pick" role="listitem">
					<span class="arrows">
						<button type="button" class="small arrow" title={tx.move_up_2} aria-label={tx.move_up(chooseLabel(k))} disabled={i === 0} onclick={() => moveChoice(k, -1)}>▲</button>
						<button type="button" class="small arrow" title={tx.move_down_2} aria-label={tx.move_down(chooseLabel(k))} disabled={i === chosen.length - 1} onclick={() => moveChoice(k, 1)}>▼</button>
					</span>
					<span>{chooseLabel(k)}</span>
				</div>
			{/each}
		</div>
		<button class="primary narrow" onclick={saveRules} disabled={!!busy}>{tx.save}</button>
	</div>
	<div class="card stack">
		<h3>{tx.searching}</h3>
		<label class="field"><span>{tx.fewest_seeders_a_torrent_may_have}</span><input type="number" min="0" bind:value={search.min_seeders} /></label>
		<label class="check"><input type="checkbox" bind:checked={search.live_seeders} /> {tx.live_seeders_check}</label>
		<label class="check"><input type="checkbox" bind:checked={search.automatic} /> {tx.search_automatically}</label>
		{#if search.automatic}<label class="field"><span>{tx.search_again_for_what_s_missing}</span><input type="number" min="1" bind:value={search.missing_every_hours} /></label>{/if}
		<label class="field" title={tx.look_for_upgrades_hint}
			><span>{tx.look_for_upgrades}</span>
			<select bind:value={search.upgrades}><option value="off">{tx.upgrades_off}</option><option value="ask">{tx.upgrades_ask}</option><option value="auto">{tx.upgrades_auto}</option></select></label
		>
		{#if search.upgrades !== 'off'}<label class="field"><span>{tx.look_for_upgrades_every_hours}</span><input type="number" min="1" bind:value={search.upgrade_every_hours} /></label>{/if}
		<p class="muted small">{tx.releases_you_ve_rejected_are_in} <a href="/activity">{tx.activity_blocklist}</a>.</p>
		<button class="primary narrow" onclick={saveRules} disabled={!!busy}>{tx.save}</button>
	</div>
{:else}
	<p class="muted">{tx.loading}</p>
{/if}

<style>
	.scope {
		margin: 0 0 0.75rem;
	}
	h3 {
		margin: 0;
		font-size: 1rem;
	}
	.card + .card {
		margin-top: 0.75rem;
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
	.editor {
		/* (its own card now: no line above it) */
		padding-top: 0;
	}
	/* the quality rows: allowed, name, good enough at, the slider; on phones the slider
	   takes the whole width under the rest */
	.tiers {
		display: grid;
		gap: 0;
	}
	.tier {
		display: grid;
		grid-template-columns: 4.5rem 9rem 6.5rem minmax(0, 1fr);
		gap: 0.5rem;
		align-items: center;
		padding: 0.5rem 0;
		border-bottom: 1px solid var(--border);
	}
	.tier:last-child {
		border-bottom: none;
	}
	.tier.plugin {
		grid-template-columns: 9rem minmax(0, 1fr);
	}
	.tier.kind {
		grid-template-columns: 4.4rem 9rem minmax(0, 1fr) auto;
	}
	.tier.pick {
		grid-template-columns: 4.4rem minmax(0, 1fr);
		max-width: 30rem;
	}
	.res {
		padding: 0.75rem 0 0.5rem;
		border-top: 1px solid var(--border);
	}
	.res h4 {
		margin: 0;
		font-size: 1rem;
	}
	.res-name {
		max-width: 20rem;
	}
	.x {
		min-width: 2rem;
		min-height: 2rem;
		padding: 0;
	}
	.arrows {
		display: inline-flex;
		gap: 0.25rem;
		width: 4.4rem; /* the same room on every row, so the names line up */
	}
	.arrow {
		min-width: 2rem;
		min-height: 2rem;
		padding: 0;
		font-size: 0.7rem;
	}
	.link.danger-link {
		color: var(--danger, #e5534b);
	}
	.tier.head {
		font-size: 0.8rem;
		font-weight: 600;
		color: var(--muted);
		padding-top: 0;
	}
	.tier.off .qname {
		opacity: 0.55;
	}
	/* a kind off the list: greyed, the whole row a button that puts it back */
	.offs {
		display: grid;
		margin-top: -1rem; /* (no gap: the greyed rows carry on the list) */
		border-top: 1px solid var(--border);
	}
	.off-row:last-child {
		border-bottom: none;
	}
	.off-row {
		width: 100%;
		font: inherit;
		color: inherit;
		text-align: left;
		background: none;
		border: 0;
		border-bottom: 1px solid var(--border);
		border-radius: 0;
		cursor: pointer;
		min-height: 2.75rem;
	}
	.off-row .qname,
	.off-row .plus {
		opacity: 0.5;
	}
	.off-row .plus {
		min-width: 2rem;
		text-align: center;
		font-size: 1.1rem;
	}
	.off-row:hover .qname,
	.off-row:hover .plus,
	.off-row:focus-visible .qname,
	.off-row:focus-visible .plus {
		opacity: 0.9;
	}
	.link {
		border: 0;
		background: none;
		color: var(--accent);
		padding: 0 0.2rem;
		font-size: 0.8rem;
	}
	@media (max-width: 640px) {
		.tier,
		.tier.plugin {
			grid-template-columns: auto 1fr auto;
			row-gap: 0.3rem;
		}
		.tier.head {
			display: none;
		}
		.tier.kind {
			grid-template-columns: auto minmax(0, 1fr) auto;
		}
		.tier.kind .arrows {
			grid-column: 1;
			grid-row: 1;
		}
		.tier.kind .qname {
			grid-column: 2;
			grid-row: 1;
		}
		.tier.kind .xcell {
			grid-column: 3;
			grid-row: 1;
		}
		.tier.kind .sizes {
			grid-column: 1 / -1;
			grid-row: 2;
		}
		.off-row .off-note {
			display: none;
		}
		.tier .sizes {
			grid-column: 1 / -1;
		}
		.tier.plugin .qname {
			grid-column: 1 / -1;
		}
	}
	.lists {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
		gap: 0.75rem;
	}
	.lists .field {
		max-width: none;
	}
	textarea {
		font: inherit;
		width: 100%;
	}
	.score {
		width: 5rem;
	}
	.preview .line {
		display: flex;
		gap: 0.4rem;
		flex-wrap: wrap;
		align-items: baseline;
	}
	.mono {
		font-family: var(--mono, monospace);
		overflow-wrap: anywhere;
	}
</style>
