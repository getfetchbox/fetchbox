<script lang="ts" module>
	// the last search's answer per type, so coming back to Add shows it again at once
	const lastHits = new Map<string, { q: string; hits: import('./api.ts').S['HitOut'][] }>();
	/** A type's search made elsewhere (Add's search of everything): shown again at once. */
	export function keepHits(kind: string, q: string, hits: import('./api.ts').S['HitOut'][]): void {
		lastHits.set(kind, { q, hits });
	}
	export type PluginAddEmbed = {
		open: import('./api.ts').S['HitOut']; // its dialog, on another page (a title's)
		folder?: string | null; // (the Library's Not in Fetchbox) the library folder it's in
		titleFolder?: string | null; // and its folder there: used, the files in it counted
		onclose: () => void;
		onadded: (titleId: string | null, name: string) => void; // (null: still being added)
	};
</script>

<script lang="ts">
	import { sameSearch } from './sameSearch.ts';
	import { untrack } from 'svelte';
	import { modalHistory } from './modalHistory.svelte.ts';
	import { page } from '$app/state';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { goto } from '$app/navigation';
	import { ApiError, get, post, type S } from './api.ts';
	import Cover from './Cover.svelte';
	import Blurb from './Blurb.svelte';
	import Related, { type RelatedPick } from './Related.svelte';
	import Trending from './Trending.svelte';
	import SearchBox from './SearchBox.svelte';
	import { rememberSearch } from './searchHistory.svelte.ts';
	import ResultCard from './ResultCard.svelte';
	import { addInBackground } from './addInBackground.ts';
	import OtherDownload, { type OtherPick } from './OtherDownload.svelte';
	import ChooseTitle, { type ChoosePick } from './ChooseTitle.svelte';
	import { statusOf } from './PosterCard.svelte';
	import { loadTitles } from './libraryIndex.ts';
	import Slides, { type Slide } from './Slides.svelte';
	import KeepField, { keepBody, type KeepChoice } from './KeepField.svelte';
	import FolderTest from './FolderTest.svelte';

	// Adding a title of a plugin's media kind (a comic series): the kind's own search, the
	// same clickable results and an Add dialog asking which of its items to want.
	let {
		kind,
		start = '',
		again = '',
		onsearched,
		nobox = false,
		embedded = null
	}: {
		nobox?: boolean; // (Add's box above its tabs searches: this type's own box not shown)
		kind: S['MediaKindOut'];
		start?: string; // a search to run, opening the one it names (a title page's link)
		again?: string; // a search to show again (coming back to Add): no dialog
		onsearched?: (text: string) => void; // (Add keeps it in its history entry)
		embedded?: PluginAddEmbed | null; // just the dialog, for this one
	} = $props();
	// Back closes the dialog (not the page); going to a title's page from it replaces it
	const mh = modalHistory('plugin-add');
	$effect(() => {
		const e = embedded;
		if (e)
			untrack(() => {
				pending = { ...e.open, byline: e.open.byline ?? '', facts: e.open.facts ?? [] };
				if (e.folder) folder = e.folder;
				ownPick = e.titleFolder ? 'use' : 'new';
			});
	});


	type Hit = S['HitOut'];
	let q = $state('');
	// opened with a search (a title page's related one): run it, and open the one it names
	let started = false;
	$effect(() => {
		if (!start || started) return;
		started = true;
		q = start;
		void search().then(() => {
			const h = hits?.find((r) => r.name === start);
			if (h && !h.title_id) pending = h;
		});
	});
	let hits = $state<Hit[] | null>(null);
	let searched = $state('');
	let busy = $state(false);
	let error = $state('');
	let pending = $state<Hit | null>(null);
	// each added title's state, for its card (In library, Missing, Downloading, Not monitored)
	let titles = $state(new Map<string, S['TitleOut']>());
	$effect(() => {
		loadTitles().then((t) => (titles = t)).catch(() => {});
	});
	const status = (id: string) => {
		const t = titles.get(id);
		return t ? statusOf(t) : { label: tx.chip_in_library, tone: 'acquired' };
	};
	let monitor = $state<'all' | 'future' | 'none'>('all');
	let keepFor = $state<KeepChoice>('forever'); // (a comic's, a book's: for some days, or good)
	// its library folder: the kind's (Settings), or another (a new one is made)
	let folders = $state<S['DestinationOut'][]>([]);
	let folder = $state('');
	$effect(() => {
		void kind.id;
		get<S['DestinationOut'][]>('/destinations')
			.then((all) => (folders = all.filter((d) => d.media_kind === kind.id)))
			.catch(() => {});
	});
	const kindFolder = $derived(folders.find((d) => d.is_default) ?? folders[0]);
	// the box shows the kind's folder (Settings) until you change it: one arriving after the
	// window opened fills it in too
	let followed = '';
	$effect(() => {
		const d = kindFolder?.path ?? '';
		untrack(() => {
			if (folder === followed) folder = d;
			followed = d;
		});
	});
	// its own folder, as movies' and shows': one already there (the Library's Not in
	// Fetchbox), a new one by the naming, or another named; new files go in it
	let ownPick = $state<'use' | 'new' | 'other'>('new');
	let ownOther = $state('');
	const ownChoice = () =>
		ownPick === 'use' && embedded?.titleFolder ? { title_folder: embedded.titleFolder } : ownPick === 'other' && ownOther.trim() ? { title_folder: ownOther.trim() } : {};
	const folderChoice = () => {
		const f = folder.trim();
		return f && f !== kindFolder?.path ? { folder: f } : {};
	};
	let adding = $state(false);
	let dialog = $state<HTMLDialogElement | null>(null);
	let seq = 0;
	const item = $derived(kind.levels[kind.levels.length - 1] ?? 'item');

	$effect(() => {
		void kind.id;
		findSeq++;
		found = null;
		hits = null;
		searched = '';
		error = '';
	});
	// coming back to Add: its search shown again (after the reset above: effects run in order)
	let shownAgain = false;
	$effect(() => {
		if (!again || shownAgain) return;
		shownAgain = true;
		untrack(() => {
			q = again;
			const kept = lastHits.get(kind.id);
			if (kept && kept.q === again) {
				hits = kept.hits;
				searched = again;
			} else void search();
		});
	});
	$effect(() => {
		if (pending && dialog && !dialog.open) {
			mh.opened();
			dialog.showModal();
		}
	});
	// Back pressed while it's open: closed
	$effect(() => mh.onBack(() => dialog?.close()));
	// the box emptied: back to Trending (a search still on its way is dropped)
	$effect(() => {
		if (q.trim()) return;
		seq++;
		hits = null;
		searched = '';
		busy = false;
	});

	async function search(e?: SubmitEvent) {
		e?.preventDefault();
		const text = q.trim();
		if (!text) return;
		const mine = ++seq;
		busy = true;
		error = '';
		// other words: the last search's results go at once (the same words: they stay)
		if (!sameSearch(text, searched)) {
			hits = null;
			searched = '';
		}
		findSeq++;
		found = null;
		finding = false;
		findError = '';
		try {
			const got = await get<Hit[]>(`/plugins/kinds/${kind.id}/search`, { q: text });
			if (mine !== seq) return;
			hits = got;
			searched = text;
			lastHits.set(kind.id, { q: text, hits: got });
			onsearched?.(text);
			rememberSearch(kind.id, text); // (its box lists it after)
		} catch (err) {
			if (mine === seq) error = err instanceof ApiError ? err.message : String(err);
		} finally {
			if (mine === seq) busy = false;
		}
	}

	// Not found, or not the one: the indexers searched for the words, as for every kind
	let found = $state<S['FoundOut'] | null>(null);
	let finding = $state(false);
	let findError = $state('');
	let otherPick = $state<OtherPick | null>(null);
	let choosing = $state<ChoosePick | null>(null); // "Not this?" on an indexer result
	let findSeq = 0;
	async function findIndexers(text: string) {
		const mine = ++findSeq;
		finding = true;
		findError = '';
		found = null;
		try {
			const r = await get<S['FoundOut']>('/releases/find', { q: text, kind: kind.id });
			if (mine === findSeq) found = r;
		} catch (err) {
			if (mine === findSeq) findError = err instanceof ApiError ? err.message : String(err);
		} finally {
			if (mine === findSeq) finding = false;
		}
	}
	const people = (i: S['FoundItem']) =>
		[i.downloading ? tx.n_downloading(i.downloading) : i.sharing ? tx.n_sharing(i.sharing) : '', [...new Set(i.qualities.map((t) => t.split('-').pop()))].slice(0, 2).join(' · ')]
			.filter(Boolean)
			.join(' · ');

	function pickRelated(p: RelatedPick) {
		const h = p.hit;
		if (!h) return;
		// (the page it's open on: just closed)
		if (h.title_id && page.url.pathname === `/title/${h.title_id}`) dialog?.close();
		else if (h.title_id) void mh.leave(`/title/${h.title_id}`);
		else pending = { ...h, byline: h.byline ?? '', facts: h.facts ?? [] };
	}

	async function add(e: SubmitEvent) {
		e.preventDefault();
		if (!pending) return;
		adding = true;
		error = '';
		try {
			const name = `${pending.name}${pending.year ? ` (${pending.year})` : ''}`;
			const done = await addInBackground(`/plugins/kinds/${kind.id}/titles`, { ref: pending.ref, monitor, ...keepBody(keepFor), ...folderChoice(), ...ownChoice() }, name, () => !!dialog?.open);
			if ('failed' in done) {
				error = done.failed || tx.couldnt_add(name);
				return;
			}
			if ('titleId' in done) {
				// on another page (a title's): stay there, told; here: its page (in place of
				// the dialog's Back entry: so first, then closed)
				if (embedded) embedded.onadded(done.titleId, name);
				else await mh.leave(`/title/${done.titleId}`);
				dialog?.close();
			} else if (embedded) {
				embedded.onadded(null, name);
				dialog?.close();
			}
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			adding = false;
		}
	}

	// Its pictures large, as slides: its cover, then its other covers (a comic's newest
	// issues', a book's editions'), asked for once its dialog is open; never waited for
	let viewing = $state<number | null>(null);
	let more = $state<S['SlideOut'][]>([]);
	$effect(() => {
		const p = pending;
		// set up once per window: its folder list arriving mustn't undo what you changed
		untrack(() => {
			more = [];
			viewing = null;
			keepFor = 'forever';
			folder = followed = kindFolder?.path ?? '';
			if (!p) return;
			get<S['SlideOut'][]>(`/plugins/kinds/${kind.id}/pictures`, { ref: p.ref })
				.then((got) => pending === p && (more = got))
				.catch(() => {});
		});
	});
	const slides = $derived.by((): Slide[] => {
		if (!pending) return [];
		const out: Slide[] = [];
		for (const [url, alt] of [[pending.poster_url, pending.name], ...more.map((m) => [m.url, [pending?.name, m.label].filter(Boolean).join(' ')])]) {
			if (url && !out.some((o) => o.url === url)) out.push({ url, alt: alt ?? '' });
		}
		return out.slice(0, 20);
	});

	function closed() {
		pending = null;
		mh.closed(); // (its Back entry off)
		embedded?.onclose();
		setTimeout(() => {
			const el = document.activeElement;
			if (el instanceof HTMLElement && el.classList.contains('pick')) el.blur();
		}, 0);
	}
</script>

{#if !embedded}
{#if nobox}
	{#if error && !pending}<p class="notice error small">{error}</p>{/if}
{:else}
<form class="card stack" onsubmit={search}>
	<div class="row">
		<SearchBox kind={kind.id} bind:value={q} placeholder={tx.search_by_name(kind.name)} label={tx.search} onpick={(x) => ((q = x), search())} />
		<button class="primary" disabled={!q.trim()}>{busy ? tx.searching_ellipsis : tx.search}</button>
	</div>
	{#if error && !pending}<p class="notice error small">{error}</p>{/if}
</form>
{/if}

{#if hits === null && busy}
	<p class="muted searching">{tx.searching_ellipsis}</p>
{:else if hits === null}
	<!-- before a search: what's downloaded most of this kind (its plugin's indexer
	     categories); a card opens the same dialog -->
	<Trending
		kind={kind.id}
		plural={tx.kind_titles(kind.name.toLowerCase())}
		statusOf={(id) => status(id)}
		onpick={(i) => {
			if (i.hit) pending = i.hit;
		}}
		ondownload={(p) => (otherPick = p)}
		onsearch={(text) => {
			q = text;
			search();
		}}
	/>
{/if}

{#if hits !== null}
	{#if hits.length === 0}
		<p class="empty">{tx.nothing_found_for(searched)}</p>
		{#if !found && !finding}
			<p class="find"><button type="button" onclick={() => findIndexers(searched)}>{tx.search_the_indexers_for(searched)}</button></p>
		{/if}
	{:else}
		<!-- the same cards as every kind's: its cover, name and year, who made it and facts,
		     what it's about -->
		<div data-poster-grid class="results">
			{#each hits as h (h.ref)}
				<ResultCard
					poster={h.poster_url}
					name={h.name}
					year={h.year}
					detail={[h.byline, ...(h.facts ?? [])].filter(Boolean).join(' · ') || null}
					status={h.title_id ? status(h.title_id) : null}
					overview={h.overview}
					href={h.title_id ? `/title/${h.title_id}` : null}
					chosen={pending?.ref === h.ref}
					onopen={() => (pending = h)}
					label={h.title_id ? tx.card_open_title(h.name, status(h.title_id).label.replace('✓ ', '')) : tx.add(h.name)}
				/>
			{/each}
		</div>
		{#if !found && !finding}
			<p class="find small muted">{tx.not_what_youre_looking_for} <button type="button" class="link small" onclick={() => findIndexers(searched)}>{tx.search_the_indexers}</button></p>
		{/if}
	{/if}
{/if}

<!-- what the indexers have for it, as every kind's: one Fetchbox recognises is added as
     usual, one it doesn't can be downloaded as it is -->
{#if finding || found || findError}
	<section class="found" aria-labelledby="plugin-found-title">
		<h2 class="group" id="plugin-found-title">{tx.from_your_indexers}</h2>
		{#if finding}
			<p class="muted small">{tx.searching_the_indexers}</p>
		{:else if findError}
			<p class="notice error small">{findError}</p>
		{:else if found}
			{#if found.failures.length}
				<p class="muted small">{tx.indexers_didnt_answer(found.failures.map((f) => f.indexer).join(', '))}</p>
			{/if}
			{#if !found.items.length}
				<p class="empty">{tx.nothing_on_your_indexers_for(searched)}</p>
			{:else}
				<div data-poster-grid class="results">
					{#each found.items as i (i.key)}
						{@const h = i.hit}
						{@const mine = i.title_id ?? h?.title_id}
						<ResultCard
							poster={h?.poster_url ?? i.poster_url}
							name={h?.name ?? i.name}
							year={h?.year ?? i.year}
							detail={i.detail}
							status={mine ? status(mine) : h ? null : { label: tx.not_identified_download_only, tone: 'other' }}
							stat={people(i)}
							overview={h?.overview ?? ''}
							href={mine ? `/title/${mine}` : null}
							onopen={() => (h ? (pending = { ...h, byline: h.byline ?? '', facts: h.facts ?? [] }) : (otherPick = { name: i.name, load: async () => ({ folder: found?.folder ?? null, releases: i.offered }) }))}
							action={{ label: h ? tx.not_this : tx.choose_the_title, run: () => (choosing = { kind: kind.id, key: i.key, name: h ? i.search : i.name, search: i.search, matched: !!h }) }}
							label={mine ? tx.card_open_title(h?.name ?? i.name, status(mine).label.replace('✓ ', '')) : h ? tx.add(h.name) : tx.card_download(i.name)}
						/>
					{/each}
				</div>
			{/if}
		{/if}
	</section>
{/if}
<OtherDownload pick={otherPick} onclose={() => (otherPick = null)} />
<ChooseTitle pick={choosing} onclose={() => (choosing = null)} onchosen={() => findIndexers(searched)} />
{/if}

<dialog class="add-dialog" bind:this={dialog} onclose={closed} oncancel={(e) => { e.preventDefault(); dialog?.close(); }} aria-labelledby="plugin-add-title">
	{#if pending}
		<div class="dialog-x-row"><button type="button" class="dialog-x" tabindex="-1" onclick={() => dialog?.close()} aria-label={tx.close} title={tx.close}>✕</button></div>
		<form class="stack" onsubmit={add}>
			<!-- its cover beside what it is, its description under its name (as every kind's) -->
			<div class="head">
				<button type="button" class="head-cover enlarge" onclick={() => (viewing = 0)} disabled={!slides.length} aria-label={tx.show_picture_larger}><Cover src={pending.poster_url} name={pending.name} width="var(--add-cover, 88px)" radius="6px" eager /></button>
				<div class="head-text">
					<h2 id="plugin-add-title">{tx.add_2(pending.name, pending.year ? ` (${pending.year})` : '')}</h2>
					{#if pending.byline || pending.facts?.length}<p class="small">{[pending.byline, ...(pending.facts ?? [])].filter(Boolean).join(' · ')}</p>{/if}
					{#if pending.overview}<Blurb text={pending.overview} small />{/if}
				</div>
			</div>
			<!-- the choices, set apart from what it is (as every kind's Add) -->
			<div class="settings stack">
			<label class="field">
				{tx.download}
				<select class="fit" bind:value={monitor}>
					<option value="all">{tx.every(item)}</option>
					<option value="future">{tx.only_new_s(item)}</option>
					<option value="none">{tx.nothing_yet_choose_later}</option>
				</select>
			</label>
			<label class="field">
				{tx.library_folder}
				<span class="folder-row">
					<input bind:value={folder} list="kind-folder-choices" spellcheck="false" autocomplete="off" />
					<FolderTest path={folder.trim() || (kindFolder?.path ?? '')} />
				</span>
				<datalist id="kind-folder-choices">
					{#each folders as d (d.id)}<option value={d.path}>{d.name}</option>{/each}
				</datalist>
				<span class="muted small">
					{#if !folder.trim() || folder.trim() === kindFolder?.path}
						{tx.the_folder_from_settings_it_follows(kindFolder?.name ?? kind.plural)}
					{:else if folders.some((d) => d.path === folder.trim())}
						{tx.one_of_your_library_folders}
					{:else}
						{tx.a_new_folder_it_s_created}
					{/if}
				</span>
			</label>
			<fieldset class="own">
				<legend>{tx.kind_folder(kind.name)}</legend>
				{#if embedded?.titleFolder}
					<label class="check">
						<input type="radio" name="own" value="use" bind:group={ownPick} />
						<span>{tx.use_existing} <strong>{embedded.titleFolder}</strong></span>
					</label>
				{/if}
				<label class="check">
					<input type="radio" name="own" value="new" bind:group={ownPick} />
					<span>{tx.new_folder} <span class="muted small">{tx.created_when_the_first_file_arrives}</span></span>
				</label>
				<label class="check">
					<input type="radio" name="own" value="other" bind:group={ownPick} />
					<span class="grow-row">{tx.other}
						<input class="grow" bind:value={ownOther} onfocus={() => (ownPick = 'other')} placeholder={tx.a_folder_name_in_there} spellcheck="false" aria-label={tx.other_folder_name} /></span>
				</label>
				<span class="muted small">{tx.new_files_go_into_this_folder}</span>
			</fieldset>
			<KeepField kind={kind.id} bind:value={keepFor} />
			</div>
			<Related kind={kind.id} noun={kind.name} pluginRef={pending.ref} statusOf={(id) => status(id)} onpick={pickRelated} />
			{#if error}<p class="notice error small">{error}</p>{/if}
			<div class="row foot">
				<span class="muted small confirm-note">{tx.nothing_is_added_or_downloaded_until(kind.name)}</span>
				<button type="button" onclick={() => dialog?.close()}>{adding ? tx.close : tx.cancel}</button>
				<button class="primary" disabled={adding}>{adding ? tx.adding_ellipsis : tx.add_plain}</button>
			</div>
		</form>
	{/if}
</dialog>

<Slides {slides} bind:at={viewing} />

<style>
	.searching {
		margin-top: 1rem;
	}
	/* the choices, set apart; the folder and its Test on one line; the note by the buttons
	   (as the other kinds' Add) */
	.settings {
		border-top: 1px solid var(--border);
		padding-top: 1rem;
		gap: 0.9rem;
	}
	select.fit {
		width: auto;
		max-width: 100%;
		justify-self: start;
	}
	.folder-row {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem;
	}
	.folder-row input {
		flex: 1;
		min-width: min(16rem, 100%);
	}
	.foot {
		align-items: center;
		justify-content: flex-end;
		border-top: 1px solid var(--border);
		padding-top: 0.9rem;
	}
	.confirm-note {
		margin-right: auto;
		flex: 1 1 14rem;
	}
	@media (max-width: 480px) {
		.confirm-note {
			flex-basis: 100%;
		}
	}
	.enlarge {
		padding: 0;
		border: 0;
		background: none;
		cursor: zoom-in;
		border-radius: 6px;
		align-self: start;
	}
	.enlarge:disabled {
		cursor: default;
		opacity: 1;
	}
	/* the cover beside what it is and what it's about; phones: beside its name only */
	.head {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		column-gap: 1rem;
		align-items: start;
	}
	.head-cover {
		grid-column: 1;
		grid-row: 1 / span 4;
	}
	.head-text {
		display: contents;
	}
	.head-text > :global(*) {
		grid-column: 2;
		margin: 0 0 0.3rem;
	}
	.head h2 {
		font-size: 1.15rem;
	}
	@media (max-width: 480px) {
		.head {
			--add-cover: 64px;
		}
		.head-cover {
			grid-row: 1;
		}
		.head-text > :global(:not(h2)) {
			grid-column: 1 / -1;
		}
		.head h2 {
			align-self: center;
		}
	}
	.results {
		display: grid;
		gap: 0.75rem;
		margin-top: 1rem;
	}
	.find {
		margin: 1rem 0 0;
	}
	h2.group {
		margin: 1.4rem 0 -0.4rem;
		font-size: 0.95rem;
		color: var(--muted);
	}
	.field {
		display: grid;
		gap: 0.3rem;
	}
	/* its own folder: as movies' and shows' (Add's dialog) */
	.own {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 0.4rem;
		border: 0;
		padding: 0;
		margin: 0;
		min-width: 0;
	}
	.own legend {
		padding: 0;
		margin-bottom: 0.3rem;
	}
	.own strong {
		overflow-wrap: anywhere;
	}
	.own .check {
		cursor: pointer;
	}
	.grow-row {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		flex: 1;
		min-width: 0;
	}
	.grow-row .grow {
		min-width: 0;
	}
</style>
