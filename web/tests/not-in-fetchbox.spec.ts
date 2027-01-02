// The Library's Not in Fetchbox: what you still have that Fetchbox doesn't follow (in your
// library folders, or only on the media server). Marked as Add's cards mark one not in
// Fetchbox (▶ In Plex when Plex has it, else nothing: never a Fetchbox status); a card opens
// Add's dialog in the library folder it's in, its folder there used; a plugin kind's, its own.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const COMIC = { id: 'comics', levels: ['issue'], name: 'Comic', plugin: 'comics', plural: 'Comics', qualities: ['CBZ'], sized: false, sizes: {} };
const base = { overview: '', picture_copy: null, mbid: null, items: null, available_from: null, episodes: null, albums: null, poster_url: null };
const LIB = [{ ...base, id: 't1', kind: 'movie', name: 'Ghostbusters', sort_name: 'ghostbusters', year: 1984, added_at: '2026-12-20T00:00:00Z', tmdb_id: 620, wanted: [{ id: 'w1', state: 'acquired', monitored: true }] }];
const item = (o: Record<string, unknown>) => ({ year: null, poster_url: null, tmdb_id: null, hit: null, artist_mbid: null, album_mbid: null, albums: 0, destination_id: 'd1', library_folder: 'Movies', library_path: '/data/Movies', folder: null, paths: [], files: 0, size: 0, ...o });
const OUT: Record<string, unknown> = {
	movie: { kind: 'movie', reading: false, server: 'Plex', items: [
		item({ key: 'm1', kind: 'movie', name: 'Jurassic Park', year: 1993, where: 'disk', tmdb_id: 329, folder: 'Jurassic Park (1993)' }),
		item({ key: 'm2', kind: 'movie', name: 'The Bourne Identity', year: 2002, where: 'disk', tmdb_id: 2501, library_folder: 'Movies 2160p', library_path: '/data/Movies 2160p', folder: 'The Bourne Identity (2002)', paths: ['The Bourne Identity (2002)'], files: 2, size: 4_000_000_000 }),
		item({ key: 'm3', kind: 'movie', name: 'TRON: Legacy', year: 2010, where: 'server', tmdb_id: 20526, destination_id: null, library_folder: null, library_path: null })] },
	series: { kind: 'series', reading: false, server: null, items: [] },
	music: { kind: 'music', reading: false, server: null, items: [item({ key: 'a1', kind: 'music', name: 'Radiohead', where: 'disk', artist_mbid: 'a74b1b7f-71a5-4011-9441-d0b5e4122711', albums: 3, destination_id: 'd4', library_folder: 'Music', library_path: '/data/Music' })] },
	comics: { kind: 'comics', reading: false, server: null, items: [item({ key: 'c1', kind: 'comics', name: 'Paper Girls', year: 2015, where: 'disk', hit: { ref: 'pg', name: 'Paper Girls', year: 2015, overview: 'Four girls delivering papers in 1988.', poster_url: null, byline: 'Image', facts: [], rating: null, title_id: null }, library_folder: 'Comics', library_path: '/data/Comics', folder: 'Paper Girls' })] }
};

async function open(page: Page, reading = false, music: unknown[] = []) {
	let reads = 0;
	await serve(page, {
		titles: { items: LIB, next_cursor: null },
		downloads: [], calendar: [], 'keep/not-kept': [], 'keep/leaving': [],
		'plugins/kinds': [COMIC],
		'library/not-in-fetchbox': (u: URL) => {
			const k = u.searchParams.get('kind') ?? 'movie';
			if (reading && k === 'movie' && reads++ === 0) return { kind: 'movie', reading: true, server: null, items: [] };
			const o = OUT[k] as { items: unknown[] };
			return k === 'music' && music.length ? { ...o, items: [...o.items, ...music] } : o;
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
		destinations: [{ id: 'd1', name: 'Movies', path: '/data/Movies', media_kind: 'movie', is_default: true, recycle: true }, { id: 'd2', name: 'Movies 2160p', path: '/data/Movies 2160p', media_kind: 'movie', is_default: false, recycle: true }, { id: 'd3', name: 'Comics', path: '/data/Comics', media_kind: 'comics', is_default: true, recycle: true }, { id: 'd4', name: 'Music', path: '/data/Music', media_kind: 'music', is_default: true, recycle: true }],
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

/** Requests of a method to a path, answered with `answer`; their bodies and query strings. */
async function capture(page: Page, method: string, path: RegExp, answer: unknown = {}) {
	const seen: { body: unknown; query: URLSearchParams }[] = [];
	await page.route(path, (r) => {
		if (r.request().method() !== method) return r.fallback();
		seen.push({ body: r.request().postDataJSON(), query: new URL(r.request().url()).searchParams });
		return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(answer) });
	});
	return seen;
}

test('Select: the ticked ones added as their Add dialogs add them, left as they open', async ({ page }) => {
	await open(page);
	const titles = await capture(page, 'POST', /\/api\/v1\/titles(\?|$)/, { job_id: 'j1' });
	const artists = await capture(page, 'POST', /\/api\/v1\/music\/artists(\?|$)/, { job_id: 'j2' });
	const comics = await capture(page, 'POST', /\/api\/v1\/plugins\/kinds\/comics\/titles(\?|$)/, { job_id: 'j3' });
	await page.getByRole('button', { name: 'Select', exact: true }).click();
	for (const n of ['Jurassic Park', 'The Bourne Identity', 'TRON: Legacy', 'Radiohead', 'Paper Girls']) await page.getByRole('button', { name: `Select ${n}` }).click();
	await expect(page.getByRole('toolbar')).toContainText('5 selected');
	await page.getByRole('button', { name: 'Add to Fetchbox' }).click();
	await expect(page.getByText('Added 5 to Fetchbox.')).toBeVisible();
	expect(titles.map((t) => t.body)).toEqual([
		{ kind: 'movie', tmdb_id: 329, search: false, hold: true, title_folder: 'Jurassic Park (1993)' }, // (its kind's folder: not sent, as the dialog)
		{ kind: 'movie', tmdb_id: 2501, search: false, hold: true, folder: '/data/Movies 2160p', title_folder: 'The Bourne Identity (2002)' },
		{ kind: 'movie', tmdb_id: 20526, search: false, hold: true } // (only in Plex: nothing downloaded)
	]);
	expect(titles.every((t) => t.query.get('background') === 'true')).toBe(true);
	expect(artists[0].body).toEqual({ mbid: 'a74b1b7f-71a5-4011-9441-d0b5e4122711', monitor_mode: 'future', search: false });
	expect(comics[0].body).toEqual({ ref: 'pg', monitor: 'all', title_folder: 'Paper Girls' });
	await expect(page.locator('.poster-box')).toHaveCount(0); // (added: gone from the list)
	await expect(page.getByRole('toolbar')).toHaveCount(0);
});

test('Select: Delete files asks first (how many, how big, recycled), leaves what only Plex has', async ({ page }) => {
	await open(page);
	const deleted = await capture(page, 'POST', /\/api\/v1\/library\/not-in-fetchbox\/delete$/, { deleted: 1, failed: [] });
	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await page.getByRole('button', { name: 'Select The Bourne Identity' }).click();
	await page.getByRole('button', { name: 'Select TRON: Legacy' }).click();
	await page.getByRole('button', { name: 'Delete files…' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Delete the files of 1 title?');
	await expect(dialog).toContainText("Their 2 files (4.0 GB) go to the library folders' recycle folders");
	await expect(dialog).toContainText('1 only in Plex');
	await dialog.getByRole('button', { name: 'Delete files' }).click();
	await expect.poll(() => deleted.length).toBe(1);
	expect(deleted[0].body).toEqual({ kind: 'movie', keys: ['m2'] });
	await expect(page.getByText('Deleted the files of 1.')).toBeVisible();
	await expect(page.locator('.poster-box', { hasText: 'The Bourne Identity' })).toHaveCount(0);
	await expect(page.locator('.poster-box', { hasText: 'TRON: Legacy' })).toHaveCount(1);
});

test('a long list: some at first, more as you scroll to its end (every filter)', async ({ page }) => {
	const many = Array.from({ length: 150 }, (_, n) => item({ key: `k${n}`, kind: 'movie', name: `Film ${String(n).padStart(3, '0')}`, where: 'disk', tmdb_id: 1000 + n }));
	const was = OUT.movie;
	OUT.movie = { kind: 'movie', reading: false, server: null, items: many };
	try {
		await open(page);
		await page.getByRole('tab', { name: /Movies/ }).click();
		await expect(page.getByRole('heading', { name: /Not in Fetchbox/ })).toContainText('150');
		await expect(page.locator('.poster-box')).toHaveCount(60);
		await page.locator('.poster-box').last().scrollIntoViewIfNeeded();
		await expect(page.locator('.poster-box')).toHaveCount(120);
		await page.locator('.poster-box').last().scrollIntoViewIfNeeded();
		await expect(page.locator('.poster-box')).toHaveCount(150);
		// Select all: every one, not only those shown
		await page.getByRole('button', { name: 'Select', exact: true }).click();
		await page.getByRole('button', { name: 'Select all 150' }).click();
		await expect(page.getByRole('toolbar')).toContainText('150 selected');
	} finally {
		OUT.movie = was;
	}
});

test('read again while it’s still reading: the pictures stay put, never cleared and faded in again', async ({ page }) => {
	const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
	let photos = 0;
	await serve(page, {
		titles: { items: LIB, next_cursor: null },
		downloads: [], calendar: [], 'keep/not-kept': [], 'keep/leaving': [],
		// (a long music folder: still reading, each answer a new list of the same things)
		'library/not-in-fetchbox': (u: URL) => {
			const k = u.searchParams.get('kind') ?? 'movie';
			const o = JSON.parse(JSON.stringify(OUT[k] ?? { kind: k, reading: false, server: null, items: [] }));
			if (k === 'movie') o.items[0].poster_url = PNG;
			if (k === 'music') o.reading = true;
			return o;
		},
		'music/artist-photo': () => (photos++, { photo: PNG })
	});
	await page.goto('/');
	await page.getByRole('combobox', { name: 'Show' }).selectOption('outside');
	const shown = (name: string) => page.locator('.poster-box', { hasText: name }).locator('img.shown');
	await expect(shown('Radiohead')).toHaveCount(1);
	await expect(shown('Jurassic Park')).toHaveCount(1);
	// each picture's element marked; watched for ever being hidden again, while two more reads come
	await page.evaluate(() => {
		const w = window as unknown as { hidden: number };
		w.hidden = 0;
		for (const img of document.querySelectorAll('.poster-box img')) {
			img.setAttribute('data-first', '');
			new MutationObserver(() => img.classList.contains('shown') || w.hidden++).observe(img, { attributes: true, attributeFilter: ['class', 'src'] });
		}
	});
	await page.waitForTimeout(9000);
	expect(await page.evaluate(() => (window as unknown as { hidden: number }).hidden)).toBe(0);
	await expect(page.locator('.poster-box img[data-first].shown')).toHaveCount(await page.locator('.poster-box img').count());
	expect(photos).toBe(1);
});

test('compilations: one card, said why it can’t be added; Select deletes their files', async ({ page }) => {
	const various = item({ key: 'disk:d4:compilations', kind: 'music', name: 'Compilations', compilations: true, where: 'disk', albums: 2, destination_id: 'd4', library_folder: 'Music', library_path: '/data/Music', folder: 'Various Artists', paths: ['Various Artists/The Classical Experience 2', 'Various Artists/Pure Moods'], files: 36, size: 900_000_000 });
	await open(page, false, [various]);
	const card = page.locator('.poster-box', { hasText: 'Compilations' });
	await expect(card).toContainText('2 albums on disk');
	await card.getByRole('button').click();
	await expect(page.getByRole('status').filter({ hasText: 'no one artist to add them as' })).toBeVisible();
	await expect(page.getByRole('dialog')).toHaveCount(0); // (no Add dialog: nobody's to add)
	// Select, Add: not added, said why; Delete files: theirs deleted
	const added = await capture(page, 'POST', /\/api\/v1\/music\/artists$/, {});
	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await page.getByRole('button', { name: 'Select Compilations' }).click();
	await page.getByRole('button', { name: 'Add to Fetchbox' }).click();
	await expect(page.getByText(/no one artist to add them as/)).toBeVisible();
	expect(added.length).toBe(0);
	const deleted = await capture(page, 'POST', /\/api\/v1\/library\/not-in-fetchbox\/delete$/, { deleted: 1, failed: [] });
	await page.getByRole('button', { name: 'Delete files…' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('36 files');
	await dialog.getByRole('button', { name: 'Delete files' }).click();
	await expect.poll(() => deleted.length).toBe(1);
	expect(deleted[0].body).toEqual({ kind: 'music', keys: ['disk:d4:compilations'] });
	await expect(card).toHaveCount(0);
});
