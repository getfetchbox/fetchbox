// Search by subject: "food" shows the names that match first, then a row "About “food”"
// of titles about it (Chef, The Menu), saying which subjects it found; a title in both
// isn't shown twice; with no name matching, the subject row is the answer. Music: albums
// tagged with the words.
import { expect, test } from '@playwright/test';
import { openSearch, toPage, searchType, serve } from './app.ts';

// (the box searches everything, on Enter)
const search = async (page: import('@playwright/test').Page, words: string) => {
	await openSearch(page);
	const box = page.getByRole('textbox', { name: 'Search' });
	await box.fill(words);
	await box.press('Enter');
	await toPage(page);
};

const movie = (tmdb_id: number, name: string, year: number) => ({ kind: 'movie', tmdb_id, name, year, overview: '', poster_url: null });
const FOOD_INC = movie(18570, 'Food, Inc.', 2008);
const CHEF = movie(212778, 'Chef', 2014);
const MENU = movie(593643, 'The Menu', 2022);
const BASE = {
	'discovery/people': [],
	'trending/downloadable': { movie: {}, series: {}, music: {} },
	'keep/watching': []
};

test('titles about a subject, after the names that match', async ({ page }) => {
	await serve(page, {
		...BASE,
		'discovery/search': (u: URL) => (u.searchParams.get('q') === 'food' && u.searchParams.get('kind') === 'movie' ? [FOOD_INC] : []),
		'discovery/about': (u: URL) =>
			u.searchParams.get('q') === 'food'
				? { subjects: ['food', 'food truck'], items: [MENU, CHEF, FOOD_INC] }
				: { subjects: [], items: [] }
	});
	await page.goto('/add');
	await search(page, 'food');
	const row = page.getByRole('heading', { name: /About “food”/ });
	await expect(row).toBeVisible();
	await expect(row).toContainText('food · food truck');
	await expect(page.getByRole('button', { name: /The Menu/ })).toBeVisible();
	await expect(page.getByRole('button', { name: /^Add Chef/ })).toBeVisible();
	// the name match first, and only once (not again in the subject row)
	await expect(page.getByRole('button', { name: /Food, Inc\./ })).toHaveCount(1);
	const names = await page.locator('[data-poster-grid]').allInnerTexts();
	expect(names[0]).toContain('Food, Inc.');
});

test('no name matches: the subject row is the answer', async ({ page }) => {
	await serve(page, {
		...BASE,
		'discovery/search': [],
		'discovery/about': { subjects: ['heist'], items: [movie(1, 'Heat', 1995)] }
	});
	await page.goto('/add');
	await search(page, 'heist');
	await expect(page.getByRole('heading', { name: /About “heist”/ })).toBeVisible();
	await expect(page.getByText(/No .* found for/)).toHaveCount(0);
});

test('words that are no subject: no row', async ({ page }) => {
	await serve(page, {
		...BASE,
		'discovery/search': (u: URL) => (u.searchParams.get('kind') === 'movie' ? [movie(155, 'The Dark Knight', 2008)] : []),
		'discovery/about': { subjects: [], items: [] }
	});
	await page.goto('/add');
	await search(page, 'the dark knight');
	await expect(page.getByRole('button', { name: /The Dark Knight/ })).toBeVisible();
	await expect(page.getByRole('heading', { name: /About/ })).toHaveCount(0);
});

test('albums about a subject', async ({ page }) => {
	await serve(page, {
		...BASE,
		'music/find': { songs: [], albums: [], artists: [], first: 'albums', problem: null, photos: true },
		'music/subject': {
			subjects: ['christmas'],
			albums: [{ mbid: 'rg1', title: 'Merry Christmas', artist: 'Mariah Carey', artist_mbid: 'm1', kind: 'album', year: 1994, cover: null, artist_in_library: null }]
		}
	});
	await page.goto('/add');
	// (music's subjects: in its whole search)
	await searchType(page, 'Music', 'christmas');
	await expect(page.getByRole('heading', { name: /About “christmas”/ })).toBeVisible();
	await expect(page.getByRole('button', { name: /Merry Christmas/ })).toBeVisible();
	await expect(page.getByText(/Nothing found for/)).toHaveCount(0);
});

test('at phone width the subjects wrap, never wider than the screen', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 700 });
	await serve(page, {
		...BASE,
		'discovery/search': [],
		'discovery/about': {
			subjects: ['food', 'food truck', 'fast food', 'food critic', 'food competition', 'street food'],
			items: [CHEF, MENU]
		}
	});
	await page.goto('/add');
	await search(page, 'food');
	await expect(page.getByRole('heading', { name: /About “food”/ })).toBeVisible();
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide).toBeLessThanOrEqual(0);
});
