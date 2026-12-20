// Downloadable marks, checked ahead: a poster just below the screen is checked before it's
// scrolled to (an admin's); one far below isn't yet.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const movie = (tmdb_id: number) => ({
	kind: 'movie', tmdb_id, name: `Film ${tmdb_id}`, original_name: null, original_language: null,
	year: 2026, released: '2026-06-01', overview: '', poster_url: null, rating: null, votes: null,
	animation: null, backdrop_url: null, genre_ids: [28], title_id: null
});

test('a poster just below the screen is checked before it is scrolled to', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 720 });
	const checks: string[] = [];
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [{ key: 'trending', service: '', service_logo: null, because: '', watched: false, items: [movie(1), movie(2), movie(3), movie(4), movie(5), movie(6)] }], genres: [{ id: 28, name: 'Action', backdrop_url: null }], moods: [] },
		'trending/explore/genre': (u: URL) => (u.searchParams.get('page') === '1' ? Array.from({ length: 60 }, (_, n) => movie(100 + n)) : []),
		'trending/downloadable': { movie: {}, series: {}, music: {} },
		'trending/downloadable/check': (u: URL) => (checks.push(u.searchParams.get('tmdb_id') ?? ''), null)
	});
	await page.goto('/add');
	await page.getByRole('button', { name: /Action/ }).first().click();
	await expect(page.locator('.grid .card')).toHaveCount(60);
	await page.evaluate(() => window.scrollTo(0, 0));
	await page.waitForTimeout(2500);
	// where each poster is, against the screen
	const where = await page.locator('.grid .card .pic').evaluateAll((els) =>
		els.map((el) => ({ id: el.closest('.card')!.getAttribute('aria-label')!.replace('Film ', ''), top: el.getBoundingClientRect().top, bottom: el.getBoundingClientRect().bottom }))
	);
	const h = 720;
	const justBelow = where.filter((w) => w.top > h && w.bottom < h * 1.5);
	const farBelow = where.filter((w) => w.top > h * 2);
	expect(justBelow.length).toBeGreaterThan(0);
	expect(farBelow.length).toBeGreaterThan(0);
	for (const w of justBelow) expect(checks).toContain(w.id);
	for (const w of farBelow) expect(checks).not.toContain(w.id);
});
