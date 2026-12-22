// Artists' photos for a search's list (Add's, Explore's) and the dialog it opens: only what
// MusicBrainz links to each artist (their Deezer artist, else Wikimedia Commons), never a
// photo found by name, since a namesake's could be taken (another U2's once was). Each one
// asked for once, never waited for (MusicBrainz answers about one a second); kept while
// Fetchbox is open.
import { get, type S } from './api.ts';

const photos = $state<Record<string, string | null>>({});
const asked = new Set<string>();

export function artistPhoto(mbid: string | null | undefined): string | null {
	if (!mbid) return null;
	if (!asked.has(mbid)) {
		asked.add(mbid);
		get<S['PhotoOut']>('/music/artist-photo', { artist: mbid })
			.then((r) => (photos[mbid] = r.photo))
			.catch(() => (photos[mbid] = null));
	}
	return photos[mbid] ?? null;
}
