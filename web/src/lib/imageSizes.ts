// A picture at the size it's needed, where its source offers sizes (by its address):
// small for a preview, else to fit the screen it's shown on (not a huge original). Any
// other source's picture: as it is.

const TMDB = /(image\.tmdb\.org\/t\/p\/)(w\d+|original)(\/)/;
const CAA = /(coverartarchive\.org\/release-group\/[^/]+\/front)(-\d+)?$/;
const OPEN_LIBRARY = /(covers\.openlibrary\.org\/b\/[a-z]+\/[^-/]+)-[SML](\.jpg)$/;
const COMICVINE = /(comicvine\.gamespot\.com\/a\/uploads\/)(scale_[a-z]+|square_[a-z]+|screen_[a-z]+|original)(\/)/;
const ANILIST = /(anilist\.co\/file\/anilistcdn\/media\/manga\/cover\/)(small|medium|large|extraLarge)(\/)/;

/** The width (CSS pixels times the screen's density) the picture is shown at, roughly. */
function screenWidth(): number {
	if (typeof window === 'undefined') return 1280;
	return Math.max(window.innerWidth, window.innerHeight) * Math.min(window.devicePixelRatio || 1, 2);
}

/** The picture small, for a preview that shows at once. */
export function small(url: string): string {
	return url
		.replace(TMDB, '$1w300$3')
		.replace(CAA, '$1-250')
		.replace(OPEN_LIBRARY, '$1-M$2')
		.replace(COMICVINE, '$1scale_medium$3')
		.replace(ANILIST, '$1medium$3');
}

/** The picture to fit the screen (``width``: how wide it's shown, in device pixels). */
export function fitting(url: string, width = screenWidth()): string {
	const tmdb = width <= 800 ? 'w780' : 'w1280';
	const caa = width <= 600 ? '-500' : '-1200';
	return url
		.replace(TMDB, `$1${tmdb}$3`)
		.replace(CAA, `$1${caa}`)
		.replace(OPEN_LIBRARY, '$1-L$2')
		.replace(COMICVINE, '$1scale_large$3')
		.replace(ANILIST, '$1extraLarge$3');
}
