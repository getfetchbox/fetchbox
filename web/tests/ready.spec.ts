// Downloadable marks on posters: shown for what the server knows is downloadable now, not
// for what's here already; a poster on an admin's screen a moment (or its card opened) is
// checked, once (a requester's never).
import { expect, test } from '@playwright/test';
import { serve, type Api } from './app.ts';

const movie = (tmdb_id: number, name: string, title_id: string | null = null) => ({
	kind: 'movie',
	tmdb_id,
	name,
	original_name: null,
	original_language: null,
	year: 2026,
	released: '2026-06-01',
	overview: `${name}: what it's about.`,
	poster_url: null,
	rating: null,
	votes: null,
	animation: null,
	backdrop_url: null,
	genre_ids: [],
	title_id
});
const ITEMS = [movie(201, 'Ready Film'), movie(202, 'Owned Film', 't-owned'), movie(203, 'Checked Film'), movie(204, 'Plain Film')];
const mark = (seeders: number | null) => ({ quality: '1080p', seeders, checked_at: new Date().toISOString(), episode: '', album: '' });

function api(checks: string[], me?: object): Api {
	return {
		...(me ? { 'auth/me': me } : {}),
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [{ key: 'trending', service: '', service_logo: null, because: '', watched: false, items: ITEMS }], genres: [], moods: [] },
		// (the owned one known too: never marked, it's here)
		'trending/downloadable': { movie: { '201': mark(120), '202': mark(80) }, series: {}, music: {} },
		'trending/downloadable/check': (u: URL) => {
			checks.push(u.searchParams.get('tmdb_id') ?? '');
			return u.searchParams.get('tmdb_id') === '203' ? mark(null) : null;
		},
		...Object.fromEntries(ITEMS.map((i) => [`discovery/movies/${i.tmdb_id}`, { ...i, theatrical_date: '2026-03-01', digital_date: '2026-04-01', trailers: [], trailer_url: null, genres: [], alt_titles: [], translated_titles: [], backdrop_urls: [], poster_urls: [], cast: [], credits: [] }])),
		'discovery/related': { name: '', items: [] }
	};
}

const card = (page: import('@playwright/test').Page, name: string) => page.locator('.track .card', { hasText: name });

test('marked: what is downloadable, not what is here; an opened card is checked', async ({ page }) => {
	const checks: string[] = [];
	await serve(page, api(checks));
	await page.goto('/add');
	const ready = card(page, 'Ready Film').locator('.ready');
	// (an arrow only: the resolution is always the default one, its hover text the rest)
	await expect(ready).toHaveText('');
	await expect(ready).toHaveAttribute('title', /^Downloadable · 120 seeders · seen/);
	// violet (the theme's own), never the green that says "In library"
	const colours = await ready.evaluate((el) => {
		const css = getComputedStyle(document.documentElement);
		const probe = document.createElement('span');
		document.body.append(probe);
		const as = (v: string) => ((probe.style.color = css.getPropertyValue(v).trim()), getComputedStyle(probe).color);
		const out = { mark: getComputedStyle(el).color, ready: as('--ready'), ok: as('--ok') };
		probe.remove();
		return out;
	});
	expect(colours.mark).toBe(colours.ready);
	expect(colours.mark).not.toBe(colours.ok);
	// the status icon's corner (top right), and never with a status: what's here has its own
	const pic = await card(page, 'Ready Film').locator('.pic').boundingBox();
	const at = await ready.boundingBox();
	expect(at!.x + at!.width).toBeGreaterThan(pic!.x + pic!.width - 12);
	expect(at!.y).toBeLessThan(pic!.y + 12);
	await expect(card(page, 'Owned Film').locator('.chip')).toHaveCount(1);
	await expect(card(page, 'Owned Film').locator('.ready')).toHaveCount(0);
	await expect(card(page, 'Plain Film').locator('.ready')).toHaveCount(0);
	// a card opened (an admin's): its title checked, and marked when it is (Usenet: no seeders)
	await card(page, 'Checked Film').locator('.pic').hover();
	await expect.poll(() => checks).toContain('203');
	const checked = card(page, 'Checked Film').locator('.ready');
	await expect(checked).toHaveAttribute('title', /^Downloadable · Usenet/);
	// one already known isn't searched for again
	await page.mouse.move(2, 2);
	await card(page, 'Ready Film').locator('.pic').hover();
	await page.waitForTimeout(800);
	expect(checks).not.toContain('201');
});

test("a requester sees the marks but never starts a search", async ({ page }) => {
	const checks: string[] = [];
	await serve(page, {
		...api(checks, { type: 'user', id: 'u2', name: 'sam', scopes: ['requests:write', 'discovery:read'], via: 'session', language: 'en' }),
		// (a requester's page: what they may request, theirs, what's on the server)
		'requests/options': { kinds: ['movie', 'series', 'music'], plugin_kinds: [], keep_forever: true, keep_days: [], profiles: [], default_profiles: {}, series_mode: 'all', minimum_availability: 'released', server_app: 'Plex' },
		'requests/mine': [],
		'requests/library': [],
		'requests/have': { app: 'Plex', tmdb_ids: [] }
	});
	await page.goto('/explore');
	await expect(card(page, 'Ready Film').locator('.ready')).toHaveAttribute('title', /^Downloadable/);
	await card(page, 'Checked Film').locator('.pic').hover();
	await page.waitForTimeout(800);
	expect(checks).toEqual([]);
});

test('posters on the screen are checked once: not what is here or known, not scrolled past', async ({ page }) => {
	const checks: string[] = [];
	await serve(page, api(checks));
	await page.goto('/add');
	await expect(card(page, 'Ready Film').locator('.ready')).toHaveCount(1);
	// (without hovering: on the screen a moment)
	await expect.poll(() => [...checks].sort()).toEqual(['203', '204']);
	await expect(card(page, 'Checked Film').locator('.ready')).toHaveAttribute('title', /^Downloadable/);
	await expect(card(page, 'Plain Film').locator('.ready')).toHaveCount(0); // (checked: not now)
	// looked at again (to another page and back, in the app): not checked again (a reload
	// asks again, and the server answers from what it kept)
	const nav = page.getByRole('navigation');
	await nav.getByRole('link', { name: 'Library' }).click();
	await nav.getByRole('link', { name: 'Add' }).click();
	await expect(card(page, 'Ready Film').locator('.ready')).toHaveCount(1);
	await page.waitForTimeout(1500);
	expect(checks.filter((c) => c === '204')).toHaveLength(1);
});

test('posters off the screen are not checked', async ({ page }) => {
	const checks: string[] = [];
	const many = Array.from({ length: 16 }, (_, n) => movie(400 + n, `Film ${n}`));
	await serve(page, {
		...api(checks),
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [{ key: 'trending', service: '', service_logo: null, because: '', watched: false, items: many }], genres: [], moods: [] }
	});
	await page.setViewportSize({ width: 900, height: 800 });
	await page.goto('/add');
	await expect.poll(() => checks.length).toBeGreaterThan(2);
	await page.waitForTimeout(1500);
	expect(checks).toContain('400');
	expect(checks).not.toContain('415'); // (the row's end: off the screen)
});

test('on the media server: "In Plex" on the poster and no arrow anywhere, its Add dialog too', async ({ page }) => {
	const checks: string[] = [];
	await serve(page, {
		...api(checks),
		'media-servers/have': { app: 'Plex', tmdb_ids: [201], imdb_ids: [] },
		// (a quality list: Add's dialog opens with one)
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }]
	});
	await page.goto('/add');
	const plex = card(page, 'Ready Film');
	await expect(plex.locator('.chip.inplex')).toHaveCount(1);
	await expect(plex.locator('.ready')).toHaveCount(0);
	await plex.locator(':scope > .name').click(); // (its name: the poster opens a preview card first)
	const dialog = page.locator('dialog[open]');
	await expect(dialog).toContainText('Ready Film');
	await expect(dialog.locator('.ready')).toHaveCount(0);
	await page.waitForTimeout(1200);
	expect(checks).not.toContain('201'); // (and never checked)
});

test('a title removed since the rows were read: no "In library", and its arrow if downloadable', async ({ page }) => {
	const checks: string[] = [];
	const rows = [movie(202, 'Owned Film', 't-owned'), movie(205, 'Removed Film', 't-gone')];
	await serve(page, {
		...api(checks),
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [{ key: 'trending', service: '', service_logo: null, because: '', watched: false, items: rows }], genres: [], moods: [] },
		'trending/downloadable': { movie: { '202': mark(80), '205': mark(30) }, series: {}, music: {} },
		// the library now: the owned one only (the other was removed after the rows were read)
		titles: { items: [{ id: 't-owned', kind: 'movie', tmdb_id: 202, name: 'Owned Film', wanted: [{ state: 'acquired', monitored: true }], episodes: null, albums: null, items: null, available_from: null }], next_cursor: null }
	});
	await page.goto('/add');
	// (the rows' cards: the owned one is in "In your library" too, first)
	const trending = page.locator('section.row-wrap[aria-label="Trending this week"]');
	await expect(trending.locator('.card', { hasText: 'Owned Film' }).locator('.chip.acquired')).toHaveCount(1);
	await expect(trending.locator('.card', { hasText: 'Owned Film' }).locator('.ready')).toHaveCount(0);
	const gone = card(page, 'Removed Film');
	await expect(gone.locator('.ready')).toHaveCount(1);
	await expect(gone.locator('.chip')).toHaveCount(0);
});

for (const [w, h, size] of [[1280, 800, 'desktop'], [360, 760, 'phone']] as const) {
	test(`the Add dialog: its status at the end of its dates' line, the icon alone (its words the hover text) (${size})`, async ({ page }) => {
		const checks: string[] = [];
		await page.setViewportSize({ width: w, height: h });
		await serve(page, {
			...api(checks),
			'media-servers/have': { app: 'Plex', tmdb_ids: [204], imdb_ids: [] },
			'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }]
		});
		await page.goto('/add');
		const dialog = page.locator('dialog[open]');
		const line = dialog.locator('.dates .line');
		// downloadable: violet, the word too (a dialog has the room, on a phone too)
		await card(page, 'Ready Film').locator(':scope > .name').click();
		await expect(dialog.locator('.links')).toContainText('Check it on TMDB');
		await expect(dialog.locator('.links .smark')).toHaveCount(0); // (not beside it now)
		await expect(line).toContainText('Digital');
		// beside the last date, on its line (a phone's dates may wrap, the icon goes with the last)
		const last = line.locator('.bit').last();
		await expect(last.locator('.smark')).toHaveCount(1);
		const [d, m] = await Promise.all([last.boundingBox(), line.locator('.smark').boundingBox()]);
		expect(Math.abs(d!.y + d!.height / 2 - (m!.y + m!.height / 2))).toBeLessThan(6);
		await expect(line.locator('.smark.ready')).toBeVisible();
		await expect(line.locator('.smark.ready .words')).toHaveText('Downloadable');
		expect((await line.locator('.smark.ready .words').boundingBox())?.width ?? 0).toBeLessThanOrEqual(1); // (for screen readers)
		await expect(line.locator('.smark.ready')).toHaveAttribute('title', /^Downloadable/);
		await dialog.getByRole('button', { name: 'Close' }).first().click();
		// on the media server: "In Plex", its own icon; no arrow
		await card(page, 'Plain Film').locator(':scope > .name').click();
		await expect(line.locator('.smark.inplex .words')).toHaveText('In Plex');
		expect((await line.locator('.smark.inplex .words').boundingBox())?.width ?? 0).toBeLessThanOrEqual(1); // (for screen readers)
		await expect(line.locator('.smark.inplex')).toHaveAttribute('title', /^In Plex/);
		await expect(line.locator('.smark.ready')).toHaveCount(0);
	});
}

test('the related row knows the media server too: "In Plex", no arrow', async ({ page }) => {
	const checks: string[] = [];
	await serve(page, {
		...api(checks),
		'media-servers/have': { app: 'Plex', tmdb_ids: [201], imdb_ids: [] },
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		'discovery/related': { name: 'Films', items: [{ ...movie(201, 'Ready Film'), this: false }, { ...movie(203, 'Checked Film'), this: false }, { ...movie(204, 'Plain Film'), this: true }] }
	});
	await page.goto('/add');
	await card(page, 'Plain Film').locator(':scope > .name').click();
	const related = page.locator('dialog[open] .related');
	const plex = related.locator('.poster', { hasText: 'Ready Film' });
	await expect(plex.locator('.chip.inplex')).toHaveCount(1);
	await expect(plex.locator('.chip.inplex')).toHaveAttribute('title', 'In Plex');
	await expect(plex.locator('.ready')).toHaveCount(0); // (downloadable, but you have it)
	await expect(related.locator('.poster', { hasText: 'Checked Film' }).locator('.chip')).toHaveCount(0);
});

test("Add's search results: the status as an icon alone, its words the hover text", async ({ page }) => {
	const checks: string[] = [];
	await serve(page, {
		...api(checks),
		'media-servers/have': { app: 'Plex', tmdb_ids: [201], imdb_ids: [] },
		'discovery/search': [{ ...movie(201, 'Ready Film'), title_id: null }]
	});
	await page.goto('/add');
	await page.getByPlaceholder(/Movie title/).fill('Ready');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	const mark = page.locator('.result .status-at .smark.inplex');
	await expect(mark).toBeVisible();
	await expect(mark).toHaveAttribute('title', 'In Plex');
	const box = await mark.boundingBox();
	expect(Math.abs(box!.width - box!.height)).toBeLessThan(2); // (a circle, no words)
});

test("search results (Trending's list too: the same card): Downloadable beside the name, as a status is, never on the poster", async ({ page }) => {
	const checks: string[] = [];
	await serve(page, {
		...api(checks),
		'discovery/search': [{ ...movie(201, 'Ready Film'), title_id: null }, { ...movie(202, 'Owned Film'), title_id: 't-owned' }],
		titles: { items: [{ id: 't-owned', kind: 'movie', tmdb_id: 202, name: 'Owned Film', wanted: [{ state: 'acquired', monitored: true }], episodes: null, albums: null, items: null, available_from: null }], next_cursor: null }
	});
	await page.goto('/add');
	await page.getByPlaceholder(/Movie title/).fill('Film');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	const ready = page.locator('.result', { hasText: 'Ready Film' });
	const mark = ready.locator('.status-at .smark.ready');
	await expect(mark).toBeVisible();
	await expect(mark).toHaveAttribute('title', /^Downloadable · 120 seeders · seen/);
	await expect(ready.locator('.art .ready')).toHaveCount(0);
	const box = await mark.boundingBox();
	expect(Math.abs(box!.width - box!.height)).toBeLessThan(2); // (the icon alone, as the others)
	// one that's here: its own status in that place, and no arrow anywhere on it
	const owned = page.locator('.result', { hasText: 'Owned Film' });
	await expect(owned.locator('.status-at .smark.acquired')).toBeVisible();
	await expect(owned.locator('.ready')).toHaveCount(0);
});

test("a requester not linked to the media server is told why they can't ask", async ({ page }) => {
	await serve(page, {
		...api([], { type: 'user', id: 'u2', name: 'sam', scopes: ['requests:write', 'discovery:read'], via: 'session', language: 'en' }),
		'requests/options': { kinds: ['movie', 'series', 'music'], plugin_kinds: [], keep_forever: true, keep_days: [], profiles: [], default_profiles: {}, series_mode: 'all', minimum_availability: 'released', server_app: 'Plex', cant_request: 'not_linked' },
		'requests/mine': [],
		'requests/library': [],
		'requests/have': { app: 'Plex', tmdb_ids: [] }
	});
	await page.goto('/explore');
	await expect(page.getByText("You can't ask yet: your account isn't linked to Plex. Ask the admin to link it.")).toBeVisible();
});
