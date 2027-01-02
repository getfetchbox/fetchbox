// The one search box, in the top bar on every page (Add and Explore have none of their own):
// "/" or Ctrl+K goes to it; Enter searches everything. On Add (Explore for someone who asks
// for things) the results show on the page; anywhere else in a panel under the box, compact:
// what's here opens its page, anything else Add's dialog for it (the results behind), "See
// all results" Add's full results. ↓ ↑ move through the rows, Esc or a click elsewhere
// closes. A phone: a 🔍 opens the search over the page (Back closes it). Back from a title's
// page to Add shows its search's groups again.
import { expect, test, type Page } from '@playwright/test';
import { serve, type Api } from './app.ts';

const movie = (tmdb_id: number, name: string, kind = 'movie') => ({
	kind, tmdb_id, name, original_name: null, original_language: null, year: 1999, released: '1999-03-31',
	overview: `${name}: what it's about.`, poster_url: null, rating: null, votes: null, animation: null, backdrop_url: null, genre_ids: [], title_id: null
});
const HERE = { id: 't-matrix', kind: 'movie', tmdb_id: 603, name: 'The Matrix', year: 1999, wanted: [{ state: 'acquired', monitored: true }], episodes: null, albums: null, items: null, available_from: null, alt_titles: [], original_name: null, added_at: '2026-01-01T00:00:00Z' };
const DETAIL = (id: number, name: string) => ({
	...movie(id, name), tagline: null, certification: null, cast: [], trailer_url: null, trailers: [], credits: [], imdb_id: null, tvdb_id: null, status: null,
	runtime: null, genres: [], alt_titles: [], translated_titles: [], backdrop_urls: [], poster_urls: [], collection: null
});

function api(over: Api = {}): Api {
	return {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [], genres: [], moods: [] },
		titles: { items: [HERE], next_cursor: null },
		'discovery/search': (u: URL) =>
			(u.searchParams.get('q') ?? '').toLowerCase() !== 'matrix'
				? []
				: u.searchParams.get('kind') === 'movie'
					? [movie(603, 'The Matrix'), movie(604, 'The Matrix Reloaded'), movie(605, 'The Matrix Revolutions'), movie(606, 'The Matrix Resurrections')]
					: [movie(701, 'Threat Matrix', 'series')],
		'music/find': { artists: [], songs: [], albums: [], first: 'songs', problem: null, photos: true },
		'discovery/people': [],
		'discovery/episodes': [],
		'discovery/about': { subjects: [], items: [] },
		'discovery/movies/604': DETAIL(604, 'The Matrix Reloaded'),
		'discovery/related': { name: '', items: [] },
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		calendar: [],
		...over
	};
}
const box = (page: Page) => page.locator('header').getByRole('textbox', { name: 'Search' });
const panel = (page: Page) => page.locator('.ts-panel');
async function searchHere(page: Page, words: string) {
	await box(page).fill(words);
	await box(page).press('Enter');
}
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

test('one box, in the top bar on every page; Add has none of its own', async ({ page }) => {
	await serve(page, api());
	for (const path of ['/', '/add', '/calendar', '/queue', '/activity', '/settings']) {
		await page.goto(path);
		await expect(box(page)).toBeVisible();
		await expect(page.locator('input[aria-label="Search"]')).toHaveCount(1);
	}
});

test('"/" goes to the box (not while typing elsewhere, nor with a window open); Ctrl+K always', async ({ page }) => {
	await serve(page, api());
	await page.goto('/');
	await page.locator('main').click({ position: { x: 5, y: 5 } });
	await page.keyboard.press('/');
	await expect(box(page)).toBeFocused();
	await expect(box(page)).toHaveValue('');
	// typing in the Library's filter: "/" is a letter there
	const filter = page.getByPlaceholder('Filter');
	await filter.click();
	await page.keyboard.type('a/b');
	await expect(filter).toHaveValue('a/b');
	await expect(filter).toBeFocused();
	await page.keyboard.press('Control+k');
	await expect(box(page)).toBeFocused();
});

test('anywhere but Add: Enter shows the results in a panel under the box; what you have opens its page', async ({ page }) => {
	await serve(page, api());
	await page.goto('/calendar');
	await searchHere(page, 'matrix');
	await expect(panel(page)).toBeVisible();
	await expect(page).toHaveURL(/\/calendar$/); // (it stays)
	const groups = await panel(page).locator('section').evaluateAll((s) => s.map((x) => x.getAttribute('aria-label')));
	expect(groups).toEqual(['In your library', 'Movies', 'TV shows']);
	await expect(panel(page).locator('section[aria-label="Movies"] .qr-row')).toHaveText([/The Matrix Reloaded/, /The Matrix Revolutions/, /The Matrix Resurrections/]);
	// it stays on the screen
	const b = (await panel(page).boundingBox())!;
	expect(b.x).toBeGreaterThanOrEqual(0);
	expect(b.x + b.width).toBeLessThanOrEqual(1280);
	await panel(page).locator('section[aria-label="In your library"] .qr-row').click();
	await expect(page).toHaveURL(/\/title\/t-matrix$/);
	await expect(panel(page)).toHaveCount(0);
});

test('↓ from the box into the rows, ↓ ↑ between them, Esc back to the box; a click elsewhere closes', async ({ page }) => {
	await serve(page, api());
	await page.goto('/calendar');
	await searchHere(page, 'matrix');
	const rows = panel(page).locator('.qr-row');
	await expect(panel(page).locator('section[aria-label="TV shows"]')).toBeVisible(); // (every group in)
	await box(page).press('ArrowDown');
	await expect(rows.nth(0)).toBeFocused();
	await page.keyboard.press('ArrowDown');
	await expect(rows.nth(1)).toBeFocused();
	await page.keyboard.press('ArrowUp');
	await expect(rows.nth(0)).toBeFocused();
	await page.keyboard.press('Escape');
	await expect(panel(page)).toHaveCount(0);
	await expect(box(page)).toBeFocused();
	await box(page).press('Enter');
	await expect(panel(page)).toBeVisible();
	await page.locator('main').click({ position: { x: 5, y: 200 } });
	await expect(panel(page)).toHaveCount(0);
	await expect(box(page)).toHaveValue('matrix'); // (the words stay)
});

test("a new one chosen: Add with its dialog open, the search's results behind", async ({ page }) => {
	await serve(page, api());
	await page.goto('/calendar');
	await searchHere(page, 'matrix');
	await panel(page).locator('.qr-row', { hasText: 'The Matrix Reloaded' }).click();
	await expect(page).toHaveURL(/\/add$/);
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('The Matrix Reloaded');
	await dialog.getByRole('button', { name: 'Close' }).first().click();
	await expect(page.locator('.everything-found section[aria-label="Movies"]')).toBeVisible();
	await expect(box(page)).toHaveValue('matrix');
	await expect(page.getByRole('tablist')).toHaveCount(0);
});

test('See all results: Add, the groups shown, the words in the box', async ({ page }) => {
	await serve(page, api());
	await page.goto('/');
	await searchHere(page, 'matrix');
	await panel(page).getByRole('button', { name: 'See all results ›' }).click();
	await expect(page).toHaveURL(/\/add$/);
	await expect(page.locator('.everything-found')).toBeVisible();
	await expect(page.locator('.by-type')).toBeVisible();
	await expect(box(page)).toHaveValue('matrix');
	await expect(panel(page)).toHaveCount(0);
});

test('on Add: Enter shows the results on the page (no panel); emptied, the tabs come back', async ({ page }) => {
	await serve(page, api());
	await page.goto('/add');
	await searchHere(page, 'matrix');
	await expect(page.locator('.everything-found section[aria-label="Movies"]')).toBeVisible();
	await expect(panel(page)).toHaveCount(0);
	await expect(page.getByRole('tablist')).toHaveCount(0);
	await box(page).fill('');
	await expect(page.getByRole('tablist')).toBeVisible();
	await expect(page.locator('.everything-found')).toHaveCount(0);
});

test("Back from a title's page: Add's search shown again, as it was (its See all too)", async ({ page }) => {
	await serve(page, api());
	await page.goto('/add');
	await searchHere(page, 'matrix');
	await page.locator('section[aria-label="In your library"] .result').click();
	await expect(page).toHaveURL(/\/title\/t-matrix$/);
	await page.goBack();
	await expect(page.locator('.everything-found section[aria-label="Movies"]')).toBeVisible();
	await expect(box(page)).toHaveValue('matrix');
	await expect(page.getByRole('tablist')).toHaveCount(0);
	// from a group opened in place
	await page.locator('.by-type').getByRole('button', { name: 'Movies (4)' }).click();
	await expect(page.locator('.see-bar h2')).toHaveText('Movies');
	await page.locator('.result', { hasText: /^The Matrix/ }).first().click();
	await expect(page).toHaveURL(/\/title\/t-matrix$/);
	await page.goBack();
	await expect(page.locator('.see-bar h2')).toHaveText('Movies');
	await expect(page.locator('.result')).toHaveCount(4);
	await page.goBack();
	await expect(page.locator('.everything-found')).toBeVisible();
});

for (const width of [1400, 1024, 700]) {
	test(`the box grows leftwards from where it is, its right edge staying put; never off the screen (${width} px)`, async ({ page }) => {
		await page.setViewportSize({ width, height: 800 });
		await serve(page, api());
		await page.goto('/calendar');
		const field = page.locator('.ts-field');
		const opener = page.getByRole('button', { name: 'Open search' });
		// (its place in the bar: where the box is, or the 🔍 that opens it)
		const small = (await page.locator('.ts').boundingBox())!;
		if (width > 700) expect((await field.boundingBox())!.width).toBeCloseTo(small.width, 0);
		// (every frame of its opening, from before the click)
		const frames = page.evaluate(
			() =>
				new Promise<{ left: number; right: number }[]>((done) => {
					const seen: { left: number; right: number }[] = [];
					const t0 = performance.now();
					const tick = () => {
						const r = document.querySelector('.ts-field')!.getBoundingClientRect();
						if (r.width) seen.push({ left: r.left, right: r.right });
						if (performance.now() - t0 < 600) requestAnimationFrame(tick);
						else done(seen);
					};
					requestAnimationFrame(tick);
				})
		);
		await (width > 700 ? box(page).click() : opener.click());
		const seen = await frames;
		expect(seen.length).toBeGreaterThan(3);
		const last = seen[seen.length - 1];
		expect(last.right - last.left).toBeGreaterThan(small.width + 20);
		for (const [i, f] of seen.entries()) {
			// never off the screen, not even for a frame
			expect(f.left).toBeGreaterThanOrEqual(15);
			expect(f.right).toBeLessThanOrEqual(width - 15);
			if (width > 700) {
				expect(Math.abs(f.right - (small.x + small.width))).toBeLessThanOrEqual(1);
				if (i) expect(f.left).toBeLessThanOrEqual(seen[i - 1].left + 0.5);
			} else expect(f).toEqual(last); // (hidden behind its 🔍 until then: it opens where it goes)
		}
	});
}

test('a narrow window: a 🔍 that opens the box, which (and its results) stays on the screen', async ({ page }) => {
	await page.setViewportSize({ width: 700, height: 800 });
	await serve(page, api());
	await page.goto('/calendar');
	await expect(box(page)).toBeHidden();
	await page.getByRole('button', { name: 'Open search' }).click();
	await expect(box(page)).toBeFocused();
	const f = (await box(page).boundingBox())!;
	expect(f.x).toBeGreaterThanOrEqual(0);
	expect(f.x + f.width).toBeLessThanOrEqual(700);
	await page.keyboard.type('matrix');
	await page.keyboard.press('Enter');
	const b = (await panel(page).boundingBox())!;
	expect(b.x).toBeGreaterThanOrEqual(0);
	expect(b.x + b.width).toBeLessThanOrEqual(700);
	expect(await overflow(page)).toBeLessThanOrEqual(0);
});

for (const width of [320, 390, 412, 430]) {
	test(`a phone (${width} px): the 🔍 opens the search over the whole screen, results under the box; Back closes it`, async ({ page }) => {
		await page.setViewportSize({ width, height: 760 });
		await serve(page, api());
		await page.goto('/calendar');
		const header = (await page.locator('header').boundingBox())!;
		expect(header.height).toBeLessThan(60); // (one line: ☰, the icons; the menu in the drawer)
		await page.getByRole('button', { name: 'Open search' }).click();
		const sheet = page.locator('.ts.sheet');
		await expect(sheet).toBeVisible();
		const s = (await sheet.boundingBox())!;
		expect(s.x).toBe(0);
		expect(s.width).toBe(width); // (the whole screen, whatever the phone's width)
		await expect(box(page)).toBeFocused();
		await page.keyboard.type('matrix');
		await page.keyboard.press('Enter');
		await expect(sheet.locator('.qr-row', { hasText: 'The Matrix Reloaded' })).toBeVisible();
		expect(await overflow(page)).toBeLessThanOrEqual(0);
		await page.goBack();
		await expect(sheet).toHaveCount(0);
		await expect(page).toHaveURL(/\/calendar$/);
	});
}

test("a phone, on Add with a search made: the 🔍 opens with its words and their results under them; a row opens its page or Add's dialog", async ({ page }) => {
	await page.setViewportSize({ width: 412, height: 800 });
	await serve(page, api());
	await page.goto('/add');
	await page.getByRole('button', { name: 'Open search' }).click();
	await box(page).fill('matrix');
	await box(page).press('Enter');
	const sheet = page.locator('.ts.sheet');
	// (Enter on a phone: the results in the search screen, Add's full ones behind it)
	await expect(sheet.locator('section[aria-label="Movies"]')).toBeVisible();
	await page.getByRole('button', { name: 'Close search' }).click();
	await expect(sheet).toHaveCount(0);
	// opened again: the words there, their results at once, never a blank screen
	await page.getByRole('button', { name: 'Open search' }).click();
	await expect(box(page)).toHaveValue('matrix');
	await expect(sheet.locator('section[aria-label="Movies"] .qr-row').first()).toBeVisible();
	// a new one: Add's dialog for it, the search closed
	await sheet.locator('.qr-row', { hasText: 'The Matrix Reloaded' }).click();
	await expect(page.getByRole('dialog')).toContainText('The Matrix Reloaded');
	await expect(sheet).toHaveCount(0);
	await page.getByRole('dialog').getByRole('button', { name: 'Close' }).first().click();
	// what's here: its page; Back returns to Add, not to the search screen
	await page.getByRole('button', { name: 'Open search' }).click();
	await sheet.locator('section[aria-label="In your library"] .qr-row').click();
	await expect(page).toHaveURL(/\/title\/t-matrix$/);
	await expect(sheet).toHaveCount(0);
	await page.goBack();
	await expect(page).toHaveURL(/\/add$/);
	await expect(page.locator('.ts.sheet')).toHaveCount(0);
});

test('someone who asks for things: the same box; a result chosen opens Explore with its Request dialog', async ({ page }) => {
	await serve(page, api({
		'auth/me': { type: 'user', id: 'u2', name: 'sam', scopes: ['requests:write', 'discovery:read'], via: 'session', language: 'en' },
		'requests/options': { kinds: ['movie', 'series', 'music'], plugin_kinds: [], keep_forever: true, keep_days: [30], profiles: [], default_profiles: {}, series_mode: 'all', minimum_availability: 'released', server_app: 'Plex' },
		'requests/mine': [],
		'requests/library': [],
		'requests/have': { app: 'Plex', tmdb_ids: [] },
		'requests/music-find': { artists: [], songs: [], albums: [], first: 'songs', problem: null, photos: true },
		requests: []
	}));
	await page.goto('/requests');
	await expect(page.locator('input[aria-label="Search"]')).toHaveCount(1);
	await searchHere(page, 'matrix');
	await expect(panel(page).locator('section[aria-label="In your library"]')).toHaveCount(0); // (theirs: no library)
	await panel(page).locator('.qr-row', { hasText: 'The Matrix Reloaded' }).click();
	await expect(page).toHaveURL(/\/explore$/);
	await expect(page.getByRole('dialog')).toContainText('The Matrix Reloaded');
});

// ---- the bar: one line at every width; the menu in a drawer when it doesn't fit ----------

const bar = async (page: Page) => (await page.locator('header').boundingBox())!.height;

for (const width of [1400, 1280, 1100, 1024, 800, 700, 641, 390, 320]) {
	test(`${width} px: the bar is one line`, async ({ page }) => {
		await page.setViewportSize({ width, height: 800 });
		await serve(page, api());
		await page.goto('/');
		await expect(page.locator('header .right')).toBeVisible();
		expect(await bar(page)).toBeLessThan(60);
		expect(await overflow(page)).toBeLessThanOrEqual(0);
		const wide = width >= 1200;
		await expect(page.locator('header nav')).toBeVisible({ visible: wide });
		await expect(page.getByRole('button', { name: 'Menu' })).toBeVisible({ visible: !wide });
	});
}

test('the menu in the drawer: ☰ opens it from the side; a link goes there and closes it; Esc, Back or a click beside it close it', async ({ page }) => {
	await page.setViewportSize({ width: 1024, height: 800 });
	await serve(page, api());
	await page.goto('/');
	const burger = page.getByRole('button', { name: 'Menu' });
	const drawer = page.getByRole('navigation', { name: 'Menu' });
	await burger.click();
	await expect(drawer).toBeVisible();
	await expect(burger).toHaveAttribute('aria-expanded', 'true');
	await expect(drawer.getByRole('link')).toHaveText(['Library', 'Add', 'Calendar', 'Queue', 'Activity', 'Settings']);
	await expect(drawer.getByRole('link', { name: 'Library' })).toHaveAttribute('aria-current', 'page');
	await expect.poll(async () => (await drawer.boundingBox())!.x).toBe(0); // (slid in from the left)
	await drawer.getByRole('link', { name: 'Calendar' }).click();
	await expect(page).toHaveURL(/\/calendar$/);
	await expect(drawer).toHaveCount(0);
	await burger.click();
	await page.keyboard.press('Escape');
	await expect(drawer).toHaveCount(0);
	await expect(burger).toBeFocused();
	await burger.click();
	await page.goBack();
	await expect(drawer).toHaveCount(0);
	await expect(page).toHaveURL(/\/calendar$/); // (Back closed it: still here)
	await burger.click();
	await page.mouse.click(900, 400);
	await expect(drawer).toHaveCount(0);
});

test('one more link (Requests, someone waiting) in a wide window: the menu goes to the drawer rather than a second line', async ({ page }) => {
	await page.setViewportSize({ width: 1200, height: 800 });
	await serve(page, api({ 'requests/summary': { requesters: 2, pending: 3 } }));
	await page.goto('/');
	await expect(page.locator('header .right')).toBeVisible();
	expect(await bar(page)).toBeLessThan(60);
	const burger = page.getByRole('button', { name: 'Menu' });
	await expect(burger).toBeVisible();
	await expect(burger.locator('.burger-dot')).toBeVisible(); // (someone waiting)
	await burger.click();
	await expect(page.getByRole('navigation', { name: 'Menu' }).getByRole('link', { name: /Requests/ })).toContainText('3');
});
