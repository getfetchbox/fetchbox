// An album of an artist in the library: its own status on its poster (Have it, Looking for it),
// not the artist's; one of theirs not wanted, none.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const album = (n: number, name: string) => ({
	key: `a${n}`, name, byline: 'Band', year: 2020, overview: '', poster_url: null, backdrop_url: null,
	album: { name, mbid: `mb-${n}` }, artist: { name: 'Band', mbid: 'mb-band' }, hit: null, title_id: 't-band'
});
const wanted = (state: string, monitored: boolean) => ({ id: `w-${state}`, state, monitored });
const own = (n: number, name: string, state: string, monitored = true) => ({
	id: `al-${n}`, name, mbid: `mb-${n}`, kind: 'album', release_date: '2020-01-01', cover_url: null, edition_mbid: null,
	editions: [], secondary_types: [], songs: null, tracks: [], about: null, wanted: wanted(state, monitored)
});

test("an album's poster: its own status, not its artist's", async ({ page }) => {
	await serve(page, {
		'trending/kinds': [{ id: 'music', name: 'Music', popular: '', popular_windows: false }],
		'trending/shelves': {
			available: true, square: true, credit: 'listenbrainz_deezer', hero: [], genres: [], moods: [],
			rows: [{ key: 'top', name: 'Top', items: [album(1, 'Got It'), album(2, 'Want It'), album(3, 'Skip It'), album(4, 'Other One')] }]
		},
		'titles/t-band/albums': [own(1, 'Got It', 'acquired'), own(2, 'Want It', 'missing'), own(3, 'Skip It', 'missing', false)],
		titles: { items: [{ id: 't-band', kind: 'music', tmdb_id: null, name: 'Band', wanted: [], episodes: null, albums: { albums: 3, monitored: 2, acquired: 1, missing: 1 }, items: null, available_from: null }], next_cursor: null }
	});
	await page.goto('/add');
	await page.getByRole('tab', { name: 'Music' }).click();
	const card = (name: string) => page.locator(`.track .card[aria-label="${name}"]`);
	await expect(card('Got It').locator('.chip.acquired')).toHaveCount(1);
	await expect(card('Want It').locator('.chip.missing')).toHaveCount(1);
	await expect(card('Skip It').locator('.chip')).toHaveCount(0);
	await expect(card('Other One').locator('.chip')).toHaveCount(0);
});
