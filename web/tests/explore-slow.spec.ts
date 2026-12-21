// A slow first read (no TMDB key: Wikidata takes a while): after a few seconds a line says
// it's still finding what's new, then the rows replace it.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const movie = (tmdb_id: number) => ({
	kind: 'movie', tmdb_id, name: `Film ${tmdb_id}`, original_name: null, original_language: null,
	year: 2026, released: '2026-06-01', overview: '', poster_url: null, rating: null, votes: null,
	animation: null, backdrop_url: null, genre_ids: [], title_id: null, has_trailer: false
});

test('a slow first read says it is still looking, then shows the rows', async ({ page }) => {
	await serve(page, { 'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }] });
	await page.route('**/api/v1/trending/explore*', async (r) => {
		await new Promise((done) => setTimeout(done, 5500));
		await r.fulfill({ json: { available: true, source: 'open', region: 'US', hero: [movie(1)],
			rows: [{ key: 'new_releases', service: '', service_logo: null, because: '', items: [1, 2, 3, 4, 5].map(movie) }], genres: [], moods: [] } });
	});
	await page.goto('/add');
	const slow = page.getByText('Finding what\'s new… the first time can take half a minute.');
	await expect(page.locator('.hero.ghost')).toBeVisible();
	await expect(slow).toHaveCount(0); // (not at once)
	await expect(slow).toBeVisible({ timeout: 5000 });
	await expect(page.locator('.row-wrap .card').first()).toBeVisible({ timeout: 5000 });
	await expect(slow).toHaveCount(0);
});
