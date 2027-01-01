// Choose a release: a download that can't start (taken already, the release gone) says why
// in the window itself, which stays open to pick another; one that starts closes it.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const movie = {
	id: 't-1', kind: 'movie', tmdb_id: 1, imdb_id: null, tvdb_id: null, name: 'Big Film', sort_name: 'big film', year: 2020, status: 'Released',
	profile_id: 'p1', destination_id: null, monitor_mode: 'all', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null,
	wanted: [{ id: 'w1', title_id: 't-1', state: 'missing', monitored: true, next_search_at: null, last_search_at: null, etag: '"1"' }],
	about: {}, any_size: false, byline: '', facts: [], genres: [], overview: 'A big film.', minimum_availability: 'released', available_from: '2020-01-01', theatrical_date: '2020-01-01', physical_date: null,
	digital_date: '2020-01-01', episodes: null, albums: null, items: null, meta: {}, etag: '"1"'
};
const release = (id: string, title: string, dubbed = false) => ({
	release_id: id,
	dubbed,
	candidate: { title, source_id: 'i1', source_name: 'One', priority: 25, size: 8e9, seeders: 143, protocol: 'torrent', categories: [], indexer_flags: [] },
	parsed: {}, quality: 'Bluray-1080p', tier: 'Bluray 1080p', format_score: 0, matched_formats: [], cutoff_met: true, episodes: [], season_pack: false, rejections: [], accepted: true
});

async function open(page: Page, answer: { status: number; body: object }) {
	await serve(page, {
		'titles/t-1': movie,
		titles: { items: [movie], next_cursor: null },
		'titles/t-1/files': [],
		'titles/t-1/history': { items: [], next_cursor: null },
		'titles/t-1/versions': { items: [], versions: [] },
		'titles/t-1/pictures': { automatic: null, chosen: false, current: null, options: [] },
		'titles/t-1/folder': { library_folder_id: 'd1', library_folder_name: 'Movies', library_folder_path: '/m', own: false, path: '/m/Big Film (2020)', remembered: false },
		calendar: [],
		'plugins/panels': [],
		'plugins/actions': [],
		'discovery/related': { name: '', items: [] },
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'Bluray 1080p', qualities: ['Bluray-1080p'] }], cutoff: 'Bluray 1080p' }],
		releases: { wanted_item_id: 'w1', title_id: 't-1', season: null, indexers_searched: 1, releases: [release('r1', 'Big.Film.2020.1080p.BluRay-ONE'), release('r2', 'Big.Film.2020.1080p.BluRay-TWO'), release('r3', 'Big.Film.2020.DUBBED.1080p.BluRay-THREE', true)], picks: ['r1'], failures: [] }
	});
	await page.route('**/api/v1/grabs', (r) =>
		r.request().method() === 'POST' ? r.fulfill({ status: answer.status, contentType: 'application/problem+json', body: JSON.stringify(answer.body) }) : r.fallback()
	);
	await page.goto('/title/t-1');
	await page.locator('summary[aria-label="More actions"]').first().click();
	await page.getByRole('menuitem', { name: 'Choose a release' }).click();
	const win = page.locator('dialog[open]');
	await expect(win).toContainText('Big.Film.2020.1080p.BluRay-TWO');
	return win;
}

test("one that can't start says why, in the window", async ({ page }) => {
	const win = await open(page, { status: 409, body: { type: 'about:blank', title: 'Conflict', status: 409, detail: 'already being downloaded (grabbed): wanted item w1; remove that download first' } });
	await win.locator('li', { hasText: 'BluRay-TWO' }).getByRole('button', { name: 'Download' }).click();
	await expect(win.getByRole('alert')).toContainText('already being downloaded');
	await expect(win).toBeVisible(); // still open, to pick another
});

test('one that starts closes the window', async ({ page }) => {
	const win = await open(page, { status: 201, body: { id: 'g1', release_title: 'Big.Film.2020.1080p.BluRay-TWO', reason: 'manual', wanted_item_ids: ['w1'] } });
	await win.locator('li', { hasText: 'BluRay-TWO' }).getByRole('button', { name: 'Download' }).click();
	await expect(page.locator('dialog[open]')).toHaveCount(0);
	await expect(page.getByText(/Big\.Film\.2020\.1080p\.BluRay-TWO/).first()).toBeVisible();
});

test('a dub is marked Dubbed, with why in its hover text', async ({ page }) => {
	const win = await open(page, { status: 201, body: {} });
	const dub = win.locator('li', { hasText: 'BluRay-THREE' }).locator('.badge.dubbed');
	await expect(dub).toHaveText('Dubbed');
	await expect(dub).toHaveAttribute('title', /original audio is chosen first/);
	await expect(win.locator('li', { hasText: 'BluRay-ONE' }).locator('.badge.dubbed')).toHaveCount(0);
});
