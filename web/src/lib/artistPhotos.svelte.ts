// Artists' photos for a search's list (Add's, Discover's) and the dialog it opens: only what
// MusicBrainz links to each artist, never a photo found by name, since a namesake's could be
// taken (another U2's once was). A music search brings its artists' photos with it (looked
// for while MusicBrainz searches: takeArtistPhotos); otherwise a list's artists are asked for
// together: Deezer's artists for the same words, and one MusicBrainz request for which
// MusicBrainz artist each is. One not found that way keeps its initial in the list; its
// dialog brings its photo if MusicBrainz links one (Wikimedia Commons'), asked for before
// its words. A list's never asked for one at a time, so nothing waits behind a list for
// MusicBrainz (about a request a second). Never waited for; kept while Fetchbox is open.
import { get, type S } from './api.ts';

const photos = $state<Record<string, string>>({});
const asked = new Set<string>();

/** A search's artists (as soon as they're known). '/music': Add's (an admin's);
 *  '/requests': Discover's (someone who asks for things). */
export function loadArtistPhotos(q: string, mbids: string[], via: '/music' | '/requests' = '/music') {
	const want = [...new Set(mbids)].filter((m) => m && !asked.has(m)).slice(0, 25);
	if (!want.length || !q.trim()) return;
	for (const m of want) asked.add(m);
	get<S['PhotosOut']>(`${via}/artist-photos`, { q, artists: want.join(',') })
		.then((r) => {
			for (const m of want) if (r.photos[m]) photos[m] = r.photos[m];
		})
		.catch(() => want.forEach((m) => asked.delete(m))); // (asked again by the next search)
}

export function artistPhoto(mbid: string | null | undefined): string | null {
	return mbid ? (photos[mbid] ?? null) : null;
}

/** A music search's answer: its artists' photos came with it (none found for the rest, so
 *  they aren't asked again); asked for as a list only when they couldn't be looked for. */
export function takeArtistPhotos(
	q: string,
	f: { artists: { mbid: string; picture?: string | null }[]; photos?: boolean },
	via: '/music' | '/requests' = '/music'
) {
	if (f.photos === false) return loadArtistPhotos(q, f.artists.map((a) => a.mbid), via);
	for (const a of f.artists) {
		if (!a.mbid) continue;
		asked.add(a.mbid);
		if (a.picture) photos[a.mbid] = a.picture;
	}
}
