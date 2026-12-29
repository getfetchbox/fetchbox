<script lang="ts">
	import { srv } from '#lib/i18n/serverText.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { ask } from '#lib/dialogs.svelte.ts';
	import Path from '#lib/Path.svelte';
	import RowMenu, { type RowItem } from '#lib/RowMenu.svelte';
	import DownloadFilesDialog from '#lib/DownloadFilesDialog.svelte';
	import { liveReload } from '#lib/live.svelte.ts';
	import { ago, ApiError, bytes, del, duration, get, post, rate, type Download, type S } from '#lib/api.ts';

	let downloads = $state<Download[] | null>(null);
	let imports = $state<S['ImportOut'][]>([]);
	// Which clients keep seeding after download (off by default): the others' torrents stop
	// on their own once filed, so there's nothing to stop by hand.
	let seeds = $state<Set<string>>(new Set());
	let usenet = $state<Set<string>>(new Set()); // SABnzbd and NZBGet: no peers, nothing to share
	let error = $state('');
	let notice = $state('');
	let busy = $state('');
	let showDone = $state(false);
	// What the built-in downloader has that no download owns, and files in the download
	// folders no download uses: shown only when there are any
	let unlinked = $state<S['UnlinkedOut'][]>([]);
	let leftovers = $state<S['LeftoverOut'][]>([]);
	let filesOf = $state<{ id: string; name: string } | null>(null);
	// Better copies found while Look for upgrades is Ask first: waiting for a yes
	let offers = $state<S['UpgradeOfferOut'][]>([]);
	let pickedOffers = $state<Set<string>>(new Set());
	const chosenOffers = $derived(offers.filter((o) => pickedOffers.has(o.id)));
	const allOffersPicked = $derived(offers.length > 0 && chosenOffers.length === offers.length);
	let showAllLeft = $state(false);
	const SHOWN = 8;
	let scanned = 0; // (when the download folders were last walked for leftovers)

	async function load() {
		try {
			let clients: S['ClientOut'][];
			// (leftovers: a walk through the folders, so now and then, not every two seconds)
			const scan = Date.now() - scanned >= 30_000;
			if (scan) scanned = Date.now();
			let left: S['LeftoverOut'][] | null;
			[downloads, imports, clients, unlinked, left, offers] = await Promise.all([
				get<Download[]>('/downloads'),
				get<S['ImportOut'][]>('/imports'),
				get<S['ClientOut'][]>('/download-clients'),
				get<S['UnlinkedOut'][]>('/downloads/unlinked'),
				scan ? get<S['LeftoverOut'][]>('/downloads/leftovers') : Promise.resolve(null),
				get<S['UpgradeOfferOut'][]>('/upgrades')
			]);
			if (left) leftovers = left;
			// (those no longer waiting drop out of the selection)
			const waiting = new Set(offers.map((o) => o.id));
			if ([...pickedOffers].some((id) => !waiting.has(id))) pickedOffers = new Set([...pickedOffers].filter((id) => waiting.has(id)));
			seeds = new Set(clients.filter((c) => c.policy.seed).map((c) => c.id));
			usenet = new Set(clients.filter((c) => c.kind === 'sabnzbd' || c.kind === 'nzbget').map((c) => c.id));
			error = '';
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}

	// reloaded when a download, import or grab changes (a burst once); while one is
	// downloading, every few seconds anyway for its speeds and peers, which change all the time
	$effect(() => {
		load();
		return liveReload(['download.*', 'import.*', 'release.grabbed', 'upgrade.*', 'file.*', 'title.removed'], load, {
			fallbackMs: 2000,
			settleMs: 500,
			backupMs: () => (downloads?.some((d) => d.status === 'downloading') ? 5000 : 60_000)
		});
	});

	async function act(key: string, fn: () => Promise<unknown>) {
		busy = key;
		try {
			await fn();
			scanned = 0; // (what's left may have changed)
			await load();
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = '';
		}
	}

	async function remove(d: Download) {
		const active = ['queued', 'downloading', 'paused'].includes(d.status);
		const msg = active
			? tx.stop_remove_confirm(d.name)
			: d.imported_as === 'in_place'
				? tx.stop_seeding_in_place(d.name, d.imported_to)
				: d.imported_to
					? tx.stop_seeding_files_deleted(d.name, d.save_path ?? tx.the_download_folder, d.imported_to, d.imported_as === 'hardlink')
					: tx.stop_seeding_not_imported(d.name);
		if (!(await ask(msg, active ? tx.stop_and_remove : tx.stop_seeding, true))) return;
		// an Other download (no title): its finished files are the only copy, so they stay
		const keep = !active && !d.in_library;
		act(d.id, () => del(`/downloads/${d.id}`, { delete_data: !keep, blocklist: active && d.in_library }));
	}

	async function again(d: Download) {
		if (!(await ask(tx.download_again_confirm(d.name), tx.download_again))) return;
		act(d.id, async () => {
			const r = await post<{ searching: number; skipped: string[] }>(`/downloads/${d.id}/download-again`);
			notice = r.searching
				? tx.searching_for_again(d.name)
				: tx.not_searched(r.skipped.join('; ') || tx.nothing_to_search_for);
		});
	}

	async function deleteFiles(d: Download) {
		const only = !d.in_library || !d.imported_to;
		if (!(await ask(tx.delete_download_files_confirm(d.name, only), tx.delete_download_files, true))) return;
		act(d.id, async () => {
			const r = await post<S['FilesDeletedOut']>(`/downloads/${d.id}/delete-files`);
			notice = tx.download_files_deleted(d.name, bytes(r.freed));
			if (r.failed.length) error = r.failed.join('\n');
		});
	}

	function check(d: Download) {
		act(d.id, async () => {
			await post(`/downloads/${d.id}/recheck`);
			notice = tx.checking_files_of(d.name);
		});
	}

	// first in the queue: the others keep their order after it
	function toTop(d: Download) {
		act(d.id, () => post('/downloads/reorder', { ids: [d.id, ...active.filter((x) => x.id !== d.id).map((x) => x.id)] }));
	}

	function pickOffer(id: string, on: boolean) {
		const next = new Set(pickedOffers);
		if (on) next.add(id);
		else next.delete(id);
		pickedOffers = next;
	}

	// Download (or dismiss) better copies: one, or every ticked one at once
	function answerOffers(list: S['UpgradeOfferOut'][], yes: boolean) {
		const ids = list.filter((o) => !yes || !o.busy).map((o) => o.id);
		if (!ids.length) return;
		act(yes ? 'confirm' : 'dismiss', async () => {
			if (yes) {
				const r = await post<S['ConfirmedOut']>('/upgrades/confirm', { ids });
				notice = tx.upgrades_confirmed(r.grabbed.length);
				if (r.failed.length) error = r.failed.join('\n');
			} else {
				const r = await post<S['DismissedOut']>('/upgrades/dismiss', { ids });
				notice = tx.upgrades_dismissed(r.dismissed);
			}
			pickedOffers = new Set([...pickedOffers].filter((id) => !ids.includes(id)));
		});
	}
	const offerName = (o: S['UpgradeOfferOut']) => (o.label ? `${o.title_name} · ${o.label}` : o.title_name);

	async function removeUnlinked(u: S['UnlinkedOut'], files: boolean) {
		if (!(await ask(tx.unlinked_remove_confirm(u.name, files), files ? tx.remove_with_files : tx.remove_keep_files, files))) return;
		act(u.info_hash, async () => {
			await post('/downloads/unlinked/remove', { client_id: u.client_id, info_hash: u.info_hash, delete_files: files });
			notice = tx.unlinked_removed(u.name);
		});
	}

	const leftoverTotal = $derived(leftovers.reduce((n, l) => n + l.size, 0));
	async function cleanLeftovers() {
		if (!leftovers.length) return;
		if (!(await ask(tx.clean_up_confirm(leftovers.length, bytes(leftoverTotal)), tx.clean_up, true))) return;
		act('clean', async () => {
			const r = await post<{ deleted: number; freed: number; failed: string[] }>('/downloads/leftovers/clean', {
				paths: leftovers.map((l) => l.path)
			});
			notice = tx.cleaned_up(r.deleted, bytes(r.freed));
			if (r.failed.length) error = r.failed.join('\n');
		});
	}

	// A finished download that's still in its client (sharing, paused, being checked):
	// stopping it removes the torrent, and its download-folder copy with it
	const inClient = (d: Download) => d.status === 'completed' && !!d.now && d.now !== 'gone';
	const sharing = (d: Download) => d.status === 'completed' && d.now === 'seeding';
	const finishedMenu = (d: Download): RowItem[] => [
		sharing(d) && { label: tx.pause_seeding, run: () => act(d.id, () => post(`/downloads/${d.id}/pause`)) },
		d.status === 'completed' && d.now === 'paused' && !d.seeded_at && { label: tx.resume_seeding, run: () => act(d.id, () => post(`/downloads/${d.id}/resume`)) },
		inClient(d) && !sharing(d) && { label: tx.stop_seeding, run: () => remove(d) },
		'-',
		inClient(d) && { label: tx.check_files, run: () => check(d) },
		(inClient(d) || d.files_left) && { label: tx.show_files, run: () => (filesOf = { id: d.id, name: d.name }) },
		'-',
		d.files_left && { label: tx.delete_download_files, danger: true, run: () => deleteFiles(d) }
	];
	const activeMenu = (d: Download): RowItem[] => [
		active[0]?.id !== d.id && { label: tx.move_to_top, run: () => toTop(d) },
		'-',
		d.live && d.size != null && { label: tx.check_files, run: () => check(d) },
		d.size != null && { label: tx.show_files, run: () => (filesOf = { id: d.id, name: d.name }) }
	];

	const LABEL: Record<string, string> = $derived({
		queued: tx.dl_queued,
		downloading: tx.dl_downloading,
		paused: tx.dl_paused,
		completed: tx.dl_seeding,
		failed: tx.dl_failed,
		removed: tx.dl_removed
	});
	const tone = (d: Download) =>
		d.status === 'failed' ? 'error' : d.status === 'completed' ? 'ok' : d.status === 'paused' ? '' : 'info';
	const active = $derived((downloads ?? []).filter((d) => ['queued', 'downloading', 'paused'].includes(d.status)));
	// finished (or failed, removed): the newest first, by when it finished (else when it
	// last changed: a failed one's start)
	const finishedAt = (d: Download) => Date.parse(d.completed_at ?? d.removed_at ?? d.started_at ?? d.created_at ?? '') || 0;
	const done = $derived(
		(downloads ?? []).filter((d) => !['queued', 'downloading', 'paused'].includes(d.status)).sort((a, b) => finishedAt(b) - finishedAt(a))
	);
	const attention = $derived(imports.filter((i) => i.status === 'needs_attention'));
	// Finished is "Downloaded", whatever happened to the file since (it may have been moved),
	// with what its client is doing with it now: still sharing it, paused, checking it. (The
	// downloader's own word, not the row's: a row that said "stopped" while its torrent
	// shared on kept its copy for good.)
	const seeding = (d: Download) =>
		d.status === 'completed' && (d.now ? d.now === 'seeding' : !d.seeded_at && seeds.has(d.client_id ?? ''));
	const label = (d: Download) => {
		if (!d.completed_at) return LABEL[d.status] ?? d.status;
		if (seeding(d)) return tx.downloaded_seeding;
		if (d.now === 'paused' && !d.seeded_at) return tx.downloaded_paused;
		if (d.now === 'checking' || d.now === 'downloading' || d.now === 'metadata') return tx.checking_files_now;
		if (d.now === 'error') return tx.downloader_error;
		return tx.downloaded_word;
	};
	const doneTone = (d: Download) => (d.status === 'completed' && d.now === 'error' ? 'error' : tone(d));

	// Ticked downloads (the active list), for pausing, resuming or removing several at once.
	let picked = $state<Set<string>>(new Set());
	$effect(() => {
		// a download that finished or went away drops out of the selection
		const live = new Set(active.map((d) => d.id));
		if ([...picked].some((id) => !live.has(id))) picked = new Set([...picked].filter((id) => live.has(id)));
	});
	const chosen = $derived(active.filter((d) => picked.has(d.id)));
	const allPicked = $derived(active.length > 0 && chosen.length === active.length);

	function pick(id: string, on: boolean) {
		const next = new Set(picked);
		if (on) next.add(id);
		else next.delete(id);
		picked = next;
	}

	// Ticked finished downloads: those still in their client (to stop) or with a copy
	// left in the download folder (to delete)
	const pickable = (d: Download) => inClient(d) || d.files_left;
	let pickedDone = $state<Set<string>>(new Set());
	$effect(() => {
		const can = new Set(done.filter(pickable).map((d) => d.id));
		if ([...pickedDone].some((id) => !can.has(id))) pickedDone = new Set([...pickedDone].filter((id) => can.has(id)));
	});
	const chosenDone = $derived(done.filter((d) => pickedDone.has(d.id)));
	const toStop = $derived(chosenDone.filter(inClient));
	const toDelete = $derived(chosenDone.filter((d) => d.files_left));

	function pickDone(id: string, on: boolean) {
		const next = new Set(pickedDone);
		if (on) next.add(id);
		else next.delete(id);
		pickedDone = next;
	}

	async function batchDone(what: 'stop' | 'delete') {
		const list = what === 'stop' ? toStop : toDelete;
		if (!list.length) return;
		if (!(await ask(what === 'stop' ? tx.stop_seeding_n_confirm(list.length) : tx.delete_files_n_confirm(list.length), what === 'stop' ? tx.stop_seeding : tx.delete_download_files, true)))
			return;
		busy = 'batch';
		const failed: string[] = [];
		try {
			for (const d of list) {
				try {
					// (an Other download, with no title: its finished files are the only copy, so stopping keeps them)
					if (what === 'stop') await del(`/downloads/${d.id}`, { delete_data: d.in_library, blocklist: false });
					else await post(`/downloads/${d.id}/delete-files`);
				} catch (e) {
					failed.push(`${d.name}: ${e instanceof ApiError ? e.message : String(e)}`);
				}
			}
			error = failed.length ? tx.not_done_for(failed.length, failed.join('; ')) : '';
			pickedDone = new Set();
			scanned = 0;
			await load();
		} finally {
			busy = '';
		}
	}

	async function batch(what: 'pause' | 'resume' | 'remove') {
		const list = chosen.filter((d) =>
			what === 'pause' ? d.status !== 'paused' : what === 'resume' ? d.status === 'paused' : true
		);
		if (list.length === 0) return;
		const n = list.length === 1 ? '1 download' : `${list.length} downloads`;
		if (
			what === 'remove' &&
			!(await ask(
				`Stop and remove ${n}?\n\nTheir data is deleted and each release is blocklisted, so another one is searched for.`,
				'Stop and remove',
				true
			))
		)
			return;
		busy = 'batch';
		const failed: string[] = [];
		try {
			for (const d of list) {
				try {
					if (what === 'remove') await del(`/downloads/${d.id}`, { delete_data: true, blocklist: true });
					else await post(`/downloads/${d.id}/${what}`);
				} catch (e) {
					failed.push(`${d.name}: ${e instanceof ApiError ? e.message : String(e)}`);
				}
			}
			error = failed.length ? tx.not_done_for(failed.length, failed.join('; ')) : '';
			notice = failed.length ? '' : (what === 'pause' ? tx.batch_paused : what === 'resume' ? tx.batch_resumed : tx.batch_removed)(n);
			if (what === 'remove') picked = new Set();
			await load();
		} finally {
			busy = '';
		}
	}
	// what no download owns: folded to one line, unless it was linked to (a health notice)
	let unlinkedOpen = $state(typeof location !== 'undefined' && location.hash === '#unlinked');
</script>

<!-- a download's name: its title's page in the library, when it's for one (Other downloads,
     with no title: just the name) -->
{#snippet named(name: string, titleId: string | null | undefined)}
	{#if titleId}<a class="to-title" href="/title/{titleId}" title={tx.open_title_page(name)}>{name}</a>{:else}{name}{/if}
{/snippet}

<main>
	<div class="spread">
		<h1>{tx.queue}</h1>
		<div class="row" hidden={active.length === 0}>
			<button onclick={() => act('pause', () => post('/downloads/pause-all'))} disabled={!!busy || active.length === 0}>{tx.pause_all}</button>
			<button onclick={() => act('resume', () => post('/downloads/resume-all'))} disabled={!!busy || active.length === 0}>{tx.resume_all}</button>
		</div>
	</div>
	{#if error}<p class="notice error">{error}</p>{/if}
	{#if notice}<p class="notice">{notice}</p>{/if}

	{#each attention as i (i.download_id)}
		<div class="notice warn spread">
			<span><strong>{tx.import_needs_attention}</strong> {@render named(i.name, downloads?.find((d) => d.id === i.download_id)?.title_id)} — {srv(i.error)} {i.retry_at ? tx.retrying_in(ago(i.retry_at)) : ''}</span>
			<button onclick={() => act(i.download_id, () => post(`/imports/${i.download_id}/retry`))} disabled={!!busy}>{tx.retry_now}</button>
		</div>
	{/each}

	<!-- only when there's something: better copies waiting for a yes (Ask first) -->
	{#if offers.length}
		<section class="card stack offers" id="upgrades">
			<h2>{tx.upgrades_to_confirm(offers.length)}</h2>
			<p class="small muted">{tx.upgrades_to_confirm_intro}</p>
			<div class="row offer-bar">
				<label class="inline check">
					<input
						type="checkbox"
						checked={allOffersPicked}
						indeterminate={chosenOffers.length > 0 && !allOffersPicked}
						onchange={(e) => (pickedOffers = e.currentTarget.checked ? new Set(offers.map((o) => o.id)) : new Set())}
						disabled={!!busy}
					/>
					{chosenOffers.length ? tx.n_selected(chosenOffers.length) : tx.select_all}
				</label>
				{#if chosenOffers.length}
					<button class="primary" onclick={() => answerOffers(chosenOffers, true)} disabled={!!busy || chosenOffers.every((o) => o.busy)}>{tx.download} ({chosenOffers.filter((o) => !o.busy).length})</button>
					<button onclick={() => answerOffers(chosenOffers, false)} disabled={!!busy}>{tx.dismiss} ({chosenOffers.length})</button>
					<button class="link small" onclick={() => (pickedOffers = new Set())} disabled={!!busy}>{tx.clear}</button>
				{/if}
			</div>
			<ul class="plain">
				{#each offers as o (o.id)}
					<li class:picked={pickedOffers.has(o.id)}>
						<label class="inline check what">
							<input type="checkbox" aria-label={tx.select(offerName(o))} checked={pickedOffers.has(o.id)} onchange={(e) => pickOffer(o.id, e.currentTarget.checked)} disabled={!!busy} />
							<span class="offer-text">
								<strong>{@render named(offerName(o), o.title_id)}</strong>
								<span class="small">{o.have ? tx.upgrade_from_to(o.have, o.quality) : o.quality}{o.size ? ` · ${bytes(o.size)}` : ''}</span>
								<span class="small muted release">{o.release_title}{o.indexer ? ` · ${o.indexer}` : ''} · {ago(o.found_at)}</span>
							</span>
						</label>
						<div class="row">
							<button class="small primary" onclick={() => answerOffers([o], true)} disabled={!!busy || o.busy} title={o.busy ? tx.upgrade_busy_hint : undefined}>{tx.download}</button>
							<button class="small" onclick={() => answerOffers([o], false)} disabled={!!busy}>{tx.dismiss}</button>
						</div>
					</li>
				{/each}
			</ul>
		</section>
	{/if}

	{#if downloads === null}
		<p class="muted">{tx.loading}</p>
	{:else if active.length === 0}
		<p class="empty card">{tx.nothing_downloading_what_you_add_is}</p>
	{:else}
		<div class="row selectbar">
			<label class="inline check">
				<input
					type="checkbox"
					checked={allPicked}
					indeterminate={chosen.length > 0 && !allPicked}
					onchange={(e) => (picked = e.currentTarget.checked ? new Set(active.map((d) => d.id)) : new Set())}
					disabled={!!busy}
				/>
				{chosen.length ? tx.n_selected(chosen.length) : tx.select_all}
			</label>
			{#if chosen.length}
				<button onclick={() => batch('pause')} disabled={!!busy || !chosen.some((d) => d.status !== 'paused')}>{tx.pause}</button>
				<button onclick={() => batch('resume')} disabled={!!busy || !chosen.some((d) => d.status === 'paused')}>{tx.resume}</button>
				<button class="danger" onclick={() => batch('remove')} disabled={!!busy}>{tx.remove}</button>
				<button class="link small" onclick={() => (picked = new Set())} disabled={!!busy}>{tx.clear}</button>
			{/if}
		</div>
		<div class="stack">
			{#each active as d (d.id)}
				<div class="card stack item" class:picked={picked.has(d.id)}>
					<div class="spread">
						<label class="inline check name">
							<input
								type="checkbox"
								aria-label={tx.select(d.name)}
								checked={picked.has(d.id)}
								onchange={(e) => pick(d.id, e.currentTarget.checked)}
								disabled={!!busy}
							/>
							<strong>{@render named(d.name, d.title_id)}</strong>
							{#if !d.in_library}<span class="badge">{tx.not_in_your_library}</span>{/if}
						</label>
						<div class="row">
							<span class="badge {tone(d)}">{label(d)}</span>
							<!-- (kept together: on a phone the menu doesn't wrap onto a line by itself) -->
							<span class="buttons">
								{#if d.status === 'paused'}
									<button onclick={() => act(d.id, () => post(`/downloads/${d.id}/resume`))} disabled={!!busy}>{tx.resume}</button>
								{:else}
									<button onclick={() => act(d.id, () => post(`/downloads/${d.id}/pause`))} disabled={!!busy}>{tx.pause}</button>
								{/if}
								<button class="danger" onclick={() => remove(d)} disabled={!!busy}>{tx.remove}</button>
								<RowMenu items={activeMenu(d)} disabled={!!busy} />
							</span>
						</div>
					</div>
					<div class="progress" aria-label={tx.progress}><div style="width: {Math.round(d.progress * 100)}%"></div></div>
					<div class="row small muted dots">
						<span>{tx.of(Math.floor(d.progress * 100), bytes(d.size))}</span>
						{#if d.live}
							<span>↓ {rate(d.live.download_rate)}</span>
							<span>↑ {rate(d.live.upload_rate)}</span>
							{#if !usenet.has(d.client_id ?? '')}<span>{(d.live.seeds_total ?? 0) > d.live.seeds ? tx.seeds_of_peers(d.live.seeds, d.live.seeds_total, d.live.peers) : tx.seeds_peers(d.live.seeds, d.live.peers)}</span>{/if}
							{#if d.live.eta_seconds}<span>{tx.left(duration(d.live.eta_seconds))}</span>{/if}
						{/if}
						{#if d.stalls}<span>{tx.stalled(d.stalls)}</span>{/if}
					</div>
					{#if d.waiting}<div class="small warn-text">{srv(d.waiting)}</div>{/if}
					<div class="small muted">
						{tx.saving_to} {#if d.save_path}<Path path={d.save_path} />{:else}{tx.the_client_s_own_folder}{/if}
					</div>
				</div>
			{/each}
		</div>
	{/if}

	{#if done.length}
	<h2>
		<button class="link" onclick={() => (showDone = !showDone)}>
			{tx.finished(showDone ? '▾' : '▸', done.length)}
		</button>
	</h2>
	{#if showDone}
		{#if chosenDone.length}
			<div class="row selectbar done-bar">
				<span class="small">{tx.n_selected(chosenDone.length)}</span>
				{#if toStop.length}<button onclick={() => batchDone('stop')} disabled={!!busy}>{tx.stop_seeding} ({toStop.length})</button>{/if}
				{#if toDelete.length}<button class="danger" onclick={() => batchDone('delete')} disabled={!!busy}>{tx.delete_download_files} ({toDelete.length})</button>{/if}
				<button class="link small" onclick={() => (pickedDone = new Set())} disabled={!!busy}>{tx.clear}</button>
			</div>
		{/if}
		<div class="card table-wrap">
			<table class="finished">
				<thead><tr><th class="pick"></th><th>{tx.name}</th><th>{tx.status}</th><th>{tx.size}</th><th>{tx.ratio}</th><th>{tx.finished_2}</th><th></th></tr></thead>
				<tbody>
					{#each done as d (d.id)}
						<tr class:picked={pickedDone.has(d.id)}>
							<td class="pick">
								{#if pickable(d)}
									<input
										type="checkbox"
										aria-label={tx.select(d.name)}
										checked={pickedDone.has(d.id)}
										onchange={(e) => pickDone(d.id, e.currentTarget.checked)}
										disabled={!!busy}
									/>
								{/if}
							</td>
							<td class="name">
								{@render named(d.name, d.title_id)}
								{#if !d.in_library}<span class="badge">{tx.not_in_your_library}</span>{/if}
								{#if d.save_path && d.imported_as !== 'in_place'}<div class="small muted">{tx.downloaded_to} <Path path={d.save_path} /></div>{/if}
								{#if d.copying != null}<div class="small" role="status">{tx.copying_to_library(Math.floor(d.copying * 100))}</div>{/if}
								{#if d.imported_to}
									<div class="small muted">
										{tx.imported_to} <Path path={d.imported_to} />
										{#if d.imported_as === 'copy'}<span
												class="badge warn"
												title={tx.a_second_full_copy_the_library}
												>{tx.copy}</span
											>{/if}
									</div>
								{/if}
								{#if d.error}<div class="small err">{d.error}</div>{/if}
							</td>
							<td class="status">
								<span class="badge {doneTone(d)}">{label(d)}</span>
								{#if d.files_left}<span class="badge warn" title={tx.files_left_hint}>{tx.files_left}</span>{/if}
							</td>
							<td class="size">{bytes(d.size)}</td>
							<td class="ratio" data-label={tx.ratio}>{usenet.has(d.client_id ?? '') ? '—' : (d.ratio?.toFixed(2) ?? '—')}</td>
							<td class="when muted small">{ago(d.completed_at ?? d.removed_at)}</td>
							<td class="actions">
								<div class="row">
									{#if seeding(d)}
										<button class="small" onclick={() => remove(d)} disabled={!!busy}>{tx.stop_seeding}</button>
									{/if}
									{#if d.in_library && (d.completed_at || d.status === 'failed')}
										<button class="small" onclick={() => again(d)} disabled={!!busy}>{tx.download_again}</button>
									{/if}
									<RowMenu items={finishedMenu(d)} disabled={!!busy} />
								</div>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
	{/if}

	<!-- only when there's something: what no download owns -->
	{#if unlinked.length || leftovers.length}
		<!-- one line saying what and how much (Clean up right there); open for the list -->
		<section class="card stack unlinked" id="unlinked">
			<div class="row unlinked-line">
				<button type="button" class="link unlinked-toggle" aria-expanded={unlinkedOpen} onclick={() => (unlinkedOpen = !unlinkedOpen)}>{unlinkedOpen ? '▾' : '▸'} <strong>{tx.unlinked_heading}</strong></button>
				<span class="small muted">{[unlinked.length ? `${tx.in_the_downloader}: ${unlinked.length}` : '', leftovers.length ? `${tx.leftover_downloads}: ${tx.leftovers_total(leftovers.length, bytes(leftoverTotal))}` : ''].filter(Boolean).join(' · ')}</span>
				{#if leftovers.length && !unlinkedOpen}<button class="small danger" onclick={cleanLeftovers} disabled={!!busy}>{tx.clean_up}</button>{/if}
			</div>
			{#if unlinkedOpen}
			<p class="small muted">{tx.not_linked_intro}</p>
			{#if unlinked.length}
				<h3>{tx.in_the_downloader}</h3>
				<ul class="plain">
					{#each unlinked as u (u.client_id + u.info_hash)}
						<li>
							<div class="what">
								<strong>{u.name}</strong>
								<div class="small muted">
									{bytes(u.size)} · {Math.floor(u.progress * 100)}%{#if u.save_path}{' · '}<Path path={u.save_path} />{/if}
								</div>
								{#if !u.can_delete_files}<div class="small muted">{tx.in_library_files_stay}</div>{/if}
							</div>
							<div class="row">
								<button class="small" onclick={() => removeUnlinked(u, false)} disabled={!!busy}>{tx.remove_keep_files}</button>
								{#if u.can_delete_files}
									<button class="small danger" onclick={() => removeUnlinked(u, true)} disabled={!!busy}>{tx.remove_with_files}</button>
								{/if}
							</div>
						</li>
					{/each}
				</ul>
			{/if}
			{#if leftovers.length}
				<h3>{tx.leftover_downloads}</h3>
				<p class="small muted">{tx.leftovers_intro}</p>
				<ul class="plain left">
					{#each showAllLeft ? leftovers : leftovers.slice(0, SHOWN) as l (l.path)}
						<li><span class="what"><Path path={l.path} /></span> <span class="muted small">{bytes(l.size)}</span></li>
					{/each}
				</ul>
				{#if leftovers.length > SHOWN}
					<button class="link small more" onclick={() => (showAllLeft = !showAllLeft)}>{showAllLeft ? tx.show_fewer : tx.show_all_n(leftovers.length)}</button>
				{/if}
				<div class="row">
					<button class="danger" onclick={cleanLeftovers} disabled={!!busy}>{tx.clean_up}</button>
					<span class="small muted">{tx.leftovers_total(leftovers.length, bytes(leftoverTotal))}</span>
				</div>
			{/if}
			{/if}
		</section>
	{/if}

	<DownloadFilesDialog download={filesOf} onclose={() => (filesOf = null)} />
</main>

<style>
	/* plainly a link (a phone has no hover to show it): the link colour, underlined on
	   hover */
	.to-title {
		color: var(--accent);
		text-decoration: none;
	}
	.to-title:hover,
	.to-title:focus-visible {
		text-decoration: underline;
	}
	.warn-text {
		color: var(--warn, #d9a441);
	}
	.name {
		overflow-wrap: anywhere; /* long release names wrap, without splitting every word */
	}
	.item {
		gap: 0.5rem;
	}
	.item.picked {
		outline: 2px solid var(--accent, var(--ok));
		outline-offset: -1px;
	}
	.selectbar {
		align-items: center;
		gap: 0.5rem;
		margin-bottom: 0.6rem;
		/* the card's padding plus its border: "Select all" sits in the same column as
		   each download's box */
		padding: 0 calc(1rem + 1px);
		min-height: 2.25rem;
	}
	.check {
		display: flex;
		gap: 0.5rem;
		align-items: center;
	}
	.item .check {
		/* the name takes the row; on a narrow screen the buttons go under it */
		flex: 1 1 18rem;
		min-width: 0;
	}
	.err {
		color: var(--error);
	}
	.finished .pick {
		width: 1.75rem;
		padding-right: 0;
	}
	.finished tr.picked td {
		background: var(--surface-2);
	}
	.finished td.status .badge + .badge {
		margin-left: 0.3rem;
	}
	.done-bar {
		padding: 0 0.25rem;
	}
	.unlinked {
		margin-top: 1.5rem;
	}
	.offers {
		margin-bottom: 1.25rem;
	}
	.offers h2,
	.offers p {
		margin: 0;
	}
	.offers li.picked {
		outline: 2px solid var(--accent, var(--ok));
		outline-offset: 3px;
		border-radius: 4px;
	}
	.offers .check {
		align-items: flex-start;
	}
	.offers .check input {
		margin-top: 0.2rem;
	}
	.offer-text {
		display: flex;
		flex-direction: column;
		gap: 0.1rem;
		min-width: 0;
	}
	.offer-text .release {
		overflow-wrap: anywhere;
	}
	.offer-bar {
		align-items: center;
		gap: 0.5rem;
		min-height: 2.25rem;
	}
	.unlinked h3,
	.unlinked p {
		margin: 0;
	}
	.unlinked h3 {
		font-size: 0.95rem;
		margin-top: 0.4rem;
	}
	.plain {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.6rem;
	}
	.plain li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.4rem 0.75rem;
		min-width: 0;
	}
	.plain .what {
		flex: 1 1 16rem;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.left li {
		font-size: 0.85rem;
		gap: 0.2rem 0.75rem;
	}
	.more {
		justify-self: start;
	}
	/* a phone: each finished download a card, its name across the width, then its status,
	   size, ratio and when on one line, then its buttons (a table's narrow columns made
	   the name a letter or two wide) */
	@media (max-width: 640px) {
		.finished,
		.finished tbody,
		.finished tr,
		.finished td {
			display: block;
		}
		.finished thead {
			display: none;
		}
		.finished tr {
			display: flex;
			flex-wrap: wrap;
			align-items: center;
			gap: 0.35rem 0.75rem;
			padding: 0.75rem 0;
			border-bottom: 1px solid var(--border);
		}
		.finished tr:last-child {
			border-bottom: 0;
		}
		.finished td {
			padding: 0;
			border: 0;
		}
		.finished td.name {
			flex: 1 1 calc(100% - 2.5rem);
			min-width: 0;
		}
		.finished td.pick {
			width: auto;
			flex: none;
			align-self: flex-start;
			padding-top: 0.2rem;
		}
		.finished td.pick:empty {
			display: none;
		}
		.finished td.ratio::before {
			content: attr(data-label) ' ';
			color: var(--muted);
		}
		.finished td.actions {
			flex: 1 1 100%;
		}
		.finished td.actions:empty,
		.finished td.actions .row:empty {
			display: none;
		}
	}
	.buttons {
		display: inline-flex;
		gap: 0.5rem;
		align-items: center;
	}
	.link {
		border: 0;
		background: none;
		padding: 0;
		font: inherit;
		color: var(--text);
	}
	.unlinked-line {
		justify-content: space-between;
	}
	.unlinked-toggle {
		color: var(--text);
		text-decoration: none;
	}
</style>
