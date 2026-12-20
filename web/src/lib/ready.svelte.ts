// Downloadable marks: which titles can actually be downloaded now (a release in the top of
// their type's default quality list, passing the Download rules, with at least Fewest
// seeders). Read once for every poster on the page (GET /trending/downloadable: what the
// indexers' newest releases say, and titles checked lately), and one title checked when an
// admin opens it. Not known is no mark, never "not downloadable".
import { ago, get, type S } from './api.ts';
import { tx } from '#lib/i18n/index.svelte.ts';
import { isAdmin } from './signIn.ts';
import { session } from './session.svelte.ts';

export type Mark = S['Mark'];
type Kind = 'movie' | 'series' | 'music';

const FRESH_MS = 5 * 60_000; // read again after (a page opened later, or another visit)
const state = $state<{ known: S['ReadyOut'] | null }>({ known: null });
let readAt = 0;
let reading: Promise<void> | null = null;

/** Read what's known (once in a while: every page with posters calls it). */
export function loadReady(): void {
	if (reading || Date.now() - readAt < FRESH_MS) return;
	reading = get<S['ReadyOut']>('/trending/downloadable')
		.then((k) => {
			state.known = k;
			readAt = Date.now();
		})
		.catch(() => {}) // (no marks: nothing's wrong with the page)
		.finally(() => (reading = null));
}

/** A name compared loosely, as the server does (ready.py's name_key). */
export function nameKey(text: string): string {
	const t = text.normalize('NFKD').replace(/[̀-ͯ]/g, '');
	return t.toLowerCase().replace(/[^0-9a-z]+/g, ' ').trim();
}

/** A movie's or show's mark (by its TMDB id). */
export function videoMark(kind: string, tmdbId: number | null | undefined): Mark | null {
	if (!tmdbId || (kind !== 'movie' && kind !== 'series')) return null;
	return state.known?.[kind]?.[String(tmdbId)] ?? null;
}

/** An album's mark (by its MusicBrainz id, else its artist and name). */
export function albumMark(artist: string | null | undefined, album: string | null | undefined, mbid?: string | null): Mark | null {
	const m = state.known?.music;
	if (!m) return null;
	return (mbid ? m[`album:${mbid}`] : null) ?? (artist && album ? m[`album:${nameKey(artist)}|${nameKey(album)}`] : null) ?? null;
}

/** An artist's mark: an album of theirs out lately is downloadable. */
export function artistMark(artist: string | null | undefined, mbid?: string | null): Mark | null {
	const m = state.known?.music;
	if (!m) return null;
	return (mbid ? m[`artist:${mbid}`] : null) ?? (artist ? m[`artist:${nameKey(artist)}`] : null) ?? null;
}

export type Target = { kind: Kind; tmdbId?: number | null; artist?: string; album?: string; mbid?: string | null };

const KEEP_MS = 3 * 60 * 60_000; // a title checked isn't asked about again for this long (the server keeps it too)
const LOOK_MS = 300; // a poster on (or nearly on) the screen this long is checked (not one scrolled past)
const AHEAD = '0px 0px 50% 0px'; // posters half a screen below it count: checked before they're scrolled to
const AT_ONCE = 4; // checks at a time (each searches the indexers: the server answers once one has it)
const asked = new Map<string, number>(); // what was checked (or is being), and when
const onScreen = new Set<Element>();
const queue: { key: string; what: Target; node: Element | null }[] = [];
let running = 0;

function keyOf(w: Target): string | null {
	if (w.kind === 'music') return w.artist && w.album ? `music:${nameKey(w.artist)}|${nameKey(w.album)}` : null;
	return w.tmdbId ? `${w.kind}:${w.tmdbId}` : null;
}
const markOf = (w: Target) => (w.kind === 'music' ? albumMark(w.artist, w.album, w.mbid) : videoMark(w.kind, w.tmdbId));

/** An admin opened a title: check it now (the server keeps the answer a few hours), so its
 *  poster says so everywhere. A requester doesn't search the indexers: what's known only. */
export function checkReady(kind: Kind, what: Omit<Target, 'kind'>): void {
	ask({ kind, ...what }, null, true);
}

function ask(w: Target, node: Element | null, now = false): void {
	if (!isAdmin(session.me)) return;
	const key = keyOf(w);
	if (!key || markOf(w)) return; // (known to be already)
	const at = asked.get(key);
	if (at !== undefined && Date.now() - at < KEEP_MS) return;
	if (queue.some((q) => q.key === key)) return;
	if (now) queue.unshift({ key, what: w, node });
	else queue.push({ key, what: w, node });
	pump();
}

function pump(): void {
	while (running < AT_ONCE && queue.length) {
		const job = queue.shift()!;
		if (job.node && !onScreen.has(job.node)) continue; // (scrolled away meanwhile)
		if (markOf(job.what)) continue;
		running++;
		asked.set(job.key, Date.now());
		check(job.what).finally(() => {
			running--;
			pump();
		});
	}
}

async function check(w: Target): Promise<void> {
	const query: Record<string, string> = { kind: w.kind };
	if (w.kind === 'music') Object.assign(query, { artist: w.artist!, album: w.album!, mbid: w.mbid ?? '' });
	else query.tmdb_id = String(w.tmdbId);
	try {
		const got = await get<Mark | null>('/trending/downloadable/check', query);
		const mark = got?.quality ? got : null; // (anything else: not downloadable now)
		const known = state.known ?? { movie: {}, series: {}, music: {} };
		const book = { ...known[w.kind] };
		const keys =
			w.kind === 'music' ? [...(w.mbid ? [`album:${w.mbid}`] : []), `album:${nameKey(w.artist!)}|${nameKey(w.album!)}`] : [String(w.tmdbId)];
		for (const k of keys) {
			if (mark) book[k] = mark;
			else delete book[k];
		}
		state.known = { ...known, [w.kind]: book };
	} catch {
		asked.delete(keyOf(w)!); // (couldn't check: asked again when it's next on the screen)
	}
}

/** A poster of something not in the library: checked once it's been on (or just below) the screen a moment
 *  (an admin's; a few at a time; each title once in a few hours). Null: nothing to check. */
export function readyWatch(node: Element, target: Target | null) {
	let current = target;
	let timer: ReturnType<typeof setTimeout> | undefined;
	const io =
		typeof IntersectionObserver === 'undefined'
			? null
			: new IntersectionObserver(
					([e]) => {
						clearTimeout(timer);
						if (e?.isIntersecting) {
							onScreen.add(node);
							timer = setTimeout(() => current && ask(current, node), LOOK_MS);
						} else onScreen.delete(node);
					},
					{ threshold: 0.6, rootMargin: AHEAD }
				);
	io?.observe(node);
	return {
		update(t: Target | null) {
			current = t;
		},
		destroy() {
			clearTimeout(timer);
			io?.disconnect();
			onScreen.delete(node);
		}
	};
}

/** What a mark's words add (its hover text): the album or episode, seeders, when seen. */
export function readyDetail(mark: Mark): string {
	const parts: string[] = [];
	if (mark.album) parts.push(mark.album);
	if (mark.episode) parts.push(mark.episode);
	parts.push(mark.seeders == null ? tx.ready_usenet : tx.ready_seeders(mark.seeders));
	parts.push(tx.ready_seen(ago(mark.checked_at)));
	return parts.join(' · ');
}
