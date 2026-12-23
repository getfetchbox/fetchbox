// A picture at the size it's needed, where its source offers sizes (by its address):
// small for a preview, else to fit the screen it's shown on (not a huge original). Any
// other source's picture: as it is.

const TMDB = /(image\.tmdb\.org\/t\/p\/)(w\d+|original)(\/)/;
const CAA = /(coverartarchive\.org\/release-group\/[^/]+\/front)(-\d+)?$/;
const OPEN_LIBRARY = /(covers\.openlibrary\.org\/b\/[a-z]+\/[^-/]+)-[SML](\.jpg)$/;
const COMICVINE = /(comicvine\.gamespot\.com\/a\/uploads\/)(scale_[a-z]+|square_[a-z]+|screen_[a-z]+|original)(\/)/;
const ANILIST = /(anilist\.co\/file\/anilistcdn\/media\/manga\/cover\/)(small|medium|large|extraLarge)(\/)/;

// an album's cover, from Fetchbox's copy: the archive's address is two slow redirects (to
// archive.org, then one of its servers) on every visit; Fetchbox fetches it once and keeps it
const ARCHIVED = /^https:\/\/coverartarchive\.org\/release-group\/([0-9a-f-]{36})\/front(?:-(250|500|1200))?$/;

/** The picture from Fetchbox's copy where it keeps one (albums' covers); else as it is. */
export function kept(url: string): string {
	const m = ARCHIVED.exec(url);
	return m ? `/api/v1/covers/${m[1]}/${m[2] ?? '1200'}` : url;
}

/** The width (CSS pixels times the screen's density) the picture is shown at, roughly. */
function screenWidth(): number {
	if (typeof window === 'undefined') return 1280;
	return Math.max(window.innerWidth, window.innerHeight) * Math.min(window.devicePixelRatio || 1, 2);
}

/** The picture small, for a preview that shows at once. */
export function small(url: string): string {
	return kept(
		url
			.replace(TMDB, '$1w300$3')
			.replace(CAA, '$1-250')
			.replace(OPEN_LIBRARY, '$1-M$2')
			.replace(COMICVINE, '$1scale_medium$3')
			.replace(ANILIST, '$1medium$3')
	);
}

/** The picture to fit the screen (``width``: how wide it's shown, in device pixels). */
export function fitting(url: string, width = screenWidth()): string {
	const tmdb = width <= 800 ? 'w780' : 'w1280';
	const caa = width <= 600 ? '-500' : '-1200';
	return kept(
		url
			.replace(TMDB, `$1${tmdb}$3`)
			.replace(CAA, `$1${caa}`)
			.replace(OPEN_LIBRARY, '$1-L$2')
			.replace(COMICVINE, '$1scale_large$3')
			.replace(ANILIST, '$1extraLarge$3')
	);
}
