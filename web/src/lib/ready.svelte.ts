// Downloadable marks: which titles can actually be downloaded now (a release in the top of
// their type's default quality list, passing the Download rules, with at least Fewest
// seeders). Read once for every poster on the page (GET /trending/downloadable: what the
// indexers' newest releases say, and titles checked lately), and one title checked when an
// admin opens it. Not known is no mark, never "not downloadable".
import { get, type S } from './api.ts';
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

/** An admin opened a title: check it now (the server keeps the answer a few hours), so its
 *  poster says so everywhere. A requester doesn't search the indexers: what's known only. */
export function checkReady(kind: Kind, what: { tmdbId?: number | null; artist?: string; album?: string; mbid?: string | null }): void {
	if (!isAdmin(session.me)) return;
	const query: Record<string, string> = { kind };
	if (kind === 'music') {
		if (!what.artist || !what.album) return;
		Object.assign(query, { artist: what.artist, album: what.album, mbid: what.mbid ?? '' });
	} else {
		if (!what.tmdbId) return;
		query.tmdb_id = String(what.tmdbId);
	}
	get<Mark | null>('/trending/downloadable/check', query)
		.then((mark) => {
			const known = state.known ?? { movie: {}, series: {}, music: {} };
			const book = { ...known[kind] };
			const keys =
				kind === 'music'
					? [...(what.mbid ? [`album:${what.mbid}`] : []), `album:${nameKey(what.artist!)}|${nameKey(what.album!)}`]
					: [String(what.tmdbId)];
			for (const k of keys) {
				if (mark) book[k] = mark;
				else delete book[k];
			}
			state.known = { ...known, [kind]: book };
		})
		.catch(() => {}); // (couldn't check: what was known stays)
}
