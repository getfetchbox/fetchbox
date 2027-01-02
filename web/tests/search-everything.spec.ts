// Add's box above its tabs searches everything at once, on Enter: the tabs make way for the
// results, grouped (what's here first, then each type, the best answer first, then people);
// each group shows as it's answered and never moves once shown; music's songs and albums
// don't wait on its artists; a source that fails is left out; "See all" opens one type in
// place, Back (the link or the browser's) the groups again; emptied, the tabs come back.
// Explore (someone who asks for things): the same box and groups, Request on its cards.
import { expect, test, type Page } from '@playwright/test';
import { openSearch, toPage, serve, type Api } from './app.ts';

const later = (ms: number) => new Promise((done) => setTimeout(done, ms));
const movie = (tmdb_id: number, name: string, kind = 'movie') => ({
	kind, tmdb_id, name, original_name: null, original_language: null, year: 2001, released: '2001-01-01',
	overview: `${name}: what it's about.`, poster_url: null, rating: null, votes: null, animation: null, backdrop_url: null, genre_ids: [], title_id: null
});
const artist = (mbid: string, name: string) => ({ mbid, name, sort_name: name, type: 'Group', country: 'GB', disambiguation: '', begin_year: 1985, in_library: null, picture: null });
const song = (title: string, artist: string) => ({ title, artist, album: 'An album', isrc: null, cover: null, seconds: 200 });
const album = (title: string, artist: string) => ({ title, artist, kind: 'album', tracks: 10, cover: null });
const COMIC = { id: 'comics', levels: ['issue'], name: 'Comics', plugin: 'comics', plural: 'Comics', qualities: ['CBZ'], sized: false, sizes: {} };
const comic = (ref: string, name: string) => ({ ref, name, year: 2003, byline: 'A publisher', facts: [], overview: '', poster_url: null, title_id: null });
const MATRIX_HERE = { id: 't-matrix', kind: 'movie', tmdb_id: 603, name: 'The Matrix', year: 1999, wanted: [{ state: 'acquired', monitored: true }], episodes: null, albums: null, items: null, available_from: null, alt_titles: [], original_name: null };

type Seen = { paths: string[] };
function api(seen: Seen, over: Api = {}): Api {
	const log = (what: string) => seen.paths.push(what);
	return {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [], genres: [], moods: [] },
		'plugins/kinds': [COMIC],
		titles: { items: [MATRIX_HERE], next_cursor: null },
		'discovery/search': (u: URL) => {
			const k = u.searchParams.get('kind');
			log(`search ${k}`);
			const q = (u.searchParams.get('q') ?? '').toLowerCase();
			if (q !== 'matrix') return [];
			return k === 'movie'
				? [movie(603, 'The Matrix'), movie(604, 'The Matrix Reloaded'), movie(605, 'The Matrix Revolutions'), movie(606, 'The Matrix Resurrections'), movie(9, 'Speed Racer')]
				: [movie(700, 'Matrix', 'series'), movie(701, 'Threat Matrix', 'series')];
		},
		'music/find': (u: URL) => {
			log(`music ${u.searchParams.get('part')}`);
			return { artists: [], songs: [song('Matrix', 'Someone'), song('Wake Up', 'Rage Against the Machine')], albums: [], first: 'songs', problem: null, photos: true };
		},
		'discovery/people': (u: URL) => (log('people'), u.searchParams.get('q') === 'keanu' ? [{ tmdb_id: 6384, name: 'Keanu Reeves', photo_url: null, known_for: 'Acting', known_titles: ['The Matrix'] }] : []),
		'discovery/episodes': () => (log('episodes'), []),
		'discovery/about': (u: URL) => (log(`about ${u.searchParams.get('kind')}`), { subjects: [], items: [] }),
		'plugins/kinds/comics/search': (u: URL) => (log('comics'), (u.searchParams.get('q') ?? '').toLowerCase() === 'matrix' ? [comic('c1', 'The Matrix Comics'), comic('c2', 'Eden Matrix')] : []),
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		...over
	};
}
const box = (page: Page) => page.getByRole('textbox', { name: 'Search' });
async function search(page: Page, words: string) {
	await openSearch(page);
	await box(page).fill(words);
	await box(page).press('Enter');
	await toPage(page);
}
const groups = (page: Page) => page.locator('.everything-found > section').evaluateAll((s) => s.map((x) => x.getAttribute('aria-label')));
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

test("the top bar's box is Add's search (no box of its own); its groups take the tabs' place, emptied the tabs come back as they were", async ({ page }) => {
	const seen = { paths: [] };
	await serve(page, api(seen));
	await page.goto('/add');
	const tabs = page.getByRole('tablist');
	await expect(page.getByRole('textbox', { name: 'Search' })).toHaveCount(1);
	await expect(page.locator('header').getByRole('textbox', { name: 'Search' })).toBeVisible();
	await page.getByRole('tab', { name: 'Music' }).click();
	await search(page, 'matrix');
	await expect(page.locator('.everything-found')).toBeVisible();
	await expect(tabs).toHaveCount(0);
	await expect(page.locator('.by-type')).toBeVisible();
	await box(page).fill('');
	await expect(page.getByRole('tab', { name: 'Music' })).toHaveAttribute('aria-selected', 'true');
	await expect(page.locator('.everything-found')).toHaveCount(0);
});

test('groups: what you have first, then the best answer; weak matches left out; three each, See all for the rest', async ({ page }) => {
	const seen = { paths: [] };
	await serve(page, api(seen));
	await page.goto('/add');
	await search(page, 'matrix');
	await expect(page.locator('.by-type')).toBeVisible();
	expect(await groups(page)).toEqual(['In your library', 'Movies', 'TV shows', 'Music', 'Comics']);
	const lib = page.locator('section[aria-label="In your library"]');
	await expect(lib.locator('.result')).toHaveCount(1);
	await expect(lib).toContainText('The Matrix');
	// (what's here isn't shown again under Movies; Speed Racer doesn't answer "matrix")
	const movies = page.locator('section[aria-label="Movies"]');
	await expect(movies.locator('.result')).toHaveText([/The Matrix Reloaded/, /The Matrix Revolutions/, /The Matrix Resurrections/]);
	await expect(movies.getByRole('button', { name: 'See all 5 ›' })).toBeVisible();
	// music: only what answers the words (not Wake Up), one short list
	const music = page.locator('section[aria-label="Music"]');
	await expect(music.locator('.result')).toHaveCount(1);
	await expect(music).toContainText('Matrix');
	await expect(music).not.toContainText('Wake Up');
	await expect(page.locator('section[aria-label="TV shows"] .see-all')).toHaveCount(0); // (two: all shown)
	// every request once, side by side
	expect(seen.paths.sort()).toEqual(['about movie', 'about series', 'comics', 'episodes', 'music artists', 'music songs', 'people', 'search movie', 'search series']);
});

test('nothing is searched while typing; Enter searches everything at once', async ({ page }) => {
	const seen: Seen = { paths: [] };
	await serve(page, api(seen));
	await page.goto('/add');
	await box(page).pressSequentially('matrix', { delay: 60 });
	await page.waitForTimeout(700);
	expect(seen.paths.filter((p) => p !== 'episodes')).toEqual([]);
	await box(page).press('Enter');
	await expect.poll(() => seen.paths.length).toBe(9);
});

test('a slow type never holds up the others, and a group that answers late goes below what is shown', async ({ page }) => {
	const seen: Seen = { paths: [] };
	await serve(page, api(seen, {
		// comics answer late: everything else shows first; "Still searching comics…" meanwhile
		'plugins/kinds/comics/search': async () => (await later(2500), [comic('c1', 'Matrix')]) // (an exact name: it would rank first)
	}));
	await page.goto('/add');
	await search(page, 'matrix');
	await expect(page.locator('section[aria-label="Movies"]')).toBeVisible({ timeout: 1500 });
	await expect(page.locator('p.still')).toHaveText('Still searching comics…');
	await expect(page.locator('.everything-found .searching')).toHaveCount(0); // (not "Searching…" once there's something)
	const before = await groups(page);
	const top = await page.locator('section[aria-label="Movies"]').boundingBox();
	await expect(page.locator('section[aria-label="Comics"]')).toBeVisible({ timeout: 5000 });
	const after = await groups(page);
	expect(after.slice(0, before.length)).toEqual(before); // (nothing shown moved)
	expect(after.at(-1)).toBe('Comics');
	expect((await page.locator('section[aria-label="Movies"]').boundingBox())!.y).toBe(top!.y);
	await expect(page.locator('p.still')).toHaveCount(0);
});

test('groups answering after the order is settled join the end in the order they come, never above one shown', async ({ page }) => {
	const seen: Seen = { paths: [] };
	await serve(page, api(seen, {
		'discovery/about': async (u: URL) => (await later(u.searchParams.get('kind') === 'movie' ? 600 : 0), { subjects: ['hackers'], items: [movie(77, 'Hackers')] }),
		'plugins/kinds/comics/search': async () => (await later(1500), [comic('c1', 'Matrix')]) // (the best match: still below)
	}));
	await page.goto('/add');
	await search(page, 'matrix');
	await expect(page.locator('section[aria-label="About “matrix”"]')).toBeVisible({ timeout: 3000 });
	const top = (await page.locator('section[aria-label="About “matrix”"]').boundingBox())!.y;
	await expect(page.locator('section[aria-label="Comics"]')).toBeVisible({ timeout: 5000 });
	const order = await groups(page);
	expect(order.slice(-2)).toEqual(['About “matrix”', 'Comics']);
	expect((await page.locator('section[aria-label="About “matrix”"]').boundingBox())!.y).toBe(top);
});

test("music's songs show without waiting on its artists (MusicBrainz), which come below", async ({ page }) => {
	const seen: Seen = { paths: [] };
	await serve(page, api(seen, {
		'music/find': async (u: URL) => {
			if (u.searchParams.get('part') === 'artists') {
				await later(2000);
				return { artists: [artist('a1', 'Radiohead')], songs: [], albums: [], first: 'artists', problem: null, photos: true };
			}
			return { artists: [], songs: [song('Creep', 'Radiohead')], albums: [album('OK Computer', 'Radiohead')], first: 'songs', problem: null, photos: true };
		},
		'music/artist-photos': { photos: {} }
	}));
	await page.goto('/add');
	await search(page, 'radiohead');
	const music = page.locator('section[aria-label="Music"]');
	await expect(music).toContainText('Creep', { timeout: 1500 });
	await expect(music.locator('p.still')).toHaveText('Still searching artists…');
	await expect(music.locator('.result').first()).toContainText('Creep');
	await expect(music).toContainText('Radiohead', { timeout: 5000 });
	await expect(music.locator('.result')).toHaveCount(3);
	await expect(music.locator('.result').first()).toContainText('Creep'); // (the artist below, nothing above moved)
	await expect(music.locator('p.still')).toHaveCount(0);
});

test('a source that fails is left out, the rest shown; nothing found says so', async ({ page }) => {
	const seen: Seen = { paths: [] };
	await serve(page, api(seen));
	await page.route('**/api/v1/music/find**', (r) => r.fulfill({ status: 503, json: { detail: 'busy' } }));
	await page.route('**/api/v1/plugins/kinds/comics/search**', (r) => r.fulfill({ status: 500, json: { detail: 'boom' } }));
	await page.goto('/add');
	await search(page, 'matrix');
	await expect(page.locator('.by-type')).toBeVisible();
	expect(await groups(page)).toEqual(['In your library', 'Movies', 'TV shows']);
	await expect(page.locator('.notice.error')).toHaveCount(0);
	await search(page, 'zzzz');
	await expect(page.getByText('Nothing found for “zzzz”')).toBeVisible();
	await expect(page.locator('.by-type')).toBeVisible(); // (each type still one click away)
});

test('See all opens one type in place; the link and Back both return to the groups, as they were', async ({ page }) => {
	const seen: Seen = { paths: [] };
	await serve(page, api(seen));
	await page.goto('/add');
	await search(page, 'matrix');
	await expect(page.locator('.by-type')).toBeVisible();
	await page.locator('section[aria-label="Movies"]').getByRole('button', { name: 'See all 5 ›' }).click();
	await expect(page.locator('.see-bar .back')).toHaveText('‹ All results for “matrix”');
	await expect(page.locator('.see-bar h2')).toHaveText('Movies');
	await expect(page.locator('.result')).toHaveCount(5); // (all of them, what's here too)
	await expect(page.locator('.everything-found')).toHaveCount(0);
	await expect(page.getByRole('tablist')).toHaveCount(0);
	await page.goBack();
	await expect(page.locator('.everything-found')).toBeVisible();
	expect(await groups(page)).toEqual(['In your library', 'Movies', 'TV shows', 'Music', 'Comics']);
	// a type from the line at the end (even one with nothing in the groups)
	await page.locator('.by-type').getByRole('button', { name: 'TV shows (2)' }).click();
	await expect(page.locator('.see-bar h2')).toHaveText('TV shows');
	await page.locator('.see-bar .back').click();
	await expect(page.locator('.everything-found')).toBeVisible();
	await expect(page).toHaveURL(/\/add$/);
});

test('people found come last, a face opens their page and Back returns', async ({ page }) => {
	const seen: Seen = { paths: [] };
	await serve(page, api(seen, {
		'trending/explore/person/6384': { available: true, source: 'tmdb', region: '', hero: [], genres: [], moods: [], rows: [], person: { tmdb_id: 6384, name: 'Keanu Reeves', photo_url: null, biography: '', birthday: null, deathday: null, place_of_birth: null, known_for: 'Acting', imdb_id: null } }
	}));
	await page.goto('/add');
	await search(page, 'keanu');
	await expect(page.locator('section[aria-label="People"]')).toContainText('Keanu Reeves');
	await page.locator('.cast .person').first().click();
	await expect(page).toHaveURL(/person=6384/);
	await page.goBack();
	await expect(page.locator('section[aria-label="People"]')).toContainText('Keanu Reeves');
});

test('a comic found opens its Add dialog right there', async ({ page }) => {
	const seen: Seen = { paths: [] };
	await serve(page, api(seen, { 'plugins/kinds/comics/pictures': [], 'plugins/kinds/comics/related': [], destinations: [] }));
	await page.goto('/add');
	await search(page, 'matrix');
	await page.locator('section[aria-label="Comics"] .result', { hasText: 'The Matrix Comics' }).click();
	await expect(page.getByRole('dialog')).toContainText('The Matrix Comics');
});

for (const width of [320, 390]) {
	test(`at ${width} px: the groups, See all and the types line stay on the screen`, async ({ page }) => {
		await page.setViewportSize({ width, height: 800 });
		const seen: Seen = { paths: [] };
		await serve(page, api(seen));
		await page.goto('/add');
		await search(page, 'matrix');
		await expect(page.locator('.by-type')).toBeVisible();
		expect(await overflow(page)).toBeLessThanOrEqual(0);
		const see = page.locator('section[aria-label="Movies"] .see-all');
		const b = (await see.boundingBox())!;
		expect(b.x + b.width).toBeLessThanOrEqual(width);
		await see.click();
		await expect(page.locator('.see-bar')).toBeVisible();
		expect(await overflow(page)).toBeLessThanOrEqual(0);
	});
}

test('Explore (someone who asks for things): the same box above the types, groups with Request, See all in place', async ({ page }) => {
	const seen: Seen = { paths: [] };
	const base = api(seen);
	await serve(page, {
		...base,
		'auth/me': { type: 'user', id: 'u2', name: 'sam', scopes: ['requests:write', 'discovery:read'], via: 'session', language: 'en' },
		'requests/options': { kinds: ['movie', 'series', 'music', 'comics'], plugin_kinds: [{ id: 'comics', name: 'Comics', plural: 'Comics' }], keep_forever: true, keep_days: [], profiles: [], default_profiles: {}, series_mode: 'all', minimum_availability: 'released', server_app: 'Plex' },
		'requests/mine': [],
		'requests/library': [],
		'requests/have': { app: 'Plex', tmdb_ids: [] },
		'requests/music-find': (u: URL) => (seen.paths.push(`music ${u.searchParams.get('part')}`), { artists: [], songs: [song('Matrix', 'Someone')], albums: [], first: 'songs', problem: null, photos: true }),
		'requests/plugin-search': () => [comic('c1', 'The Matrix Comics')]
	});
	await page.goto('/explore');
	const tabs = page.getByRole('tablist');
	await expect(page.getByRole('textbox', { name: 'Search' })).toHaveCount(1); // (the top bar's: Explore has none of its own)
	await search(page, 'matrix');
	await expect(page.locator('.by-type')).toBeVisible();
	await expect(tabs).toHaveCount(0);
	expect(await groups(page)).toEqual(['Movies', 'TV', 'Music', 'Comics']); // (Explore's own names for its types)
	await expect(page.getByRole('button', { name: /^Request The Matrix Reloaded/ })).toBeVisible();
	expect(seen.paths.filter((p) => p.startsWith('music')).sort()).toEqual(['music artists', 'music songs']);
	await page.locator('section[aria-label="Movies"] .see-all').click();
	await expect(page.locator('.see-bar h2')).toHaveText('Movies');
	await expect(page.locator('.result')).toHaveCount(5);
	await page.goBack();
	await expect(page.locator('.everything-found')).toBeVisible();
	await box(page).fill('');
	await expect(page.getByRole('tablist')).toBeVisible();
	expect(await overflow(page)).toBeLessThanOrEqual(0);
});
