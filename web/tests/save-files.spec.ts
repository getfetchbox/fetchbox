// Can save files: someone who saves what they ask for to their own device. What's in the
// library says "Ready to save" (never "In Plex" or "Have it" for them), and Save lists its
// files (each with its size, subtitles beside it) and downloads the one picked.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const ME = { type: 'user', id: 'u2', name: 'bro', scopes: ['requests:write', 'discovery:read'], via: 'session', language: 'en' };
const OPTIONS = {
	kinds: ['movie', 'series', 'music'],
	plugin_kinds: [],
	keep_forever: false,
	keep_days: [30, 90],
	profiles: [],
	default_profiles: {},
	series_mode: 'all',
	minimum_availability: 'released',
	server_app: '',
	auto_approve: true,
	version_profiles: [],
	until_watched: false,
	can_save: true,
	on_server: false,
	cant_request: null
};
const FILES = [
	{ target: 'file', id: 'f1', label: '2160p', group: '', name: 'Dune (2021) 2160p.mkv', size: 40_000_000_000, saved_at: null, subtitles: [{ suffix: 'en.srt', name: 'Dune (2021) 2160p.en.srt', size: 90_000, saved_at: null }] },
	{ target: 'file', id: 'f2', label: '1080p', group: '', name: 'Dune (2021) 1080p.mkv', size: 9_000_000_000, saved_at: '2026-12-26T10:00:00Z', subtitles: [] }
];
const REQUEST = {
	id: 'r1', user_id: 'u2', user: 'Bro', kind: 'movie', tmdb_id: 438631, mbid: null, name: 'Dune', year: 2021,
	poster_url: null, overview: null, options: {}, note: null, source: 'discover', keep: 'saved', keep_days: null,
	state: 'approved', reason: null, title_id: 't1', owned_before: false, created_at: '2026-12-20T00:00:00Z',
	decided_at: null, decided_by: null, available_at: '2026-12-21T00:00:00Z', watched_at: null, saved_at: null,
	expires_at: null, keep_asked: false, ended_at: null, restorable: false,
	title: { label: '✓ Have it', tone: 'acquired', held: false }, versions: []
};

async function saving(page: Page): Promise<unknown[]> {
	const asked: unknown[] = [];
	await page.route('**/api/v1/requests/files/link', (r) => {
		const body = r.request().postDataJSON();
		asked.push(body);
		return r.fulfill({ json: { url: '/api/v1/save/tok', name: 'Dune (2021) 2160p.mkv', size: 40_000_000_000 } });
	});
	await page.route('**/api/v1/save/tok', (r) =>
		r.fulfill({ body: 'video', headers: { 'Content-Type': 'application/octet-stream', 'Content-Disposition': 'attachment; filename="Dune (2021) 2160p.mkv"' } })
	);
	return asked;
}

test('My requests: ready to save, and Save downloads the file picked', async ({ page }) => {
	await serve(page, { 'auth/me': ME, 'requests/options': OPTIONS, 'requests/mine': [REQUEST], 'requests/files': FILES });
	const asked = await saving(page);
	await page.goto('/requests');
	const row = page.locator('.row-card', { hasText: 'Dune' });
	await expect(row.getByText('Ready to save')).toBeVisible();
	await expect(row).toContainText('Keep until saved');
	await row.getByRole('button', { name: 'Save' }).click();
	const dialog = page.getByRole('dialog', { name: 'Save Dune' });
	await expect(dialog).toContainText('Plays in VLC or a similar player');
	await expect(dialog.locator('li').first()).toContainText('2160p');
	await expect(dialog.locator('li').first()).toContainText('40.0 GB');
	await expect(dialog.locator('li').nth(1)).toContainText('saved');
	const download = page.waitForEvent('download');
	await dialog.locator('li').first().getByRole('button', { name: 'Save' }).click();
	expect((await download).suggestedFilename()).toBe('Dune (2021) 2160p.mkv');
	expect(asked).toEqual([{ title_id: 't1', target: 'file', id: 'f1', part: null }]);
	// subtitles beside it: their own Save
	await dialog.getByRole('button', { name: 'en.srt' }).click();
	await expect.poll(() => asked.length).toBe(2);
	expect(asked[1]).toEqual({ title_id: 't1', target: 'sub', id: 'f1', part: 'en.srt' });
});

test("Discover: what's here is Ready to save for them, and opens Save", async ({ page }) => {
	const movie = (tmdb_id: number, name: string) => ({
		kind: 'movie', tmdb_id, name, original_name: null, original_language: null, year: 2021, released: '2021-10-22',
		overview: `${name}.`, poster_url: null, rating: null, votes: null, animation: null, backdrop_url: null, genre_ids: [], title_id: tmdb_id === 438631 ? 't1' : null
	});
	await serve(page, {
		'auth/me': ME,
		'requests/options': OPTIONS,
		'requests/mine': [],
		'requests/library': [{ title_id: 't1', kind: 'movie', tmdb_id: 438631, mbid: null, ref: null, state: { label: '✓ Have it', tone: 'acquired', held: false } }],
		'requests/have': { app: '', tmdb_ids: [] },
		'requests/files': FILES,
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [{ key: 'trending', service: '', service_logo: null, because: '', watched: false, items: [movie(438631, 'Dune'), movie(1, 'Other')] }], genres: [], moods: [] }
	});
	await page.goto('/explore');
	const card = page.locator('.track .card', { hasText: 'Dune' });
	await expect(card.locator('.chip')).toHaveAttribute('title', 'Ready to save'); // (never "Have it")
	await card.click();
	await expect(page.getByRole('dialog', { name: 'Save Dune' })).toBeVisible();
});

// The admin, away from home: any title with files has Save a copy, the same dialog
const FILM = {
	id: 't1', kind: 'movie', tmdb_id: 438631, imdb_id: null, tvdb_id: null, name: 'Dune', sort_name: 'dune', year: 2021, status: 'Released',
	profile_id: 'p1', destination_id: null, monitor_mode: 'all', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null,
	wanted: [{ id: 'w1', title_id: 't1', state: 'acquired', monitored: true, next_search_at: null, last_search_at: null, etag: '"1"' }],
	about: {}, any_size: false, byline: '', facts: [], genres: [], overview: '', minimum_availability: 'released', available_from: '2021-10-22', theatrical_date: null, physical_date: null,
	digital_date: null, episodes: null, albums: null, items: null, meta: {}, etag: '"1"'
};
const FILE = { id: 'mf1', relative_path: 'Dune (2021)/Dune (2021) 2160p.mkv', size: 40_000_000_000, quality: { name: 'WEBDL-2160p', resolution: 2160 }, items: ['w1'] };
const titlePage = (files: unknown[]) => ({
	'titles/t1': FILM,
	'titles/t1/files': files,
	'titles/t1/history': { items: [], next_cursor: null },
	'titles/t1/versions': { items: [], versions: [] },
	'titles/t1/pictures': { automatic: null, chosen: false, current: null, options: [] },
	'titles/t1/folder': { library_folder_id: 'd1', library_folder_name: 'Movies', library_folder_path: '/m', own: false, path: '/m/Dune (2021)', remembered: false },
	'requests/files': FILES,
	calendar: [],
	'plugins/panels': [],
	'plugins/actions': [],
	'discovery/related': { name: '', items: [] },
	'quality-profiles': [{ id: 'p1', name: '2160p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 2160p', qualities: ['WEBDL-2160p'] }], cutoff: 'WEB 2160p' }]
});

test("the admin's title page: Save a copy lists its files and downloads the one picked", async ({ page }) => {
	await serve(page, titlePage([FILE]));
	const asked = await saving(page);
	await page.goto('/title/t1');
	await page.locator('summary[aria-label="More actions"]').first().click();
	const items = await page.getByRole('menuitem').allTextContents();
	await page.getByRole('menuitem', { name: 'Save a copy' }).click();
	const dialog = page.getByRole('dialog', { name: 'Save Dune' });
	await expect(dialog).toContainText('2160p');
	const download = page.waitForEvent('download');
	await dialog.getByRole('button', { name: 'Save' }).first().click();
	expect((await download).suggestedFilename()).toBe('Dune (2021) 2160p.mkv');
	expect(asked).toEqual([{ title_id: 't1', target: 'file', id: 'f1', part: null }]);
});

test('nothing downloaded yet: no Save a copy', async ({ page }) => {
	await serve(page, titlePage([]));
	await page.goto('/title/t1');
	await expect(page.getByRole('heading', { name: /Dune/ })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Search missing' })).toBeVisible();
	await page.locator('summary[aria-label="More actions"]').first().click();
	await expect(page.getByRole('menuitem', { name: 'Save a copy' })).toHaveCount(0);
});

test("a title's ⋯ menu in sections: getting it, files, info and pictures, Remove; no empty section's line", async ({ page }) => {
	await serve(page, titlePage([FILE]));
	await page.goto('/title/t1');
	await page.locator('summary[aria-label="More actions"]').first().click();
	const menu = page.getByRole('menu');
	const seq = await menu.evaluate((m) =>
		[...m.children].filter((e) => getComputedStyle(e).display !== 'none').map((e) => (e.tagName === 'HR' ? '—' : (e.textContent ?? '').trim()))
	);
	expect(seq).toEqual([
		'Choose a release', 'Download a different release', '—',
		'File info', 'Show file sizes', 'Save a copy', 'Rescan folder', '—',
		'Refresh info', 'Change poster', 'Change background', '—',
		'Remove…'
	]);
});
