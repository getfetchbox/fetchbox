// Music on Add: "Because you listened to" rows (artists played lately; else "Because you
// have", the artists added last), named for the artist, after the first row.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const album = (n: number, by: string) => ({
	key: `a${n}`, name: `Album ${n}`, byline: by, year: 2020, overview: '', poster_url: null, backdrop_url: null,
	album: { name: `Album ${n}`, mbid: '', deezer_id: null },
	artist: { name: by, mbid: '', sort_name: by, type: null, country: null, disambiguation: '', begin_year: null, in_library: null, deezer_id: null },
	hit: null, title_id: null
});
const items = (by: string) => [1, 2, 3, 4, 5].map((n) => album(n, `${by} ${n}`));

test('the rows are named for the artist they are like', async ({ page }) => {
	await serve(page, {
		'trending/kinds': [
			{ id: 'movie', name: 'Movies', popular: '', popular_windows: true },
			{ id: 'music', name: 'Music', popular: '', popular_windows: false }
		],
		'trending/explore': { available: true, source: 'open', region: 'US', hero: [], rows: [{ key: 'new_releases', service: '', service_logo: null, because: '', items: [] }], genres: [], moods: [] },
		'trending/shelves': {
			available: true, square: true, credit: 'listenbrainz_deezer', hero: [], genres: [], moods: [],
			rows: [
				{ key: 'most_listened', name: '', because: '', watched: false, items: items('Chart') },
				{ key: 'because', name: '', because: 'Radiohead', watched: true, items: items('Like Radiohead') },
				{ key: 'because', name: '', because: 'The Band', watched: false, items: items('Like The Band') },
				{ key: 'top_albums', name: '', because: '', watched: false, items: items('Top') }
			]
		},
		titles: { items: [], next_cursor: null },
		requests: []
	});
	await page.goto('/add');
	await page.getByRole('tab', { name: 'Music' }).click();
	const rows = page.locator('section.row-wrap');
	await expect(rows.nth(1)).toHaveAttribute('aria-label', 'Because you listened to Radiohead');
	await expect(rows.nth(2)).toHaveAttribute('aria-label', 'Because you have The Band');
	await expect(rows.nth(1).locator('.card').first()).toContainText('Album 1');
});
