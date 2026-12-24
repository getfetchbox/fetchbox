// An album's own status, for its poster or search result: an artist in the library has
// albums, and the lists only know the artist (In library would be the artist's, not the
// album's). Read once per artist (GET /titles/{id}/albums), kept for the visit. Only what
// says something: have it, downloading, looking for it (or still to get) or not out yet (wanted); an album
// of theirs not wanted shows nothing, as one not in the library.
import { get, type S } from './api.ts';
import { tx } from '#lib/i18n/index.svelte.ts';
import { nameKey } from './ready.svelte.ts';
import { looksFor } from './serverWatch.svelte.ts';

export type AlbumStatus = { label: string; tone: 'acquired' | 'downloading' | 'missing' | 'waiting' | 'upcoming' };

const albums = $state<Record<string, S['AlbumOut'][] | null>>({});
const asked = new Set<string>();

function load(artistId: string): void {
	if (asked.has(artistId)) return;
	asked.add(artistId);
	get<S['AlbumOut'][]>(`/titles/${artistId}/albums`)
		.then((list) => (albums[artistId] = list))
		.catch(() => {
			asked.delete(artistId); // (asked again next time it's shown)
			albums[artistId] = null;
		});
}

/** The album's status (its artist's title id, and its name or MusicBrainz id); null: none
 *  to show, or not read yet (its poster changes once it is). */
export function albumStatus(artistId: string | null | undefined, album: string | null | undefined, mbid?: string | null): AlbumStatus | null {
	if (!artistId || !album) return null;
	const list = albums[artistId];
	if (list === undefined) {
		queueMicrotask(() => load(artistId)); // (not while the page is drawn)
		return null;
	}
	if (!list) return null;
	const key = nameKey(album);
	const a = (mbid ? list.find((x) => x.mbid === mbid) : undefined) ?? list.find((x) => nameKey(x.name) === key);
	if (!a) return null;
	const { state, monitored } = a.wanted;
	if (state === 'acquired') return { label: tx.chip_in_library, tone: 'acquired' };
	if (!monitored) return null;
	if (state === 'missing' || state === 'searching') {
		const today = new Date().toISOString().slice(0, 10);
		// no release date yet, or one to come: not out yet (never searched for by itself)
		if (!a.release_date || a.release_date > today) return { label: tx.chip_not_out_yet, tone: 'upcoming' };
		return looksFor(a.wanted.asked_only) ? { label: tx.chip_missing, tone: 'missing' } : { label: tx.chip_waiting, tone: 'waiting' };
	}
	return { label: tx.chip_downloading, tone: 'downloading' };
}
