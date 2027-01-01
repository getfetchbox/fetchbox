// The Library's Not in Fetchbox: what you still have that Fetchbox doesn't follow (in your
// library folders, or only on the media server). Marked as Add's cards mark one not in
// Fetchbox (▶ In Plex when Plex has it, else nothing: never a Fetchbox status); a card opens
// Add's dialog in the library folder it's in, its folder there used; a plugin kind's, its own.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const COMIC = { id: 'comics', levels: ['issue'], name: 'Comic', plugin: 'comics', plural: 'Comics', qualities: ['CBZ'], sized: false, sizes: {} };
const base = { overview: '', picture_copy: null, mbid: null, items: null, available_from: null, episodes: null, albums: null, poster_url: null };
const LIB = [{ ...base, id: 't1', kind: 'movie', name: 'Ghostbusters', sort_name: 'ghostbusters', year: 1984, added_at: '2026-12-20T00:00:00Z', tmdb_id: 620, wanted: [{ id: 'w1', state: 'acquired', monitored: true }] }];
const item = (o: Record<string, unknown>) => ({ year: null, poster_url: null, tmdb_id: null, hit: null, artist_mbid: null, album_mbid: null, albums: 0, destination_id: 'd1', library_folder: 'Movies', library_path: '/data/Movies', folder: null, ...o });
const OUT: Record<string, unknown> = {
	movie: { kind: 'movie', reading: false, server: 'Plex', items: [
		item({ key: 'm1', kind: 'movie', name: 'Jurassic Park', year: 1993, where: 'disk', tmdb_id: 329, folder: 'Jurassic Park (1993)' }),
		item({ key: 'm2', kind: 'movie', name: 'The Bourne Identity', year: 2002, where: 'disk', tmdb_id: 2501, library_folder: 'Movies 2160p', library_path: '/data/Movies 2160p', folder: 'The Bourne Identity (2002)' }),
		item({ key: 'm3', kind: 'movie', name: 'TRON: Legacy', year: 2010, where: 'server', tmdb_id: 20526, destination_id: null, library_folder: null, library_path: null })] },
	series: { kind: 'series', reading: false, server: null, items: [] },
	music: { kind: 'music', reading: false, server: null, items: [item({ key: 'a1', kind: 'music', name: 'Radiohead', where: 'disk', artist_mbid: 'a74b1b7f-71a5-4011-9441-d0b5e4122711', albums: 3 })] },
	comics: { kind: 'comics', reading: false, server: null, items: [item({ key: 'c1', kind: 'comics', name: 'Paper Girls', year: 2015, where: 'disk', hit: { ref: 'pg', name: 'Paper Girls', year: 2015, overview: 'Four girls delivering papers in 1988.', poster_url: null, byline: 'Image', facts: [], rating: null, title_id: null }, library_folder: 'Comics', library_path: '/data/Comics', folder: 'Paper Girls' })] }
};

async function open(page: Page, reading = false) {
	let reads = 0;
	await serve(page, {
		titles: { items: LIB, next_cursor: null },
		downloads: [], calendar: [], 'keep/not-kept': [], 'keep/leaving': [],
		'plugins/kinds': [COMIC],
		'library/not-in-fetchbox': (u: URL) => {
			const k = u.searchParams.get('kind') ?? 'movie';
			if (reading && k === 'movie' && reads++ === 0) return { kind: 'movie', reading: true, server: null, items: [] };
			return OUT[k];
		},
		'media-servers/have': (u: URL) => ({ app: 'Plex', tmdb_ids: u.searchParams.get('kind') === 'movie' ? [329, 20526, 620] : [] }),
		'music/artist-photo': { photo: null },
		'discovery/movies/2501': { kind: 'movie', tmdb_id: 2501, name: 'The Bourne Identity', year: 2002, overview: 'Jason Bourne, rescued at sea.', poster_url: null, genres: [], cast: [], backdrops: [] },
		'library/folder-choices': (u: URL) =>
			u.searchParams.get('kind') === 'music'
				? { library_folder: '/data/Music', suggested: 'Radiohead', choices: [{ name: 'Radiohead', match: 'title', files: 30, seasons: 0 }], own: null }
				: { library_folder: '/data/Movies 2160p', suggested: 'The Bourne Identity (2002)', choices: [{ name: 'The Bourne Identity (2002)', match: 'title', files: 1, seasons: 0 }], own: null },
		'music/search': [{ mbid: 'a74b1b7f-71a5-4011-9441-d0b5e4122711', name: 'Radiohead', sort_name: 'Radiohead', type: null, country: null, disambiguation: '', begin_year: null, in_library: null }],
		'discovery/related-artists': [],
		'discovery/related': { name: '', items: [] },
		'trending/downloadable': { movie: {}, series: {}, music: {} },
		'trending/downloadable/check': null,
		'keep/watching': [],
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }, { id: 'p2', name: 'Comics', kind: 'comics', media: 'comics', ladder: [{ name: 'CBZ', qualities: ['CBZ'] }], cutoff: 'CBZ' }],
		destinations: [{ id: 'd1', name: 'Movies', path: '/data/Movies', media_kind: 'movie', is_default: true, recycle: true }, { id: 'd2', name: 'Movies 2160p', path: '/data/Movies 2160p', media_kind: 'movie', is_default: false, recycle: true }, { id: 'd3', name: 'Comics', path: '/data/Comics', media_kind: 'comics', is_default: true, recycle: true }],
		'plugins/kinds/comics/pictures': [], 'plugins/kinds/comics/related': []
	});
	await page.goto('/');
	await page.getByRole('combobox', { name: 'Show' }).selectOption('outside');
}

test('what you still have, marked as Add marks it; never a Fetchbox status', async ({ page }) => {
	await open(page);
	await expect(page.getByRole('heading', { name: /Not in Fetchbox/ })).toContainText('5');
	const card = (name: string) => page.locator('.poster-box', { hasText: name });
	await expect(card('Jurassic Park').locator('.chip.inplex')).toHaveAttribute('title', 'In Plex'); // (on disk, and Plex has it)
	await expect(card('TRON: Legacy').locator('.chip.inplex')).toBeVisible(); // (only Plex)
	await expect(card('The Bourne Identity').locator('.chip')).toHaveCount(0); // (on disk only)
	await expect(card('Radiohead')).toContainText('3 albums on disk');
	await expect(card('Paper Girls')).toContainText('Image · 2015');
	await expect(page.locator('.poster-box .chip.acquired')).toHaveCount(0);
	await expect(page.getByText('Ghostbusters')).toHaveCount(0); // (yours in Fetchbox: not here)
	// the filter and the tabs narrow it as the Library's
	await page.getByRole('textbox', { name: 'Filter titles' }).fill('tron');
	await expect(page.locator('.poster-box')).toHaveCount(1);
	await page.getByRole('textbox', { name: 'Filter titles' }).fill('');
	await page.getByRole('tab', { name: /Movies/ }).click();
	await expect(page.locator('.poster-box')).toHaveCount(3);
});

test('still reading your folders: said, then filled in', async ({ page }) => {
	await open(page, true);
	await page.getByRole('tab', { name: /Movies/ }).click();
	await expect(page.locator('.poster-box')).toHaveCount(3, { timeout: 10_000 });
	await expect(page.getByText('Looking through your library folders…')).toHaveCount(0);
});

test('a card opens Add’s dialog in the folder it’s in, its folder there used', async ({ page }) => {
	await open(page);
	const added = page.waitForRequest((r) => r.method() === 'POST' && /\/api\/v1\/titles(\?|$)/.test(r.url()));
	await page.route(/\/api\/v1\/titles(\?|$)/, (r) => (r.request().method() === 'POST' ? r.fulfill({ status: 201, json: { id: 'new1', name: 'The Bourne Identity' } }) : r.fallback()));
	await page.getByRole('button', { name: 'The Bourne Identity' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Add The Bourne Identity (2002)');
	await expect(dialog.getByRole('combobox', { name: 'Library folder' })).toHaveValue('/data/Movies 2160p');
	await expect(dialog.getByRole('radio', { name: /Use existing: The Bourne Identity \(2002\)/ })).toBeChecked();
	await expect(dialog.getByRole('checkbox', { name: 'Search for it straight away' })).not.toBeChecked();
	await dialog.getByRole('button', { name: 'Add', exact: true }).click();
	const body = (await added).postDataJSON();
	expect(body).toMatchObject({ kind: 'movie', tmdb_id: 2501, title_folder: 'The Bourne Identity (2002)', search: false });
});

test('a comic opens its own dialog, its folder there used', async ({ page }) => {
	await open(page);
	const added = page.waitForRequest((r) => r.method() === 'POST' && r.url().includes('/plugins/kinds/comics/titles'));
	await page.route('**/plugins/kinds/comics/titles**', (r) => r.fulfill({ status: 201, json: { id: 'c9' } }));
	await page.getByRole('tab', { name: /Comics/ }).click();
	await page.getByRole('button', { name: 'Paper Girls' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByRole('radio', { name: 'Use existing: Paper Girls' })).toBeChecked();
	await expect(dialog.getByRole('radio', { name: /New folder/ })).toBeVisible();
	await dialog.getByRole('button', { name: 'Add', exact: true }).click();
	expect((await added).postDataJSON()).toMatchObject({ ref: 'pg', title_folder: 'Paper Girls' });
});

test('an artist whose folder has their albums: not searched for straight away (as a movie’s)', async ({ page }) => {
	await open(page);
	await page.getByRole('tab', { name: /Music/ }).click();
	await page.getByRole('button', { name: 'Radiohead' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.getByRole('radio', { name: /Use existing: Radiohead/ })).toBeChecked();
	await expect(dialog.getByRole('checkbox', { name: 'Search for it straight away' })).not.toBeChecked();
});
