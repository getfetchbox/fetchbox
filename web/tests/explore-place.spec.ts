// Back on Add from a genre's or mood's page, or from a title's page: the rows are where they
// were left (how far down, each row's sideways scroll, the banner's title). A fresh visit
// starts from the beginning.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const movie = (tmdb_id: number, name: string, title_id: string | null = null) => ({
	kind: 'movie', tmdb_id, name, original_name: null, original_language: null, year: 2026,
	released: '2026-06-01', overview: '', poster_url: null, rating: null, votes: null,
	animation: null, backdrop_url: null, genre_ids: [28], title_id, has_trailer: false
});
const HERO = [movie(1, 'Banner One'), movie(2, 'Banner Two'), movie(3, 'Banner Three')];
const KEYS = ['new_releases', 'upcoming', 'trending', 'popular', 'top_rated', 'classics'];
const ROWS = KEYS.map((key, r) => ({
	key, service: '', service_logo: null, because: '',
	items: Array.from({ length: 20 }, (_, n) => movie(100 * (r + 1) + n, `Row ${r} film ${n}`, n === 15 ? `t-${r}` : null))
}));

test.beforeEach(async ({ page }) => {
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': {
			available: true, source: 'open', region: 'US', hero: HERO, rows: ROWS,
			genres: [{ id: 28, name: 'Action', backdrop_url: null }, { id: 35, name: 'Comedy', backdrop_url: null }],
			moods: []
		},
		'trending/explore/genre': () => Array.from({ length: 20 }, (_, n) => movie(9000 + n, `Genre film ${n}`))
	});
});

const scroller = (page: Page, n: number) => page.locator('.row-wrap .scroller:not(.tiles)').nth(n);
const left = (page: Page, n: number) => scroller(page, n).evaluate((e) => e.scrollLeft);
// (how far down: from the rows' own top)
const y = (page: Page) => page.evaluate(() => -document.querySelector('.explore')!.getBoundingClientRect().top);

// rows 0 and 4 scrolled sideways, the page scrolled down to row 4, the banner's 2nd title
async function leaveSomewhere(page: Page) {
	await page.goto('/add');
	await expect(page.locator('.hero h3')).toHaveText('Banner One');
	await page.locator('.hero .dots button').nth(1).click();
	await scroller(page, 0).evaluate((e) => (e.scrollLeft = 300));
	await scroller(page, 4).evaluate((e) => (e.scrollLeft = 500));
	await scroller(page, 4).evaluate((e) => window.scrollTo({ top: e.getBoundingClientRect().top + window.scrollY - 200, behavior: 'instant' }));
	await page.waitForTimeout(200);
	return { y: await y(page), a: await left(page, 0), b: await left(page, 4) };
}

for (const how of ['its Back link', 'the browser\'s Back'] as const) {
	test(`back from a genre's page (${how}), the rows are where they were`, async ({ page }) => {
		const was = await leaveSomewhere(page);
		expect(was.b).toBeGreaterThan(0);
		// (the tiles are above row 4: clicking one scrolls to it; that's where the rows were left)
		const tile = page.getByRole('button', { name: 'Action' });
		await tile.scrollIntoViewIfNeeded();
		was.y = await y(page);
		expect(was.y).toBeGreaterThan(300);
		await tile.click();
		await expect(page.locator('.genre-head h3')).toHaveText('Action');
		await page.mouse.wheel(0, 600);
		await page.waitForTimeout(200);
		if (how === 'its Back link') await page.locator('.genre-head button').click();
		else await page.goBack();
		await expect(page.locator('.genre-head')).toHaveCount(0);
		await expect.poll(() => y(page)).toBe(was.y);
		expect(await left(page, 0)).toBe(was.a);
		expect(await left(page, 4)).toBe(was.b);
		await expect(page.locator('.hero h3')).toHaveText('Banner Two');
	});
}

test('back from a title\'s page, the rows are where they were; a fresh visit starts over', async ({ page }) => {
	await leaveSomewhere(page);
	// (where it's clicked from: the poster in view, as a person would see it)
	const card = page.locator('.card[aria-label="Row 4 film 15"]');
	await card.scrollIntoViewIfNeeded();
	await page.waitForTimeout(200);
	const was = { y: await y(page), a: await left(page, 0), b: await left(page, 4) };
	expect(was.b).toBeGreaterThan(0);
	await card.click();
	await expect(page).toHaveURL(/\/title\/t-4$/);
	await page.goBack();
	await expect(page).toHaveURL(/\/add$/);
	await expect(page.locator('.hero h3')).toHaveText('Banner Two');
	await expect.poll(() => left(page, 4)).toBe(was.b);
	expect(await left(page, 0)).toBe(was.a);
	await expect.poll(() => y(page)).toBe(was.y);
	// Add again from the menu: from the start
	await page.goto('/');
	await page.goto('/add');
	await expect(page.locator('.hero h3')).toHaveText('Banner One');
	expect(await left(page, 4)).toBe(0);
});

test('back from a title opened on a genre\'s page: that page, where it was; Back again, the rows', async ({ page }) => {
	await page.route('**/api/v1/trending/explore/genre*', (r) => r.fulfill({ json: Array.from({ length: 40 }, (_, n) => movie(9000 + n, `Genre film ${n}`, n === 30 ? 't-g' : null)) }));
	await leaveSomewhere(page);
	const tile = page.getByRole('button', { name: 'Action' });
	await tile.scrollIntoViewIfNeeded();
	const rowsY = await y(page);
	await tile.click();
	const card = page.locator('.grid .card[aria-label="Genre film 30"]');
	await card.scrollIntoViewIfNeeded();
	await page.waitForTimeout(200);
	const genreY = await page.evaluate(() => window.scrollY);
	expect(genreY).toBeGreaterThan(300);
	await card.click();
	await expect(page).toHaveURL(/\/title\/t-g$/);
	await page.goBack();
	await expect(page.locator('.genre-head h3')).toHaveText('Action');
	await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(genreY);
	await page.goBack();
	await expect(page.locator('.genre-head')).toHaveCount(0);
	await expect.poll(() => y(page)).toBe(rowsY);
});
