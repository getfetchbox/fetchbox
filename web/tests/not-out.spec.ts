// A movie waiting for its digital or disc release: its title page and poster say only what's
// known. No digital or disc date yet: "No digital or disc out yet", never a guessed date
// (automatic search's start, 90 days after cinemas, is said as that, beside Start searching).
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const day = (n: number) => new Date(Date.now() + n * 86_400_000).toISOString().slice(0, 10);
const movie = (dates: { digital_date?: string | null }) => ({
	id: 't-1', kind: 'movie', tmdb_id: 1, imdb_id: null, tvdb_id: null, name: 'Big Film', sort_name: 'big film', year: 2026, status: 'Released',
	profile_id: 'p1', destination_id: null, monitor_mode: 'all', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null,
	wanted: [{ id: 'w1', title_id: 't-1', state: 'missing', monitored: true, next_search_at: null, last_search_at: null, etag: '"1"' }],
	about: {}, any_size: false, byline: '', facts: [], genres: [], overview: 'A big film.', minimum_availability: 'released', available_from: dates.digital_date ?? day(84), theatrical_date: day(-6), physical_date: null,
	digital_date: dates.digital_date ?? null, episodes: null, albums: null, items: null, meta: {}, etag: '"1"'
});
const api = (t: object) => ({
	'titles/t-1': t,
	titles: { items: [t], next_cursor: null },
	'titles/t-1/files': [],
	'titles/t-1/history': { items: [], next_cursor: null },
	'titles/t-1/versions': { items: [], versions: [] },
	'titles/t-1/pictures': { automatic: null, chosen: false, current: null, options: [] },
	'titles/t-1/folder': { library_folder_id: 'd1', library_folder_name: 'Movies', library_folder_path: '/m', own: false, path: '/m/Big Film (2026)', remembered: false },
	calendar: [],
	'plugins/panels': [],
	'plugins/actions': [],
	'discovery/related': { name: '', items: [] },
	'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }]
});

test('no digital or disc date: said so, never a guessed date', async ({ page }) => {
	await serve(page, api(movie({})));
	await page.goto('/title/t-1');
	await expect(page.getByText('No digital or disc out yet', { exact: true })).toBeVisible();
	await expect(page.getByText(/Not out yet: out/)).toHaveCount(0);
	await expect(page.getByText(/No digital or disc date yet: automatic search starts .+, 90 days after cinemas\./)).toBeVisible();
	// the Library's poster: its hover text the same
	await page.goto('/');
	await expect(page.locator('a.card-poster[href="/title/t-1"] .chip.upcoming').first()).toHaveAttribute('title', /No digital or disc out yet/);
});

test('a digital date known: the date, as before', async ({ page }) => {
	await serve(page, api(movie({ digital_date: day(30) })));
	await page.goto('/title/t-1');
	await expect(page.getByText(/^Not out yet: digitally /)).toBeVisible();
	await expect(page.getByText(/^Automatic search waits until /)).toBeVisible();
	await expect(page.getByText('No digital or disc out yet', { exact: true })).toHaveCount(0);
});
