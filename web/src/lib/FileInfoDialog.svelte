<script lang="ts" module>
	import type { S } from './api.ts';
	// One file in the window: the file, what it's of ("E03 In Perpetuity", "Track 4"), the
	// release it came from (from the history) and what else it holds (a multi-episode file)
	export type FileEntry = {
		file: S['FileOut'];
		label?: string;
		release?: { title: string; indexer?: string | null; when?: string | null } | null;
		alsoHolds?: string;
	};
	// What the window shows: a movie's, an episode's or an item's file; a season's, an
	// album's or a whole title's (a summary, then each file, opened one at a time); the
	// releases still on their way; and files not tied to any row (a title's).
	export type FileInfoTab = {
		label?: string;
		entries: FileEntry[];
		summary?: string;
		downloading?: { release: string; grabId: string | null }[];
		different?: () => unknown;
	};
	// With versions, one tab each ("1080p", "2160p"): that version's files
	export type FileInfoAsk = FileInfoTab & {
		heading: string;
		others?: FileEntry[];
		plexUrl?: string | null;
		plexApp?: string;
		tabs?: FileInfoTab[];
	};
</script>

<script lang="ts">
	import { untrack } from 'svelte';
	// File info: what you have of something, so it's clear what's on disk: the file's name
	// and folder, its size, quality, picture, sound, subtitles and length, and the release
	// it came from; or, while it's on its way, the release and how far along it is.
	import { tx, i18n } from '#lib/i18n/index.svelte.ts';
	import { ago, bytes, duration, get } from './api.ts';

	let {
		info,
		busy = false,
		paths,
		linkWords,
		onDelete,
		onclose
	}: {
		info: FileInfoAsk | null;
		busy?: boolean;
		paths: (f: S['FileOut']) => string;
		linkWords: Record<string, string>;
		onDelete: (f: S['FileOut']) => unknown;
		onclose: () => void;
	} = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let live = $state<S['DownloadOut'][]>([]);
	let copied = $state('');
	let tab = $state(0);
	let asked: FileInfoAsk | null = null;
	const cur = $derived<FileInfoTab | null>(info ? (info.tabs?.[tab] ?? info) : null);

	$effect(() => {
		const a = info;
		if (a !== asked) {
			asked = a;
			tab = 0;
		}
		if (!a) {
			if (dialog?.open) dialog.close();
			return;
		}
		// set up once per window: nothing the page refreshes may start it over
		untrack(() => {
			copied = '';
			live = [];
			if (dialog && !dialog.open) dialog.showModal();
			if (a.downloading?.length || a.tabs?.some((t) => t.downloading?.length)) {
				// how far along the releases on their way are (the queue's own numbers)
				get<S['DownloadOut'][]>('/downloads')
					.then((d) => {
						if (info === a) live = d;
					})
					.catch(() => {});
			}
		});
	});

	const single = $derived(!!cur && !cur.summary && cur.entries.length === 1);

	function folderOf(p: string): string {
		const i = Math.max(p.lastIndexOf('/'), p.lastIndexOf('\\'));
		return i > 0 ? p.slice(0, i + 1) : '';
	}
	function nameOf(p: string): string {
		return p.split(/[\\/]/).pop() ?? p;
	}
	function language(code: string): string {
		try {
			return new Intl.DisplayNames([i18n.lang], { type: 'language' }).of(code) ?? code;
		} catch {
			return code;
		}
	}
	const mi = (f: S['FileOut']) => (f.mediainfo ?? {}) as Record<string, any>;
	// codecs as people write them ("h265" -> "HEVC")
	const CODECS: Record<string, string> = {
		h264: 'H.264', avc: 'H.264', h265: 'HEVC', hevc: 'HEVC', av1: 'AV1', vp9: 'VP9', mpeg2video: 'MPEG-2', vc1: 'VC-1',
		eac3: 'E-AC3', ac3: 'AC3', truehd: 'TrueHD', dts: 'DTS', 'dts-hd ma': 'DTS-HD MA', aac: 'AAC', flac: 'FLAC',
		opus: 'Opus', mp3: 'MP3', vorbis: 'Vorbis', pcm_s16le: 'PCM', alac: 'ALAC'
	};
	const codec = (c: string) => CODECS[String(c).toLowerCase()] ?? c;
	// the release it came from: the history's, else the downloaded file's own name when the
	// library renamed it (a file that was already there, kept as it was, has none)
	function releaseName(e: FileEntry): string | null {
		if (e.release?.title) return e.release.title;
		const orig = e.file.original_name;
		return orig && orig !== nameOf(e.file.relative_path) ? orig : null;
	}
	function video(f: S['FileOut']): string {
		const m = mi(f);
		if (!m.width && !m.video_codec) return '';
		return [m.width && m.height ? `${m.width}×${m.height}` : '', m.video_codec ? codec(m.video_codec) : '', ...(m.hdr ?? [])].filter(Boolean).join(' · ');
	}
	function audio(f: S['FileOut']): string {
		const m = mi(f);
		const codecs = [(m.audio_codecs ?? []).map(codec).join(', '), m.audio_channels ?? ''].filter(Boolean).join(' ');
		const langs = (m.audio_languages ?? []).map(language).join(', ');
		return [codecs, langs].filter(Boolean).join(' · ');
	}
	function subtitles(f: S['FileOut']): string {
		const inside = ((mi(f).subtitle_languages ?? []) as string[]).map((c) => `${language(c)} (${tx.embedded})`);
		const beside = (f.sidecars ?? []).map((sc) => {
			const code = sc.suffix.split('.')[0];
			const name = /^[a-z]{2,3}(-[a-z]{2})?$/i.test(code) ? language(code) : sc.suffix;
			return `${name} (.${sc.suffix}, ${tx.from_plugin(sc.plugin)})`;
		});
		return [...inside, ...beside].join(' · ');
	}
	function progress(d: { release: string; grabId: string | null }): string {
		const x = live.find((l) => (d.grabId && l.grab_id === d.grabId) || l.name === d.release);
		if (!x || x.status === 'queued') return tx.waiting_to_download;
		const pct = `${Math.round((x.progress ?? 0) * 100)}%`;
		const eta = x.live?.eta_seconds;
		return eta ? `${pct} · ${tx.time_left(duration(eta))}` : pct;
	}
	async function copy(text: string, key: string, el: HTMLElement | null) {
		try {
			await navigator.clipboard.writeText(text);
			copied = key;
		} catch {
			// no clipboard here: the path selected, to copy by hand
			if (el) {
				const r = document.createRange();
				r.selectNodeContents(el);
				const sel = window.getSelection();
				sel?.removeAllRanges();
				sel?.addRange(r);
			}
		}
	}
	const close = () => dialog?.close();
</script>

{#snippet details(e: FileEntry)}
	{@const f = e.file}
	{@const full = paths(f)}
	<div class="file">
		<div class="fname">{nameOf(full)}</div>
		<div class="folder">
			<code>{folderOf(full)}</code>
			<button class="link small" onclick={(ev) => copy(full, f.id, (ev.currentTarget as HTMLElement).previousElementSibling as HTMLElement)}>
				{copied === f.id ? tx.path_copied : tx.copy_path}
			</button>
		</div>
		<dl>
			<dt>{tx.size}</dt><dd>{bytes(f.size)}</dd>
			<dt>{tx.quality}</dt><dd>{f.quality.name}{f.custom_format_score ? ` (${f.custom_format_score > 0 ? '+' : ''}${f.custom_format_score})` : ''}</dd>
			{#if video(f)}<dt>{tx.video}</dt><dd>{video(f)}</dd>{/if}
			{#if audio(f)}<dt>{tx.audio}</dt><dd>{audio(f)}</dd>{/if}
			{#if subtitles(f)}<dt>{tx.subtitles}</dt><dd>{subtitles(f)}</dd>{/if}
			{#if mi(f).duration_seconds}<dt>{tx.length}</dt><dd>{duration(mi(f).duration_seconds)}</dd>{/if}
			{#if releaseName(e)}<dt>{tx.release}</dt><dd class="wrap">{releaseName(e)}</dd>{/if}
			{#if f.release_group}<dt>{tx.release_group}</dt><dd>{f.release_group}</dd>{/if}
			{#if e.release?.indexer}<dt>{tx.came_from}</dt><dd>{tx.downloaded_from(e.release.indexer, ago(e.release.when ?? f.imported_at))}</dd>{/if}
			<dt>{tx.in_library}</dt><dd>{tx.placed_how(f.link_mode ? (linkWords[f.link_mode] ?? f.link_mode) : '—', ago(f.imported_at))}</dd>
		</dl>
		{#if e.alsoHolds}<p class="also">{tx.also_holds(e.alsoHolds)}</p>{/if}
		<div class="file-acts"><button class="small danger" onclick={() => onDelete(f)} disabled={busy}>{tx.delete_file}</button></div>
	</div>
{/snippet}

{#snippet line(e: FileEntry)}
	<details class="entry">
		<summary>
			<span class="what">{e.label ?? nameOf(e.file.relative_path)}</span>
			<span class="facts">{e.file.quality.name} · {bytes(e.file.size)}</span>
		</summary>
		{@render details(e)}
	</details>
{/snippet}

<dialog class="file-info" bind:this={dialog} onclose={onclose} aria-labelledby="file-info-title">
	{#if info}
		<header>
			<h2 id="file-info-title">{info.heading}</h2>
			<button class="x" onclick={close} aria-label={tx.close} title={tx.close}>✕</button>
		</header>
		{#if info.tabs && info.tabs.length > 1}
			<div class="tabs" role="tablist">
				{#each info.tabs as t, i (i)}<button role="tab" aria-selected={tab === i} class:on={tab === i} onclick={() => (tab = i)}>{t.label}</button>{/each}
			</div>
		{/if}
		{#if cur?.summary}<p class="summary">{cur.summary}</p>{/if}
		{#each cur?.downloading ?? [] as d (d.release)}
			<div class="coming">
				<span class="badge">{tx.downloading}</span>
				<span class="wrap">{d.release}</span>
				<span class="facts">{progress(d)}</span>
			</div>
		{/each}
		{#if single && cur}
			{@render details(cur.entries[0])}
		{:else if cur?.entries.length}
			<div class="entries">{#each cur.entries as e (e.file.id)}{@render line(e)}{/each}</div>
		{:else if !cur?.downloading?.length && !cur?.summary && !info.others?.length}
			<p class="summary">{tx.no_files_yet}</p>
		{/if}
		{#if info.others?.length}
			<h3>{tx.other_files}</h3>
			<p class="hint">{tx.other_files_hint}</p>
			<div class="entries">{#each info.others as e (e.file.id)}{@render line(e)}{/each}</div>
		{/if}
		{#if info.plexUrl || cur?.different}
			<footer>
				{#if info.plexUrl}<a class="button small" href={info.plexUrl} target="_blank" rel="noreferrer">{tx.open_in_2(info.plexApp || 'Plex')}</a>{/if}
				{#if cur?.different}<button class="small" onclick={() => (cur?.different?.(), close())} disabled={busy}>{tx.download_a_different_release}</button>{/if}
			</footer>
		{/if}
	{/if}
</dialog>

<style>
	dialog.file-info {
		width: min(40rem, calc(100vw - 2rem));
		padding: 0;
	}
	header {
		position: sticky;
		top: 0;
		z-index: 1;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 1rem;
		padding: 0.8rem 0.8rem 0.6rem 1rem;
		background: var(--surface);
		border-bottom: 1px solid var(--border);
	}
	h2 {
		margin: 0;
		font-size: 1.1rem;
		overflow-wrap: anywhere;
	}
	h3 {
		margin: 1rem 1rem 0.2rem;
		font-size: 0.95rem;
	}
	.x {
		flex: none;
		width: 2rem;
		height: 2rem;
		padding: 0;
		border: 0;
		border-radius: 50%;
		background: none;
		color: var(--muted);
		font-size: 1rem;
	}
	.x:hover {
		background: var(--surface-2);
		color: var(--text);
	}
	.tabs {
		display: flex;
		flex-wrap: wrap;
		gap: 0.35rem;
		padding: 0.75rem 1rem 0;
	}
	.tabs button {
		padding: 0.25rem 0.8rem;
		border-radius: 999px;
		font-size: 0.85rem;
		min-height: 0;
	}
	.tabs button.on {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--accent-text);
	}
	.summary,
	.hint {
		margin: 0;
		padding: 0.75rem 1rem 0;
	}
	.hint {
		padding-top: 0;
		color: var(--muted);
		font-size: 0.82rem;
	}
	.coming {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0.3rem 0.6rem;
		margin: 0.75rem 1rem 0;
		padding: 0.6rem 0.75rem;
		border-radius: var(--radius);
		background: var(--info-bg);
		font-size: 0.88rem;
	}
	.facts {
		color: var(--muted);
		font-size: 0.82rem;
		white-space: nowrap;
	}
	.wrap {
		overflow-wrap: anywhere;
	}
	.file {
		padding: 0.8rem 1rem 0.9rem;
	}
	.fname {
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	.folder {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0.2rem 0.6rem;
		margin-top: 0.2rem;
	}
	.folder code {
		font-size: 0.78rem;
		color: var(--muted);
		overflow-wrap: anywhere;
		min-width: 0;
	}
	dl {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr);
		gap: 0.3rem 1rem;
		margin: 0.8rem 0 0;
		font-size: 0.88rem;
	}
	dt {
		color: var(--muted);
	}
	dd {
		margin: 0;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.also {
		margin: 0.6rem 0 0;
		color: var(--muted);
		font-size: 0.85rem;
	}
	.file-acts {
		margin-top: 0.8rem;
	}
	.entries {
		margin-top: 0.75rem;
	}
	.entry {
		border-top: 1px solid var(--border);
	}
	.entry summary {
		display: flex;
		justify-content: space-between;
		align-items: baseline;
		gap: 0.75rem;
		padding: 0.55rem 1rem;
		cursor: pointer;
	}
	.entry summary .what {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.entry[open] summary {
		background: var(--surface-2);
	}
	.entry .file {
		padding-top: 0.6rem;
	}
	footer {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
		padding: 0.75rem 1rem 0.9rem;
		border-top: 1px solid var(--border);
	}
	/* phones: label above value, the full width */
	@media (max-width: 480px) {
		dl {
			grid-template-columns: minmax(0, 1fr);
			gap: 0.05rem;
		}
		dd {
			margin-bottom: 0.4rem;
		}
	}
</style>
