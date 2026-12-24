// Music's banner on a phone: its square cover large (most of the width), above the words;
// on a wider screen as it was (beside them)
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const album = (n: number, name: string) => ({
	key: `a${n}`, name, byline: 'The Band', year: 2025, overview: 'An album.',
	poster_url: `http://fetchbox.test/cover-${n}.svg`, backdrop_url: null,
	album: { name, mbid: '', deezer_id: null },
	artist: { name: 'The Band', mbid: '', sort_name: 'Band', type: null, country: null, disambiguation: '', begin_year: null, in_library: null, deezer_id: null },
	hit: null, title_id: null
});
const COVER = '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600"><rect width="600" height="600" fill="#c44"/></svg>';

for (const w of [360, 390]) test(`a phone (${w} px): the cover most of the banner's width, above the words`, async ({ page }) => {
	await page.setViewportSize({ width: w, height: 820 });
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }, { id: 'music', name: 'Music', popular: '', popular_windows: false }],
		'trending/explore': { available: true, source: 'open', region: 'US', hero: [], rows: [], genres: [], moods: [] },
		'trending/shelves': { available: true, square: true, credit: 'listenbrainz_deezer', hero: [album(1, 'Bigger Sounds')], genres: [], moods: [], rows: [] },
		'music/youtube': () => ({ video: null, page: null, search: 'https://www.youtube.com/', later: false })
	});
	await page.route(/cover-\d\.svg/, (r) => r.fulfill({ contentType: 'image/svg+xml', body: COVER }));
	await page.goto('/add');
	await page.getByRole('tab', { name: 'Music' }).click();
	await expect(page.locator('.hero h3')).toHaveText('Bigger Sounds');
	await expect(page.locator('.hero .hero-poster')).toBeVisible();
	await page.waitForTimeout(1000); // (its fade in: measured once still)
	const hero = (await page.locator('.hero').boundingBox())!;
	const cover = (await page.locator('.hero .hero-poster').boundingBox())!;
	const words = (await page.locator('.hero h3').boundingBox())!;
	expect(Math.abs(cover.width - cover.height)).toBeLessThan(2);
	expect(cover.width / hero.width).toBeGreaterThan(0.7);
	expect(cover.y + cover.height).toBeLessThan(words.y);
	expect(hero.width).toBeLessThanOrEqual(w);
});
