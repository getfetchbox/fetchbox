// Every row that scrolls sideways (a Library shelf here): something in it focused, by Tab
// or a click, ← → (A D) go along it, kept in view; at its ends the key does what it always
// did. Not while typing, nor with Shift.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const TITLES = Array.from({ length: 16 }, (_, i) => ({
	id: `t${i}`, kind: 'movie', tmdb_id: null, name: `Film ${i + 1}`, year: 2020, poster_url: null,
	wanted: [{ state: 'acquired', monitored: true, asked_only: false }], episodes: null, albums: null, items: null,
	available_from: null, added_at: new Date(Date.now() - (i + 1) * 3_600_000).toISOString()
}));

test('a Library shelf: ← → and A D move along it, the row scrolling with it', async ({ page }) => {
	await page.setViewportSize({ width: 900, height: 800 });
	await serve(page, { titles: { items: TITLES, next_cursor: null }, requests: [], 'keep/leaving': [], calendar: [] });
	await page.goto('/');
	const shelf = page.locator('.shelf .row-scroll').first();
	const href = () => page.evaluate(() => document.activeElement?.getAttribute('href'));
	await shelf.locator('a.card-poster[href="/title/t0"]').focus();
	await page.keyboard.press('ArrowRight');
	expect(await href()).toBe('/title/t1');
	await page.keyboard.press('d');
	expect(await href()).toBe('/title/t2');
	await page.keyboard.press('a');
	expect(await href()).toBe('/title/t1');
	await page.keyboard.press('Shift+ArrowRight'); // (Shift: not ours)
	expect(await href()).toBe('/title/t1');
	for (let n = 0; n < 10; n++) await page.keyboard.press('ArrowRight');
	expect(await href()).toBe('/title/t11');
	await expect.poll(() => shelf.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0);
	const box = (await shelf.boundingBox())!;
	const card = shelf.locator('a.card-poster[href="/title/t11"]');
	await expect.poll(async () => { const c = (await card.boundingBox())!; return c.x + c.width <= box.x + box.width; }).toBe(true); // (in view)
	// the filter box: typing, not ours
	await page.getByRole('textbox', { name: /filter/i }).focus();
	await page.keyboard.press('ArrowRight');
	expect(await page.evaluate(() => document.activeElement?.tagName)).toBe('INPUT');
});

// a title page's More like this: its posters, and its ‹ ›
const FILM = {
	id: 't1', kind: 'movie', tmdb_id: 438631, imdb_id: null, tvdb_id: null, name: 'Dune', sort_name: 'dune', year: 2021, status: 'Released',
	profile_id: 'p1', destination_id: null, monitor_mode: 'all', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null,
	wanted: [{ id: 'w1', title_id: 't1', state: 'missing', monitored: true, next_search_at: null, last_search_at: null, etag: '"1"' }],
	about: {}, any_size: false, byline: '', facts: [], genres: [], overview: '', minimum_availability: 'released', available_from: '2021-10-22', theatrical_date: null, physical_date: null,
	digital_date: null, episodes: null, albums: null, items: null, meta: {}, etag: '"1"'
};
const LIKE = Array.from({ length: 16 }, (_, i) => ({ kind: 'movie', tmdb_id: 900 + i, name: `Like ${i + 1}`, overview: '', series: false, this: false, year: 2020, poster_url: null }));

test("a title page's More like this: ← → along its posters; its › scrolls it", async ({ page }) => {
	await page.setViewportSize({ width: 900, height: 900 });
	await serve(page, {
		'titles/t1': FILM, 'titles/t1/files': [], 'titles/t1/history': { items: [], next_cursor: null }, 'titles/t1/versions': { items: [], versions: [] },
		'titles/t1/pictures': { automatic: null, chosen: false, current: null, options: [] }, calendar: [], 'plugins/panels': [], 'plugins/actions': [],
		'titles/t1/folder': { library_folder_id: 'd1', library_folder_name: 'Movies', library_folder_path: '/m', own: false, path: '/m/Dune (2021)', remembered: false },
		'requests/files': [],
		'discovery/related': { name: 'More like this', items: LIKE },
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }]
	});
	await page.goto('/title/t1');
	const related = page.locator('section.related');
	const label = () => page.evaluate(() => document.activeElement?.getAttribute('aria-label'));
	await related.getByRole('button', { name: 'Like 1', exact: true }).focus();
	await page.keyboard.press('ArrowRight');
	expect(await label()).toBe('Like 2');
	await page.keyboard.press('a');
	expect(await label()).toBe('Like 1');
	const scroller = related.locator('.scroller');
	await related.locator('button.nav.next').focus();
	await page.keyboard.press('ArrowRight');
	await expect.poll(() => scroller.evaluate((el) => el.scrollLeft)).toBeGreaterThan(100);
});

test("the Library's grid: ← → along its line (not round), ↑ ↓ to the line above or below", async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	const old = TITLES.map((t) => ({ ...t, added_at: '2025-01-01T00:00:00Z' })); // (no shelves: just the grid)
	await serve(page, { titles: { items: old, next_cursor: null }, requests: [], 'keep/leaving': [], calendar: [] });
	await page.goto('/');
	const grid = page.locator('[data-poster-grid]');
	const href = () => page.evaluate(() => document.activeElement?.getAttribute('href'));
	const cols = await grid.evaluate((g) => {
		const tops = [...g.children].map((c) => Math.round(c.getBoundingClientRect().top));
		return tops.filter((t) => t === tops[0]).length;
	});
	expect(cols).toBeGreaterThan(2);
	const sorted = await grid.evaluate((g) => [...g.querySelectorAll('a.card-poster')].map((a) => a.getAttribute('href')));
	await grid.locator(`a[href="${sorted[0]}"]`).focus();
	await page.keyboard.press('ArrowRight');
	expect(await href()).toBe(sorted[1]);
	await page.keyboard.press('s');
	expect(await href()).toBe(sorted[1 + cols]);
	await page.keyboard.press('ArrowUp');
	expect(await href()).toBe(sorted[1]);
	await page.keyboard.press('a');
	await page.keyboard.press('ArrowLeft'); // (the line's start: stays, not round to the line above)
	expect(await href()).toBe(sorted[0]);
	// the end of a line: → stays on it
	await grid.locator(`a[href="${sorted[cols - 1]}"]`).focus();
	await page.keyboard.press('ArrowRight');
	expect(await href()).toBe(sorted[cols - 1]);
});

test("Add's search results: the same, card to card", async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	const hit = (n: number) => ({ kind: 'movie', tmdb_id: 300 + n, name: `Found ${n}`, original_name: null, original_language: null, year: 2026, released: '2026-06-01',
		overview: '', poster_url: null, rating: null, votes: null, animation: null, backdrop_url: null, genre_ids: [], title_id: null });
	await serve(page, {
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		'discovery/search': Array.from({ length: 12 }, (_, n) => hit(n + 1))
	});
	await page.goto('/add');
	await page.getByPlaceholder(/Movie title/).fill('found');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	const grid = page.locator('[data-poster-grid]').first();
	await expect(grid.locator('.result').first()).toBeVisible();
	const label = () => page.evaluate(() => document.activeElement?.getAttribute('aria-label') ?? '');
	const cols = await grid.evaluate((g) => {
		const tops = [...g.children].map((c) => Math.round(c.getBoundingClientRect().top));
		return tops.filter((t) => t === tops[0]).length;
	});
	await grid.locator('.result').first().focus();
	const first = await label();
	await page.keyboard.press('ArrowRight');
	if (cols > 1) {
		expect(await label()).not.toBe(first);
		await page.keyboard.press('ArrowLeft');
	}
	expect(await label()).toBe(first); // (one column: nothing beside it)
	await page.keyboard.press('ArrowDown');
	const below = await label();
	expect(below).not.toBe(first);
	await page.keyboard.press('w');
	expect(await label()).toBe(first);
});

test('Space on a poster opens it, as Enter does (not the page scrolling away)', async ({ page }) => {
	const old = TITLES.map((t) => ({ ...t, added_at: '2025-01-01T00:00:00Z' }));
	await serve(page, { titles: { items: old, next_cursor: null }, requests: [], 'keep/leaving': [], calendar: [] });
	await page.goto('/');
	await page.locator('[data-poster-grid] a[href="/title/t3"]').focus();
	await page.keyboard.press(' ');
	await expect(page).toHaveURL(/\/title\/t3$/);
});

test('nothing focused, the mouse resting on a poster: an arrow key starts from that poster', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	const old = TITLES.map((t) => ({ ...t, added_at: '2025-01-01T00:00:00Z' }));
	await serve(page, { titles: { items: old, next_cursor: null }, requests: [], 'keep/leaving': [], calendar: [] });
	await page.goto('/');
	const grid = page.locator('[data-poster-grid]');
	const order = await grid.evaluate((g) => [...g.querySelectorAll('a.card-poster')].map((a) => a.getAttribute('href')));
	const href = () => page.evaluate(() => document.activeElement?.getAttribute('href') ?? document.activeElement?.tagName);
	expect(await href()).toBe('BODY');
	await grid.locator(`a[href="${order[2]}"]`).hover();
	await page.keyboard.press('ArrowRight');
	expect(await href()).toBe(order[2]); // (it, first)
	await page.keyboard.press('ArrowRight');
	expect(await href()).toBe(order[3]); // (then on from there)
	// the mouse elsewhere (not on a poster): the key does what it always did
	await page.keyboard.press('Escape');
	await page.evaluate(() => (document.activeElement as HTMLElement).blur());
	await page.mouse.move(5, 300);
	await page.keyboard.press('ArrowRight');
	expect(await href()).toBe('BODY');
});

test('started from the poster under the mouse, Enter opens it; Enter on a poster only hovered does nothing', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 900 });
	const old = TITLES.map((t) => ({ ...t, added_at: '2025-01-01T00:00:00Z' }));
	await serve(page, { titles: { items: old, next_cursor: null }, requests: [], 'keep/leaving': [], calendar: [] });
	await page.goto('/');
	const grid = page.locator('[data-poster-grid]');
	const order = await grid.evaluate((g) => [...g.querySelectorAll('a.card-poster')].map((a) => a.getAttribute('href')));
	await grid.locator(`a[href="${order[1]}"]`).hover();
	await page.keyboard.press('Enter'); // (only hovered: nothing)
	await expect(page).toHaveURL(/\/$/);
	await page.keyboard.press('ArrowRight'); // (started: it has the focus)
	await page.keyboard.press('Enter');
	await expect(page).toHaveURL(new RegExp(`${order[1]}$`));
});
