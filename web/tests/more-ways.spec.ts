// More ways to get what you want: the plugins to install in Settings > Plugins, connecting
// an AI assistant (its key, its configuration with this address, "connected"), following
// someone from their page, and completing your collections on the Add page (films, a
// show's seasons, an artist's albums), each getting what's ticked.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';
import CONFIG from './fixtures/config.json' with { type: 'json' };
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

// what every Settings page asks for (the lists it reads), answered empty
const SETTINGS = {
	...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages', 'quality-profiles', 'plugins/kinds', 'destinations', 'users', 'users/saving', 'users/media-users', 'auth/keys', 'auth/websites', 'notifications/targets', 'notifications/events', 'notifications/kinds', 'plugins/directory'].map((k) => [k, []])),
	'system/config': CONFIG,
	'library/naming-options': NAMING,
	'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
	titles: { items: [], total: 0 }
};

/** Requests of a method to a path (after /api/v1/), answered with `answer`; their bodies. */
async function capture(page: Page, method: string, path: RegExp, answer: unknown = {}): Promise<unknown[]> {
	const seen: unknown[] = [];
	await page.route(path, (r) => {
		if (r.request().method() !== method) return r.fallback();
		seen.push(r.request().postDataJSON());
		return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(answer) });
	});
	return seen;
}

const COMICS = {
	id: 'comics', name: 'Comics', description: 'Comics from ComicVine and manga from AniList.', version: '0.12.0', homepage: null,
	permissions: [{ id: 'network', words: 'Uses the network' }], hosts: ['comicvine.gamespot.com', 'graphql.anilist.co'],
	kinds: ['Comics'], applies_to: [], needs: ['ComicVine API key'],
	url: 'https://github.com/getfetchbox/fetchbox/releases/latest/download/fetchbox_comics-0.12.0-py3-none-any.whl', installed: null
};

test('plugins to install: what each does, reaches and needs; Install asks, then installs', async ({ page }) => {
	await serve(page, { ...SETTINGS, 'plugins/directory': [COMICS, { ...COMICS, id: 'books', name: 'Books', installed: '0.7.0' }] });
	const installed = await capture(page, 'POST', /\/api\/v1\/plugins\/install-url$/, { id: 'comics' });
	await page.goto('/settings/plugins');
	await expect(page.getByRole('heading', { name: 'More plugins' })).toBeVisible();
	const card = page.locator('.listed', { hasText: 'Comics' });
	await expect(card).toContainText('only comicvine.gamespot.com, graphql.anilist.co');
	await expect(card).toContainText('Comics · Needs ComicVine API key');
	await expect(page.locator('.listed', { hasText: 'Books' })).toHaveCount(0); // (installed: not offered)
	await card.getByRole('button', { name: 'Install' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Turn on Comics?');
	await dialog.getByRole('button', { name: 'Install' }).click();
	await expect.poll(() => installed.length).toBe(1);
	expect(installed[0]).toEqual({ url: COMICS.url });
});

const KEY = { id: 'k1', name: 'AI assistant', prefix: 'fb_abc', scopes: ['*'], created_by: null, created_at: '2026-12-31T00:00:00Z', expires_at: null, last_used_at: null, last_used_ip: null, last_used_by: null, revoked_at: null };

test('connecting an assistant: its key, the configuration with this address, connected when it is', async ({ page }) => {
	await serve(page, SETTINGS);
	const made = await capture(page, 'POST', /\/api\/v1\/auth\/keys$/, { ...KEY, key: 'fb_secret_123' });
	await page.goto('/settings/apps');
	const card = page.locator('#assistant');
	await expect(card.getByRole('heading', { name: 'Connect an AI assistant' })).toBeVisible();
	await expect(card.getByRole('status')).toHaveText('No assistant has connected yet.');
	await expect(card.getByRole('button', { name: 'Copy' })).toBeDisabled();
	await card.getByLabel('Only looks').check();
	await card.getByRole('button', { name: 'Make the key' }).click();
	await expect.poll(() => made.length).toBe(1);
	expect((made[0] as { scopes: string[] }).scopes).not.toContain('*'); // (only looks)
	const config = card.getByLabel('The assistant’s configuration');
	await expect(config).toContainText('"FETCHBOX_API_KEY": "fb_secret_123"');
	await expect(config).toContainText('"FETCHBOX_URL": "http://fetchbox.test"');
	await expect(config).toContainText('fetchbox-mcp.tar.gz');
	await expect(card.getByRole('button', { name: 'Copy' })).toBeEnabled();
});

test('an assistant that used its key: connected', async ({ page }) => {
	const recent = new Date(Date.now() - 5 * 60_000).toISOString();
	await serve(page, { ...SETTINGS, 'auth/keys': [{ ...KEY, last_used_at: recent, last_used_by: 'fetchbox-mcp/0.5.0' }] });
	await page.goto('/settings/apps');
	await expect(page.locator('#assistant').getByRole('status')).toContainText('Connected: an assistant used the key “AI assistant”');
});

const PERSON = {
	available: true, source: 'tmdb', region: '', hero: [], genres: [], moods: [], rows: [],
	person: { tmdb_id: 525, name: 'Christopher Nolan', photo_url: null, biography: 'A director.', birthday: null, deathday: null, place_of_birth: null, known_for: 'Directing', imdb_id: null }
};

test('following someone from their page: by role, then shown as followed', async ({ page }) => {
	let lists: unknown[] = [];
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore/person/525': PERSON,
		'watchlist/lists': () => lists
	});
	const followed = await capture(page, 'POST', /\/api\/v1\/watchlist\/lists$/, { id: 'l1' });
	await page.goto('/add?person=525');
	await expect(page.getByRole('heading', { name: 'Christopher Nolan' })).toBeVisible();
	const role = page.getByLabel('Follow their');
	await expect(role).toHaveValue('directing'); // (what he's known for)
	lists = [{ id: 'l1', kind: 'tmdb_person', ref: '525:directing', url: '', name: 'Christopher Nolan (directing)', enabled: true, last_sync_at: null, last_error: null, last_count: null }];
	await page.getByRole('button', { name: 'Follow', exact: true }).click();
	await expect.poll(() => followed.length).toBe(1);
	expect(followed[0]).toEqual({ url: 'https://www.themoviedb.org/person/525#directing' });
	await expect(page.getByText('Following: films and shows they direct')).toBeVisible();
});

const COLLECTIONS = {
	movie: { kind: 'movie', reading: false, needs_key: false, server: 'Plex', items: [{ key: 'movie:726871', kind: 'movie', name: 'Dune Collection', poster_url: null, have: 1, on_server: 1, total: 2, collection_id: 726871, title_id: null, missing: [{ name: 'Dune: Part Two', year: 2024, poster_url: null, tmdb_id: 693134, season: null, wanted_id: null }] }] },
	series: { kind: 'series', reading: false, needs_key: false, items: [{ key: 'series:t1', kind: 'series', name: 'Severance', poster_url: null, have: 1, total: 3, collection_id: null, title_id: 't1', missing: [{ name: 'Season 2', year: null, poster_url: null, tmdb_id: null, season: 2, wanted_id: null }, { name: 'Season 3', year: null, poster_url: null, tmdb_id: null, season: 3, wanted_id: null }] }] },
	music: { kind: 'music', reading: false, needs_key: false, items: [{ key: 'music:a1', kind: 'music', name: 'Radiohead', poster_url: null, have: 1, total: 2, collection_id: null, title_id: 'a1', missing: [{ name: 'Kid A', year: 2000, poster_url: null, tmdb_id: null, season: null, wanted_id: 'w9' }] }] }
};

test('complete your collections: films, a show’s seasons, an artist’s albums, what’s ticked got', async ({ page }) => {
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'discovery/collections': (u: URL) => COLLECTIONS[(u.searchParams.get('kind') ?? 'movie') as keyof typeof COLLECTIONS]
	});
	const added = await capture(page, 'POST', /\/api\/v1\/titles$/, { id: 'new' });
	const seasons = await capture(page, 'PATCH', /\/api\/v1\/titles\/t1\/seasons\/\d+$/);
	const wanted = await capture(page, 'PATCH', /\/api\/v1\/wanted\/w9$/);
	await page.goto('/add');
	await expect(page.getByRole('heading', { name: 'Complete your collections' })).toBeVisible();
	await page.getByRole('button', { name: /Dune Collection: 1 of 2/ }).click();
	await expect(page.getByRole('region', { name: 'Dune Collection' })).toContainText('Dune Collection · 1 missing · 1 in Plex');
	await expect(page.getByLabel('Dune: Part Two (2024)')).toBeChecked();
	await page.getByRole('button', { name: 'Get 1' }).click();
	await expect.poll(() => added.length).toBe(1);
	expect(added[0]).toEqual({ kind: 'movie', tmdb_id: 693134 });

	await page.getByRole('tab', { name: 'TV' }).click();
	await page.getByRole('button', { name: /Severance: 1 of 3/ }).click();
	await page.getByLabel('Season 3').uncheck(); // (just season 2)
	await page.getByRole('button', { name: 'Get 1' }).click();
	await expect.poll(() => seasons.length).toBe(1);
	expect(seasons[0]).toEqual({ monitored: true });

	await page.getByRole('tab', { name: 'Music' }).click();
	await page.getByRole('button', { name: /Radiohead: 1 of 2/ }).click();
	await page.getByRole('button', { name: 'Get 1' }).click();
	await expect.poll(() => wanted.length).toBe(1);
	expect(wanted[0]).toEqual({ monitored: true });
});

test('complete your collections: a missing one’s name opens Add’s dialog for it (a season: its show’s page)', async ({ page }) => {
	const albums: string[] = [];
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'discovery/collections': (u: URL) => {
			const k = (u.searchParams.get('kind') ?? 'movie') as keyof typeof COLLECTIONS;
			if (k !== 'music') return COLLECTIONS[k];
			const m = structuredClone(COLLECTIONS.music);
			m.items[0].missing[0] = { ...m.items[0].missing[0], mbid: 'rg-kid-a' } as (typeof m.items)[0]['missing'][0];
			return m;
		},
		'discovery/related': { name: '', items: [] },
		'music/related': [],
		'music/album-tracks': [],
		'trending/downloadable': { movie: {}, series: {}, music: {} },
		'trending/downloadable/check': null,
		'keep/watching': [],
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		destinations: [{ id: 'd1', name: 'Movies', path: '/movies', kind: 'movie', recycle: true }],
		'discovery/movies/693134': { kind: 'movie', tmdb_id: 693134, name: 'Dune: Part Two', year: 2024, overview: 'Paul Atreides unites with the Fremen.', poster_url: null, rating: 8.2, votes: 5000 },
		'music/album': (u: URL) => {
			albums.push(u.searchParams.toString());
			return { album: 'Kid A', album_kind: 'album', album_mbid: 'rg-kid-a', artist: 'Radiohead', artist_mbid: 'a-rh', cover: '', have: null, recording: null, title: null, year: 2000, links: [] };
		}
	});
	const added = await capture(page, 'POST', /\/api\/v1\/titles$/, { id: 'new' });
	await page.goto('/add');
	await page.getByRole('button', { name: /Dune Collection: 1 of 2/ }).click();
	await page.getByRole('button', { name: 'Dune: Part Two (2024)' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Dune: Part Two');
	await expect(dialog).toContainText('Paul Atreides unites with the Fremen.'); // (its blurb, filled in)
	expect(added).toEqual([]); // (opened, not added: the dialog adds)
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(dialog).toBeHidden();
	// the box beside it still just ticks
	await page.getByLabel('Dune: Part Two (2024)').uncheck();
	await expect(page.getByRole('button', { name: 'Get 0' })).toBeDisabled();

	await page.getByRole('tab', { name: 'Music' }).click();
	await page.getByRole('button', { name: /Radiohead: 1 of 2/ }).click();
	await page.getByRole('button', { name: 'Kid A (2000)' }).click();
	await expect(dialog).toContainText('Kid A');
	expect(albums).toContain('mbid=rg-kid-a'); // (that very album, by its id)
	await dialog.getByRole('button', { name: 'Cancel' }).click();

	await page.getByRole('tab', { name: 'TV' }).click();
	await page.getByRole('button', { name: /Severance: 1 of 3/ }).click();
	await page.getByRole('button', { name: 'Season 2' }).click();
	await expect(page).toHaveURL(/\/title\/t1$/);
});

test('at phone width: the collections row and the assistant card stay inside the screen', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 700 });
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		...SETTINGS,
		'discovery/collections': COLLECTIONS.movie
	});
	const wide = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	await page.goto('/add');
	await page.getByRole('button', { name: /Dune Collection: 1 of 2/ }).click();
	expect(await wide()).toBeLessThanOrEqual(0);
	// the open one's outline (2px out, 2px wide) shows on every side: the row doesn't cut it off
	const room = await page.evaluate(() => {
		const row = document.querySelector('section.collections .row-scroll')!.getBoundingClientRect();
		const pic = document.querySelector('section.collections .col.on .pic')!.getBoundingClientRect();
		return Math.min(pic.left - 4 - row.left, row.right - pic.right - 4, pic.top - 4 - row.top);
	});
	expect(room).toBeGreaterThanOrEqual(0);
	await page.goto('/settings/apps');
	await expect(page.locator('#assistant')).toBeVisible();
	expect(await wide()).toBeLessThanOrEqual(0);
});

test('complete your collections scrolls as the rows around it: no scrollbar, ‹ › with a mouse on it, none the way it can’t go', async ({ page }) => {
	const one = COLLECTIONS.movie.items[0];
	const many = { ...COLLECTIONS.movie, items: Array.from({ length: 12 }, (_, n) => ({ ...one, key: `movie:${n}`, name: `Collection ${n}` })) };
	await page.setViewportSize({ width: 1024, height: 900 });
	await serve(page, { 'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }], 'discovery/collections': many });
	await page.goto('/add');
	const section = page.locator('section.collections');
	const row = section.locator('.scroller');
	await expect(section.getByRole('button', { name: /Collection 0:/ })).toBeVisible();
	// no scrollbar (headless browsers hide them anyway: the row's own style says so)
	expect(await row.evaluate((r) => getComputedStyle(r).scrollbarWidth)).toBe('none');
	const left = section.getByRole('button', { name: 'Scroll left' });
	const right = section.getByRole('button', { name: 'Scroll right' });
	await expect(left).toBeHidden(); // (at its start)
	await section.getByRole('button', { name: /Collection 1:/ }).hover();
	await expect(right).toHaveCSS('opacity', '1');
	await right.click();
	await expect.poll(() => row.evaluate((r) => r.scrollLeft)).toBeGreaterThan(300);
	await expect(left).toBeVisible();
	await row.evaluate((r) => r.scrollTo({ left: r.scrollWidth }));
	await expect(right).toBeHidden(); // (at its end)
	await left.click();
	await expect.poll(() => row.evaluate((r) => r.scrollLeft + r.clientWidth < r.scrollWidth - 4)).toBe(true);
});
