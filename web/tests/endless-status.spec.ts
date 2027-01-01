// A genre's (or mood's) page loads more as it's scrolled: every page's posters show their
// status (in the library, on the media server), not only the first page's.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const movie = (tmdb_id: number, title_id: string | null = null) => ({
	kind: 'movie', tmdb_id, name: `Film ${tmdb_id}`, original_name: null, original_language: null,
	year: 2026, released: '2026-06-01', overview: '', poster_url: null, rating: null, votes: null,
	animation: null, backdrop_url: null, genre_ids: [28], title_id
});
const pageOf = (n: number) => Array.from({ length: 20 }, (_, k) => {
	const id = n * 100 + k;
	return movie(id, k === 0 ? `t-${id}` : null);
});
const mark = (seeders: number) => ({ quality: '1080p', seeders, checked_at: new Date().toISOString(), episode: '', album: '' });
const title = (id: number) => ({ id: `t-${id}`, kind: 'movie', tmdb_id: id, name: `Film ${id}`, wanted: [{ state: 'acquired', monitored: true }], episodes: null, albums: null, items: null, available_from: null });

test('every page of a genre shows its posters\' statuses, not only the first', async ({ page }) => {
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [{ key: 'trending', service: '', service_logo: null, because: '', watched: false, items: pageOf(9).slice(0, 8) }], genres: [{ id: 28, name: 'Action', backdrop_url: null }], moods: [] },
		'trending/explore/genre': (u: URL) => { const p = Number(u.searchParams.get('page')); return p <= 3 ? pageOf(p) : []; },
		'media-servers/have': { app: 'Plex', tmdb_ids: [101, 201, 301], imdb_ids: [] },
		'trending/downloadable': { movie: { '102': mark(50), '202': mark(50) }, series: {}, music: {} },
		'trending/downloadable/check': (u: URL) => (['105', '205', '305'].includes(u.searchParams.get('tmdb_id') ?? '') ? mark(40) : null),
		titles: { items: [title(100), title(200), title(300)], next_cursor: null }
	});
	await page.goto('/add');
	await page.getByRole('button', { name: /Action/ }).first().click();
	const card = (id: number) => page.locator(`.grid .card[aria-label="Film ${id}"]`);
	await expect(card(100).locator('.chip')).toHaveCount(1);
	await expect(card(101).locator('.chip.inplex')).toHaveCount(1);
	for (let n = 0; n < 6; n++) { await page.mouse.wheel(0, 3000); await page.waitForTimeout(300); }
	await expect(card(300)).toHaveCount(1);
	for (const id of [200, 300]) await expect(card(id).locator('.chip')).toHaveCount(1);
	for (const id of [201, 301]) await expect(card(id).locator('.chip.inplex')).toHaveCount(1);
	await expect(card(202).locator('.ready')).toHaveCount(1);
	await card(305).scrollIntoViewIfNeeded();
	await expect(card(305).locator('.ready')).toHaveCount(1, { timeout: 8000 });
	await card(205).scrollIntoViewIfNeeded();
	await expect(card(205).locator('.ready')).toHaveCount(1, { timeout: 8000 });
});

test('the Library shows every title, past the first 500, with its status', async ({ page }) => {
	const t = (n: number) => ({ id: `t-${n}`, kind: 'movie', tmdb_id: n, name: `Film ${n}`, wanted: [{ state: n % 2 ? 'acquired' : 'missing', monitored: true }], episodes: null, albums: null, items: null, available_from: null, added_at: '2026-01-01T00:00:00Z' });
	await serve(page, {
		calendar: [],
		titles: (u: URL) => (u.searchParams.get('cursor') === 'c2' ? { items: [t(501), t(502)], next_cursor: null } : { items: Array.from({ length: 500 }, (_, n) => t(n + 1)), next_cursor: 'c2' })
	});
	await page.goto('/');
	// (the grid shows more as you scroll: found with the filter, as you would)
	await page.getByRole('textbox', { name: 'Filter titles' }).fill('Film 50');
	await expect(page.locator('a.card-poster[href="/title/t-501"] .chip.acquired').first()).toBeAttached();
	await expect(page.locator('a.card-poster[href="/title/t-502"] .chip.missing').first()).toBeAttached();
});
