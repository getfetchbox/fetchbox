<script lang="ts">
	import StatusIcon, { type StatusTone } from '#lib/StatusIcon.svelte';
	import { looksFor } from '#lib/serverWatch.svelte.ts';
	import { mediaHave, onServer } from '#lib/mediaHave.svelte.ts';
	import { titleName } from '#lib/i18n/titles.svelte.ts';
	import { i18n, tx  } from '#lib/i18n/index.svelte.ts';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { ApiError, get, type S } from '#lib/api.ts';

	type Entry = S['CalendarEntry'];
	const DAY = 86_400_000;
	const iso = (d: Date) =>
		`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
	const today = iso(new Date());

	// ?month=2026-11 opens that month (and the arrows keep the URL in step)
	const m = /^(\d{4})-(\d{2})$/.exec(page.url.searchParams.get('month') ?? '');
	let month = $state(m ? new Date(+m[1], +m[2] - 1, 1) : new Date(new Date().getFullYear(), new Date().getMonth(), 1));
	let entries = $state<Entry[]>([]);
	let error = $state('');
	let loading = $state(false);

	// Monday before the 1st to the Sunday after the last day: whole weeks
	const days = $derived.by(() => {
		const first = new Date(month);
		const start = new Date(first.getTime() - ((first.getDay() + 6) % 7) * DAY);
		const last = new Date(first.getFullYear(), first.getMonth() + 1, 0);
		const end = new Date(last.getTime() + ((7 - last.getDay()) % 7) * DAY);
		const out: Date[] = [];
		for (let d = new Date(start); d <= end; d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1)) out.push(d);
		return out;
	});
	const byDay = $derived.by(() => {
		const m = new Map<string, Entry[]>();
		for (const e of entries) m.set(e.date, [...(m.get(e.date) ?? []), e]);
		return m;
	});
	const label = $derived(month.toLocaleDateString(i18n.locale, { month: 'long', year: 'numeric' }));

	$effect(() => {
		const from = iso(days[0]);
		const to = iso(days[days.length - 1]);
		loading = true;
		get<Entry[]>('/calendar', { start: from, end: to })
			.then((r) => {
				entries = r;
				error = '';
			})
			.catch((e) => (error = e instanceof ApiError ? e.message : String(e)))
			.finally(() => (loading = false));
	});

	function go(d: Date) {
		month = d;
		const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
		goto(`/calendar?month=${key}`, { replace: true, shallow: true });
	}
	const shift = (n: number) => go(new Date(month.getFullYear(), month.getMonth() + n, 1));
	const pad = (n: number | null | undefined) => String(n ?? 0).padStart(2, '0');
	const RELEASE: Record<string, string> = $derived({ cinema: tx.rel_in_cinemas, digital: tx.rel_digital, disc: tx.rel_on_disc });

	function what(e: Entry): string {
		if (e.kind === 'album') return tx.album_colon(e.album ?? '');
		if (e.kind === 'item') return [e.episode !== null ? `#${e.episode}` : '', e.episode_name ?? ''].filter(Boolean).join(' ');
		return e.kind === 'episode' ? `S${pad(e.season)}E${pad(e.episode)}` : RELEASE[e.release ?? ''] ?? '';
	}
	// as everywhere: a file there is Have it (ticked or not); then Not monitored; a movie
	// is out once its "start searching" day comes (a passed cinema date when you wait for
	// digital is still Not out yet); out and not here: Looking for it, or Still to get when
	// it's searched for only when asked (Search automatically off, locked, held)
	function tone(e: Entry): string {
		if (e.state === 'acquired') return 'ok';
		if (!e.monitored) return 'off';
		if (['grabbed', 'downloading', 'importing'].includes(e.state)) return 'busy';
		if (e.kind === 'movie' && e.available_from && e.available_from > today) return 'upcoming';
		if (e.date > today) return 'upcoming';
		// held (added while the media server had it) and it still has it: In Plex
		if (e.held && onServer(e.kind === 'episode' ? 'series' : e.kind, e.tmdb_id)) return 'inplex';
		return looksFor(e.asked_only || e.gone) ? 'missing' : 'waiting';
	}
	// the legend: each with its status icon (the same everywhere)
	const TONES: [string, StatusTone, string][] = $derived([
		['ok', 'acquired', tx.tone_in_library],
		['inplex', 'inplex', tx.in_app(mediaHave.app)],
		['busy', 'downloading', tx.tone_downloading],
		['missing', 'missing', tx.tone_missing],
		['waiting', 'waiting', tx.tone_waiting],
		['upcoming', 'upcoming', tx.tone_not_out_yet],
		['off', 'unmonitored', tx.tone_not_monitored]
	]);
</script>

<main>
	<div class="spread head">
		<h1>{tx.calendar}</h1>
		<div class="row">
			<button onclick={() => shift(-1)} aria-label={tx.previous_month}>‹</button>
			<strong class="month">{label}</strong>
			<button onclick={() => shift(1)} aria-label={tx.next_month}>›</button>
			<button onclick={() => go(new Date(new Date().getFullYear(), new Date().getMonth(), 1))}>{tx.today}</button>
		</div>
	</div>
	{#if error}<p class="notice error">{error}</p>{/if}

	<div class="grid" class:loading aria-label={tx.month}>
		{#each [tx.dow_mon, tx.dow_tue, tx.dow_wed, tx.dow_thu, tx.dow_fri, tx.dow_sat, tx.dow_sun] as d (d)}<div class="dow">{d}</div>{/each}
		{#each days as d (iso(d))}
			{@const key = iso(d)}
			{@const list = byDay.get(key) ?? []}
			<div class="day" class:other={d.getMonth() !== month.getMonth()} class:today={key === today} class:blank={list.length === 0}>
				<div class="num">
					<span class="wd">{d.toLocaleDateString(i18n.locale, { weekday: 'short' })}</span>
					{d.getDate()}
					<span class="mo">{d.toLocaleDateString(i18n.locale, { month: 'short' })}</span>
				</div>
				{#each list as e, i (i)}
					{@const st = TONES.find(([t]) => t === tone(e))}
					<a class="entry {tone(e)}" href="/title/{e.title_id}" title="{titleName({ id: e.title_id, name: e.name })} · {what(e)}{e.episode_name ? ` · ${e.episode_name}` : ''} · {st?.[2] ?? ''}{e.gone && tone(e) === 'waiting' ? ` · ${e.kind === 'album' ? tx.gone_musicbrainz : tx.gone_tmdb}` : ''}">
						<!-- its status: the key's icon, in its colour, before its name (the words for
						     screen readers; the stripe's colour alone was easy to miss, and Not out
						     yet and Not monitored share their grey) -->
						<span class="top">
							{#if st}<span class="mark"><StatusIcon tone={st[1]} /><span class="sr">{st[2]}</span></span>{/if}
							<span class="name">{titleName({ id: e.title_id, name: e.name })}</span>
						</span>
						<span class="what">{what(e)}{#if e.episode_name}<span class="epname"> · {e.episode_name}</span>{/if}</span>
					</a>
				{/each}
			</div>
		{/each}
	</div>
	{#if !loading && entries.length === 0 && !error}
		<p class="empty">{tx.nothing_airs_or_comes_out_this}</p>
	{/if}

	<div class="legend row small muted">
		<!-- (Still to get and In Plex only when something this month is: with Search
		     automatically on, they're rare) -->
		{#each TONES.filter(([t]) => (t !== 'waiting' && t !== 'inplex') || entries.some((e) => tone(e) === t)) as [t, icon, l] (t)}<span class="key {t}"><StatusIcon tone={icon} />{l}</span>{/each}
	</div>
</main>

<style>
	.head {
		flex-wrap: wrap;
		gap: 0.5rem;
	}
	.month {
		min-width: 9.5rem;
		text-align: center;
	}
	.grid {
		display: grid;
		grid-template-columns: repeat(7, minmax(0, 1fr));
		gap: 1px;
		background: var(--border);
		border: 1px solid var(--border);
		border-radius: var(--radius);
		overflow: hidden;
		margin-top: 1rem;
	}
	.grid.loading {
		opacity: 0.6;
	}
	.dow {
		background: var(--surface-2);
		padding: 0.35rem 0.5rem;
		font-size: 0.78rem;
		color: var(--muted);
		font-weight: 600;
	}
	.day {
		background: var(--surface);
		min-height: 6.5rem;
		padding: 0.3rem;
		display: flex;
		flex-direction: column;
		gap: 0.2rem;
		min-width: 0;
	}
	.day.other {
		background: var(--surface-2);
	}
	.day.other .num {
		color: var(--muted);
	}
	.num {
		font-size: 0.8rem;
		font-weight: 600;
		padding: 0 0.2rem;
	}
	.today .num {
		color: var(--accent);
	}
	.wd,
	.mo,
	.epname {
		display: none;
	}
	.entry {
		display: flex;
		flex-direction: column;
		font-size: 0.74rem;
		line-height: 1.25;
		padding: 0.2rem 0.35rem;
		border-radius: 4px;
		border-left: 3px solid var(--muted);
		background: var(--surface-2);
		color: var(--text);
		min-width: 0;
	}
	.entry:hover {
		text-decoration: none;
		filter: brightness(0.96);
	}
	.top {
		display: flex;
		align-items: center;
		gap: 0.3em;
		min-width: 0;
	}
	.mark {
		display: inline-flex;
		flex: none;
		font-size: 1.05em;
		color: var(--muted);
	}
	.ok .mark,
	.inplex .mark {
		color: var(--ok, #16a34a);
	}
	/* one meaning per colour: green you have it, blue Fetchbox is on it (looking for it,
	   downloading), orange your move (still to get), grey nothing to do yet */
	.busy .mark,
	.missing .mark {
		color: var(--accent);
	}
	.waiting .mark {
		color: var(--warn, #d97706);
	}
	.sr {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip: rect(0 0 0 0);
		white-space: nowrap;
	}
	.name {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-weight: 600;
	}
	.what {
		color: var(--muted);
	}
	.ok,
	.inplex {
		border-left-color: var(--ok, #16a34a);
	}
	.busy,
	.missing {
		border-left-color: var(--accent);
	}
	.waiting {
		border-left-color: var(--warn, #d97706);
	}
	.upcoming {
		border-left-color: var(--muted);
	}
	.entry.off {
		opacity: 0.5;
	}
	.legend {
		margin-top: 0.75rem;
		gap: 1rem;
		flex-wrap: wrap;
	}
	/* the legend: each status, its icon and its words, in its colour */
	.key {
		display: inline-flex;
		align-items: center;
		gap: 0.35rem;
		color: var(--muted);
	}
	.key.ok,
	.key.inplex {
		color: var(--ok, #16a34a);
	}
	.key.busy,
	.key.missing {
		color: var(--accent);
	}
	.key.waiting {
		color: var(--warn, #d97706);
	}

	/* phones: a list of the days that have something */
	@media (max-width: 700px) {
		.grid {
			grid-template-columns: minmax(0, 1fr);
			background: none;
			border: none;
			gap: 0.5rem;
		}
		.dow,
		.day.blank {
			display: none;
		}
		.day {
			min-height: 0;
			border: 1px solid var(--border);
			border-radius: var(--radius);
			padding: 0.5rem;
		}
		.wd,
		.mo,
		.epname {
			display: inline;
		}
		.num {
			font-size: 0.9rem;
		}
		.entry {
			font-size: 0.85rem;
		}
	}
</style>
