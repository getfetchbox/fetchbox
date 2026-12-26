<script lang="ts">
	import { daysUntil } from '#lib/days.ts';
	import { liveReload } from '#lib/live.svelte.ts';
	import { mediaHave } from '#lib/mediaHave.svelte.ts';
	import { titleName } from '#lib/i18n/titles.svelte.ts';
	import { localKind } from '#lib/i18n/serverText.ts';
	import { i18n, tx  } from '#lib/i18n/index.svelte.ts';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import PosterCard, { stageOf } from '#lib/PosterCard.svelte';
	import { ApiError, get, type Download, type S, type Title } from '#lib/api.ts';
	import { libraryKept } from '#lib/libraryKept.ts';
	import { loadTitles } from '#lib/libraryIndex.ts';
	import { loadAsked as askedNow, loadLeaving, sortTitles, storeSort, storedSort, timeLeftOf, type Asked, type LibrarySort } from '#lib/librarySort.ts';

	// (as it was last: shown at once coming back, so you're put back where you were)
	let titles = $state<Title[] | null>(libraryKept.titles);
	let downloads = $state<Download[]>(libraryKept.downloads);
	let coming = $state<S['CalendarEntry'][]>(libraryKept.coming);
	let error = $state('');
	let filter = $state('');
	let show = $state<'all' | 'missing' | 'waiting' | 'inplex' | 'acquired' | 'active' | 'upcoming' | 'unmonitored' | 'requested' | 'leaving'>('all');
	// A tab per media kind in the library, with how many: Movies, TV, Music, and a plugin's
	// (Comics). The one chosen is in the address (?kind=), so going back keeps it.
	let pluginKinds = $state<S['MediaKindOut'][]>([]);
	$effect(() => {
		get<S['MediaKindOut'][]>('/plugins/kinds').then((k) => (pluginKinds = k.map(localKind))).catch(() => {});
	});
	const tab = $derived(page.url.searchParams.get('kind') ?? '');
	function choose(kind: string) {
		goto(kind ? `?kind=${encodeURIComponent(kind)}` : '/', { replaceState: true });
	}
	const tabs = $derived.by(() => {
		const all = [['movie', tx.tab_movies], ['series', tx.tab_tv], ['music', tx.tab_music], ...pluginKinds.map((k) => [k.id, k.plural])];
		const count = (k: string) => (titles ?? []).filter((t) => t.kind === k).length;
		const present = all.filter(([k]) => count(k) > 0 || k === tab).map(([k, label]) => [k, label, count(k)] as const);
		return present.length ? [['', tx.all, titles?.length ?? 0] as const, ...present] : [];
	});

	// Sort and poster size: remembered on this device
	type Sort = LibrarySort;
	type Size = 's' | 'm' | 'l';
	const stored = (k: string, fallback: string) => {
		try {
			return localStorage.getItem(k) ?? fallback;
		} catch {
			return fallback;
		}
	};
	let sort = $state<Sort>(storedSort());
	let size = $state<Size>(stored('fb-library-size', 'm') as Size);
	$effect(() => {
		storeSort(sort);
		try {
			localStorage.setItem('fb-library-size', size);
		} catch {
			// no storage: it just isn't remembered
		}
	});

	async function load() {
		try {
			// every title, all its pages (not only the first 500)
			const [all, d] = await Promise.all([loadTitles(), get<Download[]>('/downloads').catch(() => [] as Download[])]);
			titles = [...all.values()];
			setDownloads(d);
			libraryKept.titles = titles;
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
	function setDownloads(d: Download[]) {
		downloads = d.filter((x) => x.status === 'queued' || x.status === 'downloading');
		libraryKept.downloads = downloads;
	}
	// only the downloads (their progress on the posters), not every title again
	const loadDownloads = () => get<Download[]>('/downloads').then(setDownloads).catch(() => {});
	async function loadComing() {
		const day = (d: Date) => d.toISOString().slice(0, 10);
		const start = new Date();
		const end = new Date(Date.now() + 7 * 86_400_000);
		coming = await get<S['CalendarEntry'][]>('/calendar', { start: day(start), end: day(end) }).catch(() => []);
		libraryKept.coming = coming;
	}
	// What friends and family asked for (approved): whose, and how long it's kept. A title is
	// kept until the last of its requests ends (or for good).
	let asked = $state(new Map<string, Asked>());
	async function loadAsked() {
		asked = await askedNow();
	}
	// Titles you keep only for a while (until watched, some days): when the first of each
	// is deleted
	let mine = $state(new Map<string, number>());
	// and those whose files it deleted, every one: watched (or their days up), not kept
	let gone = $state(new Map<string, boolean>());
	async function loadMine() {
		const [leavingAt, done] = await Promise.all([
			loadLeaving(),
			get<S['NotKeptOut'][]>('/keep/not-kept').catch(() => [] as S['NotKeptOut'][])
		]);
		mine = leavingAt;
		gone = new Map(done.map((r) => [r.title_id, r.watched]));
	}
	const goneNote = (t: Title) => (gone.has(t.id) ? (gone.get(t.id) ? tx.watched_not_kept : tx.not_kept) : '');
	const SOON = 3 * 86_400_000;
	const leaving = (t: Title) => {
		const a = asked.get(t.id);
		const own = mine.get(t.id);
		if (own !== undefined && own - Date.now() < SOON) return true;
		return !!a && !a.forever && !a.watched && a.until !== null && a.until - Date.now() < SOON;
	};
	function deletingWhen(at: number): string {
		const d = daysUntil(at);
		return d <= 0 ? tx.deleting_today : d === 1 ? tx.deleting_tomorrow : tx.deleting_in_days(d);
	}
	function askedLine(t: Title): string {
		const a = asked.get(t.id);
		const own = mine.get(t.id);
		if (!a) return own !== undefined ? deletingWhen(own) : goneNote(t);
		const who = a.who.length > 2 ? `${a.who[0]} +${a.who.length - 1}` : a.who.join(', ');
		if (a.forever) return tx.who_kept(who);
		if (a.until !== null && !a.watched) {
			const d = daysUntil(a.until);
			return d <= 0 ? tx.who_leaving_today(who) : tx.who_days_left(who, d);
		}
		return tx.who_until_watched(who);
	}
	$effect(() => {
		load();
		loadComing();
		loadAsked();
		loadMine();
		const a = setInterval(() => {
			loadAsked();
			loadMine();
		}, 60_000);
		return () => clearInterval(a);
	});
	// live (see live.svelte.ts): a title added, changed or removed, a file in, a download
	// started or done: every title again (a burst once); a download's progress: only the
	// downloads
	$effect(() => {
		const all = liveReload(['title.*', 'wanted.*', 'release.grabbed', 'import.*', 'file.*', 'download.*'], load, {
			fallbackMs: 10_000,
			settleMs: 1000,
			when: (e) => e.type !== 'download.progress'
		});
		const progress = liveReload(['download.progress'], loadDownloads, { fallbackMs: 3_600_000, backupMs: 3_600_000, settleMs: 2000 });
		return () => (all(), progress());
	});

	// a title's download progress, while one is running or queued
	const progress = $derived.by(() => {
		const out = new Map<string, number>();
		for (const d of downloads) if (d.title_id) out.set(d.title_id, Math.max(out.get(d.title_id) ?? 0, d.progress));
		return out;
	});
	const stage = (t: Title) => stageOf(t, progress.has(t.id));

	const inTab = (t: Title) => !tab || t.kind === tab;
	// soonest to leave first; then until watched; kept and not requested last
	const timeLeft = $derived(timeLeftOf(asked, mine));
	const leavingSoon = $derived((titles ?? []).filter((t) => inTab(t) && leaving(t)).sort((a, b) => timeLeft(a) - timeLeft(b)));
	const shown = $derived(
		sortTitles((titles ?? [])
			.filter((t) => {
				const s = stage(t);
				if (filter && !`${t.name} ${titleName(t)} ${t.year ?? ''}`.toLowerCase().includes(filter.toLowerCase())) return false;
				if (!inTab(t)) return false;
				if (show === 'missing') return s === 'missing';
				if (show === 'waiting') return s === 'waiting';
				if (show === 'inplex') return s === 'inplex';
				if (show === 'acquired') return s === 'acquired';
				if (show === 'active') return s === 'downloading';
				if (show === 'upcoming') return s === 'upcoming';
				if (show === 'unmonitored') return s === 'unmonitored';
				if (show === 'requested') return asked.has(t.id);
				if (show === 'leaving') return leaving(t);
				return true;
			}), sort, timeLeft)
	);

	// Shelves above the grid (when nothing is filtered): what's new, what's coming down,
	// and what's coming out this week
	const shelves = $derived(!filter && show === 'all');
	const byId = $derived(new Map((titles ?? []).map((t) => [t.id, t])));
	const recent = $derived(
		[...(titles ?? [])]
			.filter((t) => inTab(t) && Date.now() - Date.parse(t.added_at) < 30 * 86_400_000)
			.sort((a, b) => b.added_at.localeCompare(a.added_at))
			.slice(0, 14)
	);
	const active = $derived([...progress.keys()].map((id) => byId.get(id)).filter((t): t is Title => !!t && inTab(t)));
	const upcoming = $derived.by(() => {
		const seen = new Set<string>();
		const out: { t: Title; when: string }[] = [];
		for (const e of [...coming].sort((a, b) => a.date.localeCompare(b.date))) {
			const t = byId.get(e.title_id);
			if (!t || !inTab(t) || seen.has(t.id) || !e.monitored) continue;
			seen.add(t.id);
			const day = new Date(e.date + 'T12:00:00').toLocaleDateString(i18n.locale, { weekday: 'short' });
			const what = e.season != null && e.episode != null ? `S${String(e.season).padStart(2, '0')}E${String(e.episode).padStart(2, '0')}` : e.album ?? e.release ?? '';
			out.push({ t, when: [day, what].filter(Boolean).join(' · ') });
		}
		return out;
	});
	const KIND: Record<string, string> = $derived({ movie: tx.kind_label_movie, series: tx.tab_tv, music: tx.tab_music, ...Object.fromEntries(pluginKinds.map((k) => [k.id, k.name])) });
	const sub = (t: Title) => [KIND[t.kind] ?? t.kind, t.year].filter(Boolean).join(' · ');
</script>

<main>
	<div class="spread">
		<h1>{tx.library}</h1>
		<div class="row tools">
			<input placeholder={tx.filter} bind:value={filter} aria-label={tx.filter_titles} />
			<select bind:value={show} aria-label={tx.show}>
				<option value="all">{tx.any_status}</option>
				<option value="acquired">{tx.tone_in_library}</option>
				{#if show === 'inplex' || (titles ?? []).some((t) => stage(t) === 'inplex')}<option value="inplex">{tx.in_app(mediaHave.app)}</option>{/if}
				<option value="active">{tx.downloading}</option>
				<option value="missing">{tx.tone_missing}</option>
				{#if show === 'waiting' || (titles ?? []).some((t) => stage(t) === 'waiting')}<option value="waiting">{tx.tone_waiting}</option>{/if}
				<option value="upcoming">{tx.not_out_yet_2}</option>
				<option value="unmonitored">{tx.not_monitored}</option>
				{#if asked.size}<option value="requested">{tx.requested}</option>{/if}
				{#if asked.size || mine.size}<option value="leaving">{tx.leaving_soon}</option>{/if}
			</select>
			<a class="button primary" href="/add">{tx.add_4}</a>
		</div>
	</div>

	{#if tabs.length}
		<div class="tabs" role="tablist">
			{#each tabs as [k, label, n] (k)}
				<button role="tab" aria-selected={tab === k} class:active={tab === k} onclick={() => choose(k)}>{label} <span class="n">{n}</span></button>
			{/each}
		</div>
	{/if}

	{#if error}
		<p class="notice error">{error}</p>
	{:else if titles === null}
		<p class="muted">{tx.loading}</p>
	{:else if titles.length === 0}
		<div class="empty card">
			<p>{tx.nothing_here_yet}</p>
			<p><a class="button primary" href="/add">{tx.add_your_first_title}</a></p>
			<p class="muted small">
				{tx.already_have_movies_shows_or_music} <a href="/settings/library">{tx.import_them}</a> {tx.from_your_library_folders_or} <a href="/library/migrate">{tx.move_from_radarr_sonarr_or_lidarr_2}</a>.
			</p>
		</div>
	{:else}
		{#if shelves}
			{#if leavingSoon.length}
				<!-- what friends and family asked for, or you keep only for a while, about to be
				     deleted (Keep it on its page) -->
				<section class="shelf">
					<h2>{tx.leaving_soon}</h2>
					<div class="row-scroll">
						{#each leavingSoon as t (t.id)}<div class="slot"><PosterCard title={t} note={goneNote(t)} caption={askedLine(t)} subtitle={sub(t)} /></div>{/each}
					</div>
				</section>
			{/if}
			{#if active.length}
				<section class="shelf">
					<h2>{tx.downloading_now}</h2>
					<div class="row-scroll">
						{#each active as t (t.id)}<div class="slot"><PosterCard title={t} note={goneNote(t)} progress={progress.get(t.id) ?? 0} caption="{Math.round((progress.get(t.id) ?? 0) * 100)}%" subtitle={sub(t)} /></div>{/each}
					</div>
				</section>
			{/if}
			{#if upcoming.length}
				<section class="shelf">
					<h2>{tx.coming_up_this_week}</h2>
					<div class="row-scroll">
						{#each upcoming as u (u.t.id)}<div class="slot"><PosterCard title={u.t} caption={u.when} subtitle={sub(u.t)} /></div>{/each}
					</div>
				</section>
			{/if}
			<!-- (not when it's everything the grid below shows anyway) -->
			{#if recent.length && shown.length > recent.length}
				<section class="shelf">
					<h2>{tx.recently_added}</h2>
					<div class="row-scroll">
						{#each recent as t (t.id)}<div class="slot"><PosterCard title={t} note={goneNote(t)} progress={progress.get(t.id) ?? null} subtitle={sub(t)} /></div>{/each}
					</div>
				</section>
			{/if}
		{/if}

		<div class="spread grid-head">
			<h2>{tab ? (tabs.find(([k]) => k === tab)?.[1] ?? tx.all) : tx.all_titles} <span class="muted small">{shown.length}</span></h2>
			<div class="row">
				<select bind:value={sort} aria-label={tx.sort}>
					<option value="added">{tx.recently_added}</option>
					<option value="name">{tx.name}</option>
					<option value="year">{tx.year}</option>
					{#if asked.size}<option value="left">{tx.time_left_requests}</option>{/if}
				</select>
				<div class="sizes" role="group" aria-label={tx.poster_size}>
					{#each [['s', tx.size_small], ['m', tx.size_medium], ['l', tx.size_large]] as [v, l] (v)}
						<button class:active={size === v} aria-pressed={size === v} title={tx.posters(l)} onclick={() => (size = v as Size)}>{v.toUpperCase()}</button>
					{/each}
				</div>
			</div>
		</div>
		{#if shown.length === 0}
			<p class="empty">{tx.no_titles_match}</p>
		{:else}
			<div class="grid size-{size}">
				{#each shown as t (t.id)}<PosterCard title={t} note={goneNote(t)} progress={progress.get(t.id) ?? null} caption={progress.has(t.id) ? '' : askedLine(t)} subtitle={sub(t)} />{/each}
			</div>
		{/if}
	{/if}
</main>

<style>
	.sizes button.active {
		background: var(--accent);
		color: var(--accent-text);
		border-color: var(--accent);
	}
	.tabs .n {
		opacity: 0.65;
		font-size: 0.85em;
		margin-left: 0.15rem;
	}
	.shelf {
		margin: 0.5rem 0 1.25rem;
	}
	.shelf h2,
	.grid-head h2 {
		font-size: 1.05rem;
		margin: 0 0 0.6rem;
	}
	.row-scroll {
		display: flex;
		gap: 0.9rem;
		overflow-x: auto;
		/* room inside the row for a hovered poster's outline (a scrolling row clips
		   what's past its edges), taken back outside so the posters stay lined up */
		padding: 5px 5px 0.6rem;
		margin: -5px -5px 0;
		scroll-padding-inline: 5px;
		scroll-snap-type: x proximity;
	}
	/* a slim scrollbar in the theme's colours: Chrome, Edge and Safari style it below
	   (no arrow buttons); Firefox, which can't, gets the standard properties */
	@supports not selector(::-webkit-scrollbar) {
		.row-scroll {
			scrollbar-width: thin;
			scrollbar-color: var(--border) transparent;
		}
		.row-scroll:hover {
			scrollbar-color: var(--muted) transparent;
		}
	}
	.row-scroll::-webkit-scrollbar-button {
		display: none;
	}
	.row-scroll::-webkit-scrollbar {
		height: 6px;
	}
	.row-scroll::-webkit-scrollbar-track {
		background: transparent;
	}
	.row-scroll::-webkit-scrollbar-thumb {
		background: var(--border);
		border-radius: 3px;
	}
	.row-scroll::-webkit-scrollbar-thumb:hover {
		background: var(--muted);
	}
	.slot {
		flex: 0 0 130px;
		scroll-snap-align: start;
		min-width: 0;
	}
	.grid-head {
		margin-top: 0.5rem;
	}
	.grid {
		display: grid;
		gap: 1.1rem 1rem;
		margin-top: 0.4rem;
	}
	.grid.size-s {
		grid-template-columns: repeat(auto-fill, minmax(110px, 1fr));
	}
	.grid.size-m {
		grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
	}
	.grid.size-l {
		grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
	}
	.sizes {
		display: flex;
	}
	.sizes button {
		border-radius: 0;
		padding: 0.3rem 0.55rem;
		margin-left: -1px;
	}
	.sizes button:first-child {
		border-radius: var(--radius) 0 0 var(--radius);
	}
	.sizes button:last-child {
		border-radius: 0 var(--radius) var(--radius) 0;
	}
	/* the filter, status and Add stay on one line, phones too */
	.tools {
		flex-wrap: nowrap;
	}
	.tools input {
		min-width: 0;
		flex: 1 1 8rem;
	}
	.tools select {
		min-width: 0;
		flex: 0 1 auto;
	}
	@media (max-width: 640px) {
		.tools {
			width: 100%;
		}
		.grid.size-l {
			grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
		}
	}
</style>
