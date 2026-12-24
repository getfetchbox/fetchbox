// The banner, one title to the next: the new picture fades in over the last one, which
// stays until it's covered (no dip to black), and the words fade across with it. Nothing
// moves for anyone who'd rather it didn't.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const movie = (tmdb_id: number, name: string) => ({
	kind: 'movie', tmdb_id, name, original_name: null, original_language: null, year: 2026,
	released: '2026-06-01', overview: '', poster_url: null, rating: null, votes: null, animation: null,
	backdrop_url: `http://fetchbox.test/still-${tmdb_id}.png`, genre_ids: [28], title_id: null, has_trailer: false
});

test.beforeEach(async ({ page }) => {
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': {
			available: true, source: 'open', region: 'US', hero: [movie(1, 'Banner One'), movie(2, 'Banner Two')],
			rows: [], genres: [], moods: []
		}
	});
});

const pictures = (page: import('@playwright/test').Page) => page.locator('.hero .pictures img.backdrop');

test('the next title fades in over the last, which stays until covered', async ({ page }) => {
	await page.goto('/add');
	await expect(page.locator('.hero h3')).toHaveText('Banner One');
	await page.waitForTimeout(1000);
	await page.locator('.hero .dots button').nth(1).click();
	// both pictures for a moment: the new one on top, fading in
	await expect(pictures(page)).toHaveCount(2);
	await expect(pictures(page).nth(0)).toHaveAttribute('src', /still-1/);
	await expect(pictures(page).nth(1)).toHaveAttribute('src', /still-2/);
	expect(await page.locator('.hero .pictures').nth(1).evaluate((e) => getComputedStyle(e).animationName)).not.toBe('none');
	// then just the new one, and its words
	await expect(pictures(page)).toHaveCount(1);
	await expect(pictures(page)).toHaveAttribute('src', /still-2/);
	await expect(page.locator('.hero h3')).toHaveText('Banner Two');
});

test('reduced motion: straight to the next title', async ({ page }) => {
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await page.goto('/add');
	await expect(page.locator('.hero h3')).toHaveText('Banner One');
	await page.locator('.hero .dots button').nth(1).click();
	await expect(page.locator('.hero h3')).toHaveText('Banner Two');
	await expect(pictures(page)).toHaveCount(1, { timeout: 200 });
	expect(await page.locator('.hero .pictures').evaluate((e) => getComputedStyle(e).animationName)).toBe('none');
});
