<script lang="ts">
	import { daysUntil } from '#lib/days.ts';
	import { liveReload } from '#lib/live.svelte.ts';
	import { mediaHave } from '#lib/mediaHave.svelte.ts';
	import { titleName } from '#lib/i18n/titles.svelte.ts';
	import { localKind } from '#lib/i18n/serverText.ts';
	import { i18n, tx  } from '#lib/i18n/index.svelte.ts';
	import { goto } from '$app/navigation';
	import { untrack } from 'svelte';
	import { page } from '$app/state';
	import PosterCard, { stageOf } from '#lib/PosterCard.svelte';
	import OutsideCard from '#lib/OutsideCard.svelte';
	import AddPage, { type AddEmbed } from './add/+page.svelte';
	import PluginKindAdd, { type PluginAddEmbed } from '#lib/PluginKindAdd.svelte';
	import { ApiError, bytes, get, post, type Download, type S, type Title } from '#lib/api.ts';
	import { ask, askChoice } from '#lib/dialogs.svelte.ts';
	import { libraryKept } from '#lib/libraryKept.ts';
	import { loadTitles } from '#lib/libraryIndex.ts';
	import { loadAsked as askedNow, loadLeaving, sortTitles, storeSort, storedSort, timeLeftOf, type Asked, type LibrarySort } from '#lib/librarySort.ts';

	// (as it was last: shown at once coming back, so you're put back where you were)
	let titles = $state<Title[] | null>(libraryKept.titles);
	let downloads = $state<Download[]>(libraryKept.downloads);
	let coming = $state<S['CalendarEntry'][]>(libraryKept.coming);
	let error = $state('');
	let filter = $state('');
	let show = $state<'all' | 'missing' | 'waiting' | 'inplex' | 'acquired' | 'active' | 'upcoming' | 'unmonitored' | 'requested' | 'leaving' | 'outside'>('all');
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
		// (Not in Fetchbox: its own, how many of each it lists)
		const outside_ = show === 'outside';
		const count = (k: string) => (outside_ ? (outside[k]?.items.length ?? 0) : (titles ?? []).filter((t) => t.kind === k).length);
		const present = all.filter(([k]) => count(k) > 0 || k === tab).map(([k, label]) => [k, label, count(k)] as const);
		const total = outside_ ? present.reduce((n, [, , c]) => n + c, 0) : (titles?.length ?? 0);
		return present.length ? [['', tx.all, total] as const, ...present] : [];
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
	// A long list: a screenful or two at first, more as you scroll near its end (every
	// filter, Not in Fetchbox too). How far it went is kept while Fetchbox is open, so Back
	// from a title's page lands where you were; another filter, tab or order starts again
	const PAGE = 60;
	let limit = $state(libraryKept.limit ?? PAGE);
	let listKey: string | null = null;
	let wasOutside = false;
	$effect(() => {
		const key = `${show}|${tab}|${filter}|${sort}`;
		if (listKey !== null && key !== listKey) limit = PAGE;
		listKey = key;
		// (Select: titles or Not in Fetchbox's ones, not both at once)
		if ((show === 'outside') !== wasOutside) untrack(() => stopSelecting());
		wasOutside = show === 'outside';
	});
	$effect(() => {
		libraryKept.limit = limit;
	});
	function more(el: HTMLElement, _shown: number) {
		const seen = new IntersectionObserver((es) => {
			if (es.some((e) => e.isIntersecting)) limit += PAGE;
		}, { rootMargin: '0px 0px 1200px 0px' });
		seen.observe(el);
		// (more shown and still near the end: looked at again, more again)
		return { update: () => (seen.unobserve(el), seen.observe(el)), destroy: () => seen.disconnect() };
	}

	// Not in Fetchbox: what you still have that Fetchbox doesn't follow (in your library
	// folders, or only on the media server), read in the background: asked again while it's
	// still reading. Add back: on disk, its files where they are; on the server, held (as
	// Add does for one Plex has: nothing downloaded)
	type OutKind = string; // movie, series, music, or a plugin's (book, comic)
	let outside = $state<Partial<Record<OutKind, S['OutsideOut']>>>({});
	let outSaid = $state<{ text: string; id: string | null } | null>(null);
	// the one chosen: Add's dialog for it (as on the Add page), in the library folder it's in
	let addEmbed = $state<AddEmbed | null>(null);
	let pluginEmbed = $state<{ kind: S['MediaKindOut']; embed: PluginAddEmbed } | null>(null);
	// (every kind read, for the tabs' counts; the tab chosen shows its own)
	const outKinds = $derived(['movie', 'series', 'music', ...pluginKinds.map((k) => k.id)]);
	const outShown = $derived(tab ? [tab] : outKinds);
	$effect(() => {
		if (show !== 'outside') return;
		const kinds = outKinds;
		let again: ReturnType<typeof setTimeout> | undefined;
		let live = true;
		async function read() {
			const got = await Promise.all(kinds.map((k) => get<S['OutsideOut']>('/library/not-in-fetchbox', { kind: k }).catch(() => null)));
			if (!live) return;
			const next = { ...outside };
			kinds.forEach((k, i) => {
				const g = got[i];
				if (g && Array.isArray(g.items)) next[k] = g;
			});
			outside = next;
			if (got.some((g) => g?.reading)) again = setTimeout(read, 4000);
		}
		read();
		return () => {
			live = false;
			clearTimeout(again);
		};
	});
	// (its name as shown: a library folder's compilations, in your language)
	const outName = (i: S['OutsideItem']) => (i.compilations ? tx.albums_compilation : i.name);
	const outItems = $derived(
		outShown
			.flatMap((k) => outside[k]?.items ?? [])
			.filter((i) => !filter || `${outName(i)} ${i.year ?? ''}`.toLowerCase().includes(filter.toLowerCase()))
	);
	const outReading = $derived(outShown.some((k) => !outside[k] || outside[k]?.reading));
	const outServer = $derived(outKinds.map((k) => outside[k]?.server).find(Boolean) ?? null);
	const outSub = (i: S['OutsideItem']) => (i.kind === 'music' ? tx.n_albums_on_disk(i.albums) : [i.hit?.byline || KIND[i.kind] || i.kind, i.year].filter(Boolean).join(' · '));
	function pickOutside(i: S['OutsideItem']) {
		outSaid = null;
		// (compilations: nobody's to add; said why, and that Select can delete them)
		if (i.compilations) return void (outSaid = { text: tx.compilations_no_artist, id: null });
		const folder = i.library_path ?? null;
		const onadded = (id: string | null, name: string) => {
			addEmbed = null;
			pluginEmbed = null;
			const k = i.kind as OutKind;
			const o = outside[k];
			if (o) outside = { ...outside, [k]: { ...o, items: o.items.filter((x) => x.key !== i.key) } };
			outSaid = { text: tx.added_name(name), id };
		};
		const onclose = () => ((addEmbed = null), (pluginEmbed = null));
		if (i.hit) {
			const pk = pluginKinds.find((k) => k.id === i.kind);
			if (pk) pluginEmbed = { kind: pk, embed: { open: i.hit as S['HitOut'], folder, titleFolder: i.folder ?? null, onclose, onadded } };
			return;
		}
		addEmbed =
			i.kind === 'music'
				? { open: { kind: 'music', artist: i.name, mbid: i.artist_mbid, folder }, onclose, onadded }
				: { open: { kind: i.kind as 'movie' | 'series', tmdbId: i.tmdb_id!, folder }, onclose, onadded };
	}
	// Select in Not in Fetchbox: the ticked ones added (each as its Add dialog adds it left as
	// it opens: the folder it's in, used; the Download rules' quality; not searched for, as
	// Add does for what you have already), or their files deleted (recycled)
	let working = $state<string | null>(null); // (what's under way, in words)
	const outPicked = () => outItems.filter((i) => picked.has(i.key));
	function outGone(keys: Set<string>) {
		const next = { ...outside };
		for (const [k, o] of Object.entries(next)) if (o) next[k] = { ...o, items: o.items.filter((x) => !keys.has(x.key)) };
		outside = next;
	}
	function afterPicked(done: Set<string>, failed: { key: string; text: string }[], said: string, notDone: (what: string) => string) {
		outGone(done);
		outSaid = done.size ? { text: said, id: null } : null;
		removeError = failed.length ? notDone(failed.map((f) => f.text).join(' · ')) : '';
		picked = new Set(failed.map((f) => f.key));
		if (!picked.size) stopSelecting();
	}
	async function addPicked() {
		const list = outPicked();
		if (!list.length) return;
		removeError = '';
		outSaid = null;
		const dests = await get<S['DestinationOut'][]>('/destinations').catch(() => [] as S['DestinationOut'][]);
		// (its kind's default folder isn't sent: as Add's dialog, the title follows Settings)
		const kindFolder = (k: string) => {
			const mine = dests.filter((d) => d.media_kind === k);
			return (mine.find((d) => d.is_default) ?? mine[0])?.path;
		};
		const done = new Set<string>();
		const failed: { key: string; text: string }[] = [];
		for (const [n, i] of list.entries()) {
			working = tx.adding_n_of(n + 1, list.length);
			const where = i.library_path && i.library_path !== kindFolder(i.kind) ? { folder: i.library_path } : {};
			const own = i.folder ? { title_folder: i.folder } : {};
			const bg = { background: 'true', name: i.name };
			if (i.compilations) {
				failed.push({ key: i.key, text: tx.compilations_no_artist });
				continue;
			}
			try {
				if (i.hit) await post(`/plugins/kinds/${i.kind}/titles`, { ref: (i.hit as { ref: string }).ref, monitor: 'all', ...where, ...own }, bg);
				else if (i.kind === 'music') await post('/music/artists', { mbid: i.artist_mbid, monitor_mode: 'future', search: false, ...where, ...own }, bg);
				else await post('/titles', { kind: i.kind, tmdb_id: i.tmdb_id, search: false, hold: true, ...where, ...own }, bg);
				done.add(i.key);
			} catch (e) {
				failed.push({ key: i.key, text: `${i.name}: ${e instanceof ApiError ? e.message : String(e)}` });
			}
		}
		working = null;
		afterPicked(done, failed, tx.added_n(done.size), tx.not_added);
	}
	async function deletePicked() {
		const list = outPicked();
		const disk = list.filter((i) => i.where === 'disk');
		const app = outServer ?? mediaHave.app ?? '';
		const serverOnly = list.length - disk.length;
		removeError = '';
		outSaid = null;
		if (!disk.length) {
			removeError = tx.only_on_server_left_alone(serverOnly, app);
			return;
		}
		const files = disk.reduce((n, i) => n + i.files, 0);
		const size = bytes(disk.reduce((n, i) => n + i.size, 0));
		const dests = await get<S['DestinationOut'][]>('/destinations').catch(() => [] as S['DestinationOut'][]);
		const recycled = disk.every((i) => dests.find((d) => d.id === i.destination_id)?.recycle ?? true);
		const words = [tx.delete_files_of_question(disk.length), recycled ? tx.delete_their_files_detail(files, size) : tx.delete_their_files_detail_for_good(files, size), serverOnly ? tx.only_on_server_left_alone(serverOnly, app) : ''];
		if (!(await ask(words.filter(Boolean).join('\n\n'), tx.delete_files_ok, true))) return;
		working = tx.deleting_files;
		const done = new Set<string>();
		const failed: { key: string; text: string }[] = [];
		const nameOf = (key: string, or: string) => {
			const i = disk.find((x) => x.key === key);
			return i ? outName(i) : or;
		};
		const byKind = new Map<string, string[]>();
		for (const i of disk) byKind.set(i.kind, [...(byKind.get(i.kind) ?? []), i.key]);
		for (const [kind, keys] of byKind) {
			try {
				const r = await post<S['DeletedOut']>('/library/not-in-fetchbox/delete', { kind, keys });
				const no = r.failed ?? [];
				const bad = new Set(no.map((f) => f.key));
				for (const k of keys) if (!bad.has(k)) done.add(k);
				for (const f of no) failed.push({ key: f.key, text: `${nameOf(f.key, f.name)}: ${f.error}` });
			} catch (e) {
				for (const k of keys) failed.push({ key: k, text: `${nameOf(k, k)}: ${e instanceof ApiError ? e.message : String(e)}` });
			}
		}
		working = null;
		afterPicked(done, failed, tx.deleted_files_of_n(done.size), tx.not_deleted);
	}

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
	// Select: several titles at once, removed together (keep their files, or delete them too)
	let selecting = $state(false);
	let picked = $state(new Set<string>());
	let removing = $state<number | null>(null); // (its job's progress, 0..1)
	let removeError = $state('');
	function toggle(id: string) {
		const next = new Set(picked);
		if (next.has(id)) next.delete(id);
		else next.add(id);
		picked = next;
	}
	// Esc while selecting: Cancel (not while a dialog's open, nor typing)
	function selectKey(e: KeyboardEvent) {
		if (!selecting || e.key !== 'Escape' || e.defaultPrevented || document.querySelector('dialog[open]')) return;
		if ((e.target as HTMLElement | null)?.closest?.('input, textarea, select')) return;
		e.preventDefault();
		stopSelecting();
	}
	function stopSelecting() {
		selecting = false;
		picked = new Set();
		removeError = '';
	}
	const pickable = $derived(show === 'outside' ? outItems.map((i) => i.key) : shown.map((t) => t.id));
	const allPicked = $derived(pickable.length > 0 && pickable.every((k) => picked.has(k)));
	async function removePicked() {
		const ids = [...picked];
		if (!ids.length) return;
		const files = (await Promise.all(ids.map((id) => get<S['FileOut'][]>(`/titles/${id}/files`).catch(() => [])))).flat();
		let deleteFiles = false;
		if (!files.length) {
			if (!(await ask(tx.remove_titles_confirm_no_files(ids.length), tx.remove, true))) return;
		} else {
			const size = bytes(files.reduce((sum, f) => sum + (f.size ?? 0), 0));
			const got = await askChoice(tx.remove_titles_question(ids.length), [
				{ value: 'keep', label: tx.keep_their_files, detail: tx.keep_their_files_detail(files.length), ok: tx.remove },
				{ value: 'delete', label: tx.delete_their_files_too, detail: tx.delete_their_files_detail(files.length, size), ok: tx.delete_with_files_ok, danger: true }
			]);
			if (got === null) return;
			deleteFiles = got === 'delete';
		}
		// one job removes them all (files recycled, media servers told): followed here
		removing = 0;
		removeError = '';
		try {
			const { job_id } = await post<S['RemoveQueuedOut']>('/titles/remove', { ids, delete_files: deleteFiles });
			let job: S['JobOut'];
			for (;;) {
				job = await get<S['JobOut']>(`/jobs/${job_id}`);
				removing = job.progress ?? 0;
				if (['succeeded', 'failed', 'cancelled'].includes(job.status)) break;
				await new Promise((done) => setTimeout(done, 700));
			}
			const failed = ((job.result?.failed ?? []) as { id: string; name: string; error: string }[]);
			const stayed = new Set(failed.map((f) => f.id));
			const gone = new Set(ids.filter((id) => !stayed.has(id)));
			if (job.status !== 'succeeded') removeError = job.error ?? '';
			else {
				titles = (titles ?? []).filter((t) => !gone.has(t.id));
				if (failed.length) removeError = tx.not_removed(failed.map((f) => `${f.name}: ${f.error}`).join(' · '));
				picked = stayed;
				if (!stayed.size) stopSelecting();
			}
		} catch (e) {
			removeError = e instanceof ApiError ? e.message : String(e);
		} finally {
			removing = null;
		}
	}
	const KIND: Record<string, string> = $derived({ movie: tx.kind_label_movie, series: tx.tab_tv, music: tx.tab_music, ...Object.fromEntries(pluginKinds.map((k) => [k.id, k.name])) });
	const sub = (t: Title) => [KIND[t.kind] ?? t.kind, t.year].filter(Boolean).join(' · ');
</script>

<svelte:window onkeydown={selectKey} />

<main>
	<div class="spread head">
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
				<option value="outside">{tx.not_in_fetchbox_show}</option>
			</select>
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
	{:else if show === 'outside'}
		<div class="spread grid-head">
			<h2>{tx.not_in_fetchbox_show} <span class="muted small">{outItems.length}</span></h2>
			<div class="row">
				<button type="button" aria-pressed={selecting} onclick={() => (selecting ? stopSelecting() : (selecting = true))}>{selecting ? tx.cancel : tx.select_titles}</button>
				<div class="sizes" role="group" aria-label={tx.poster_size}>
					{#each [['s', tx.size_small], ['m', tx.size_medium], ['l', tx.size_large]] as [v, l] (v)}
						<button class:active={size === v} aria-pressed={size === v} title={tx.posters(l)} onclick={() => (size = v as Size)}>{v.toUpperCase()}</button>
					{/each}
				</div>
			</div>
		</div>
		<p class="muted small about">{tx.not_in_fetchbox_about(outServer)}</p>
		{#if outSaid}<p class="notice small" role="status">{#if outSaid.id}<a href="/title/{outSaid.id}">{outSaid.text}</a>{:else}{outSaid.text}{/if}</p>{/if}
		{#if outItems.length}
			<div data-poster-grid class="grid size-{size}">
				{#each outItems.slice(0, limit) as i (i.key)}
					{#if selecting}
						<div class="cell" class:on={picked.has(i.key)}>
							<div class="under" inert><OutsideCard item={i} subtitle={outSub(i)} onpick={() => {}} /></div>
							<button type="button" class="pick" aria-pressed={picked.has(i.key)} aria-label={tx.select(outName(i))} onclick={() => toggle(i.key)}><span class="tick" aria-hidden="true"></span></button>
						</div>
					{:else}<OutsideCard item={i} subtitle={outSub(i)} onpick={() => pickOutside(i)} />{/if}
				{/each}
			</div>
			{#if outItems.length > limit}<div class="more" use:more={limit}></div>{/if}
		{/if}
		{#if outReading}<p class="muted small" role="status">{tx.not_in_fetchbox_reading}</p>
		{:else if !outItems.length}<p class="empty">{filter ? tx.no_titles_match : tx.not_in_fetchbox_none}</p>{/if}
	{:else if titles.length === 0}
		<div class="empty card">
			<p>{tx.nothing_here_yet}</p>
			<p><a class="button primary" href="/add">{tx.add_your_first_title}</a></p>
			<p class="muted small">
				{tx.already_have_movies_shows_or_music} <a href="/settings/library">{tx.import_them}</a> {tx.from_your_library_folders_or} <a href="/library/migrate">{tx.move_from_radarr_sonarr_or_lidarr_2}</a>.
			</p>
		</div>
	{:else}
		{#if shelves && !selecting}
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
				<button type="button" aria-pressed={selecting} onclick={() => (selecting ? stopSelecting() : (selecting = true))}>{selecting ? tx.cancel : tx.select_titles}</button>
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
			<div data-poster-grid class="grid size-{size}">
				{#each shown.slice(0, limit) as t (t.id)}
					{#if selecting}
						<div class="cell" class:on={picked.has(t.id)}>
							<!-- (its link out of reach while selecting: keys and clicks land on the tick) -->
							<div class="under" inert><PosterCard title={t} note={goneNote(t)} progress={progress.get(t.id) ?? null} caption={progress.has(t.id) ? '' : askedLine(t)} subtitle={sub(t)} /></div>
							<button type="button" class="pick" aria-pressed={picked.has(t.id)} aria-label={tx.select(t.name)} onclick={() => toggle(t.id)}><span class="tick" aria-hidden="true"></span></button>
						</div>
					{:else}<PosterCard title={t} note={goneNote(t)} progress={progress.get(t.id) ?? null} caption={progress.has(t.id) ? '' : askedLine(t)} subtitle={sub(t)} />{/if}
				{/each}
			</div>
			{#if shown.length > limit}<div class="more" use:more={limit}></div>{/if}
		{/if}
	{/if}
	{#if selecting}
		<!-- what's ticked, and what to do with it: on the screen's bottom edge while selecting -->
		{#if removeError}<p class="notice error">{removeError}</p>{/if}
		<div class="select-bar" role="toolbar" aria-label={tx.selected_titles}>
			<span class="count">{tx.n_selected(picked.size)}</span>
			<button type="button" class="link" onclick={() => (picked = allPicked ? new Set() : new Set(pickable))}>{allPicked ? tx.select_none : tx.select_all_n(pickable.length)}</button>
			<span class="grow"></span>
			{#if removing !== null}<span class="muted small">{tx.removing_pct(Math.round(removing * 100))}</span>
			{:else if working}<span class="muted small" role="status">{working}</span>
			{:else if picked.size && show === 'outside'}
				<button type="button" class="primary" onclick={addPicked}>{tx.add_to_fetchbox}</button>
				<button type="button" class="danger" onclick={deletePicked}>{tx.delete_files_dots}</button>
			{:else if picked.size}<button type="button" class="danger" onclick={removePicked}>{tx.remove_from_fetchbox}</button>{/if}
		</div>
	{/if}
</main>
{#if addEmbed}<AddPage embedded={addEmbed} />{/if}
{#if pluginEmbed}<PluginKindAdd kind={pluginEmbed.kind} embedded={pluginEmbed.embed} />{/if}

<style>
	/* (where the grid's end is near: more posters) */
	.more {
		height: 1px;
	}
	/* Select: a tick over each poster, the whole poster its button */
	.cell {
		position: relative;
		min-width: 0;
	}
	.cell .under {
		display: contents;
	}
	.pick {
		position: absolute;
		inset: 0;
		padding: 0;
		border: 0;
		background: transparent;
		border-radius: 8px;
		cursor: pointer;
	}
	.pick:hover:not(:disabled) {
		background: color-mix(in srgb, var(--text) 6%, transparent);
	}
	.cell.on .pick {
		outline: 3px solid var(--accent);
		outline-offset: 2px;
	}
	.tick {
		position: absolute;
		top: 0.5rem;
		left: 0.5rem;
		width: 1.5rem;
		height: 1.5rem;
		border-radius: 50%;
		border: 2px solid #fff;
		background: color-mix(in srgb, #000 35%, transparent);
		box-shadow: 0 1px 3px rgb(0 0 0 / 0.4);
	}
	.cell.on .tick {
		background: var(--accent);
		border-color: var(--accent);
	}
	.cell.on .tick::after {
		content: '';
		position: absolute;
		left: 0.42rem;
		top: 0.18rem;
		width: 0.35rem;
		height: 0.7rem;
		border: solid var(--accent-text);
		border-width: 0 2px 2px 0;
		transform: rotate(45deg);
	}
	.select-bar {
		position: sticky;
		bottom: 0;
		z-index: 5;
		display: flex;
		align-items: center;
		gap: 0.75rem;
		margin-top: 1rem;
		padding: 0.75rem 1rem calc(0.75rem + env(safe-area-inset-bottom, 0px));
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: 10px 10px 0 0;
		box-shadow: 0 -4px 16px rgb(0 0 0 / 0.25);
	}
	.select-bar .count {
		font-weight: 600;
		white-space: nowrap;
	}
	.select-bar button {
		white-space: nowrap;
	}
	.select-bar .grow {
		flex: 1;
	}
	@media (max-width: 420px) {
		.select-bar {
			gap: 0.5rem;
			padding-inline: 0.75rem;
		}
	}
	.select-bar .link {
		background: none;
		border: 0;
		padding: 0;
		color: var(--accent);
	}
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
		margin-top: 1rem;
	}
	/* (on a phone the filter wraps under the heading: room between it and the tabs) */
	.head {
		row-gap: 0.75rem;
		margin-bottom: 1rem;
	}
	.head h1 {
		margin: 0;
	}
	.grid {
		display: grid;
		gap: 1.1rem 1rem;
		margin-top: 1rem; /* (clear of Select, the order and the sizes above) */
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
