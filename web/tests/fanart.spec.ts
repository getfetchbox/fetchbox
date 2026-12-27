// fanart.tv's music artwork, only with the user's own fanart.tv personal key (Settings >
// Posters & info): an artist's wide picture behind their page's header (as a film's scene),
// credited; their albums' discs peeking out from behind the covers; Explore's music banner
// with the artist's wide picture behind the cover. Without the key: music as it always was.
// The Posters & info keys: each short, optional, linked to where to get it.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';
import CONFIG from './fixtures/config.json' with { type: 'json' };
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

const BAND = '8f6bd1e4-fbe1-4f50-aa9b-94c450ec0f11';
const PIC = 'data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==';
const BG = `${PIC}#bg`;
const DISC = `${PIC}#disc`;

const own = (n: number, name: string) => ({
	id: `al-${n}`, name, mbid: `rg-${n}`, kind: 'album', release_date: '2008-04-28', cover_url: null, edition_mbid: null,
	editions: [], secondary_types: [], songs: null, tracks: [], about: null, wanted: { id: `w-${n}`, state: 'missing', monitored: true }
});
const artistPage = (art: unknown) => ({
	'titles/t-band': {
		id: 't-band', kind: 'music', tmdb_id: null, imdb_id: null, tvdb_id: null, mbid: BAND, name: 'Portishead', sort_name: 'Portishead', year: 1991, status: null,
		profile_id: 'p1', destination_id: null, monitor_mode: 'all', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null, wanted: [],
		about: {}, any_size: false, byline: '', facts: [], genres: [], overview: '', episodes: null, albums: { albums: 2, monitored: 2, acquired: 0, missing: 2 },
		items: null, available_from: null, meta: {}, etag: '"1"'
	},
	'titles/t-band/albums': [own(1, 'Third'), own(2, 'Dummy')],
	'titles/t-band/files': [],
	'titles/t-band/history': { items: [], next_cursor: null },
	'titles/t-band/versions': { items: [], versions: [] },
	'titles/t-band/pictures': { automatic: null, chosen: false, current: null, options: [] },
	'titles/t-band/folder': { library_folder_id: 'd1', library_folder_name: 'Music', library_folder_path: '/m', own: false, path: '/m/Portishead', remembered: false },
	calendar: [],
	'plugins/panels': [],
	'plugins/actions': [],
	'discovery/related-artists': [],
	'music/members': { kind: '', people: [] },
	'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }],
	'music/art': art
});

test("with the key: the artist's wide picture behind the header, credited; discs beside the covers", async ({ page }) => {
	const asked: string[] = [];
	await serve(page, {
		...artistPage((u: URL) => (asked.push(u.searchParams.get('artist')!), { on: true, background: BG, backgrounds: [BG], photo: null, albums: { 'rg-1': { cover: null, disc: DISC } } }))
	});
	await page.goto('/title/t-band');
	const head = page.locator('.head.hero');
	await expect(head).toHaveClass(/backdrop/);
	expect(await head.evaluate((e) => e.style.getPropertyValue('--backdrop'))).toContain('#bg');
	await expect(page.getByRole('link', { name: 'Pictures: fanart.tv' })).toHaveAttribute('href', 'https://fanart.tv');
	expect(asked).toEqual([BAND]); // (by its MusicBrainz id)
	const row = (name: string) => page.locator('.album-row', { hasText: name });
	await expect(row('Third').locator('img.disc')).toHaveAttribute('src', DISC);
	await expect(row('Dummy').locator('img.disc')).toHaveCount(0);
});

test('without the key: music as it always was (no picture behind, no credit, no discs)', async ({ page }) => {
	await serve(page, artistPage({ on: false, background: null, backgrounds: [], photo: null, albums: {} }));
	await page.goto('/title/t-band');
	await expect(page.locator('.album-row', { hasText: 'Third' })).toBeVisible();
	await expect(page.locator('.head.hero')).not.toHaveClass(/backdrop/);
	await expect(page.getByRole('link', { name: 'Pictures: fanart.tv' })).toHaveCount(0);
	await expect(page.locator('img.disc')).toHaveCount(0);
});

const chart = (n: number, artist: string, deezer: number) => ({
	key: `dz:${n}`, name: `Album ${n}`, byline: artist, year: null, overview: '', poster_url: PIC, backdrop_url: PIC,
	album: { name: `Album ${n}`, mbid: '' }, artist: { name: artist, mbid: '', deezer_id: deezer }, hit: null, title_id: null
});

test("Explore's music banner: the artist's wide picture behind the cover, by Deezer's link to MusicBrainz", async ({ page }) => {
	const asked: URL[] = [];
	await serve(page, {
		'trending/kinds': [{ id: 'music', name: 'Music', popular: '', popular_windows: false }],
		'trending/shelves': { available: true, square: true, credit: 'listenbrainz_deezer', hero: [chart(1, 'Talking Heads', 181), chart(2, 'Nobody', 7)], genres: [], moods: [], rows: [] },
		'music/backgrounds': (u: URL) => (asked.push(u), { backgrounds: { 'dz:181': BG } }),
		titles: { items: [], next_cursor: null }
	});
	await page.goto('/add');
	await page.getByRole('tab', { name: 'Music' }).click();
	const hero = page.locator('section.hero');
	await expect(hero.locator('img.backdrop:not(.blurred)')).toHaveAttribute('src', BG);
	await expect(hero.locator('img.hero-poster')).toHaveAttribute('src', PIC); // (its cover, as a poster)
	expect(asked[0].searchParams.get('deezer')).toBe('181,7');
	// one with no wide picture: its cover blurred behind, as before
	await hero.locator('.dots button').nth(1).click();
	await expect(hero.locator('img.backdrop.blurred')).toHaveCount(1);
});

async function settings(page: Page, fanart: { built_in: boolean; on: boolean }) {
	const saved: Record<string, unknown>[] = [];
	await serve(page, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages', 'qualities', 'quality-kinds', 'download-rules/preview', 'quality-profiles'].map((k) => [k, []])),
		'system/config': CONFIG,
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
		titles: { items: [], total: 0 },
		'music/fanart': fanart
	});
	await page.route('**/api/v1/system/config', (r) => {
		if (r.request().method() !== 'PATCH') return r.fallback();
		saved.push(r.request().postDataJSON());
		return r.fulfill({ json: CONFIG });
	});
	await page.goto('/settings/metadata');
	return saved;
}

test('Posters & info: every key optional, short, with where to get it; the fanart.tv key saved', async ({ page }) => {
	const saved = await settings(page, { built_in: true, on: false });
	await expect(page.getByText('All optional; clear one and Save to remove it.')).toBeVisible();
	for (const [name, href] of [
		['Get a free key ↗', 'https://www.themoviedb.org/settings/api'],
		['Get a key ↗', 'https://thetvdb.com/api-information'],
		['Get a free personal key ↗', 'https://fanart.tv/get-an-api-key/']
	])
		await expect(page.getByRole('link', { name, exact: true })).toHaveAttribute('href', href);
	await expect(page.locator('#fanart')).toContainText('Music: fanart.tv (optional)');
	await expect(page.locator('#fanart')).toContainText('Artist backgrounds, photos and disc images.');
	await page.getByLabel('fanart.tv personal key').fill('  mykey  ');
	await page.locator('#fanart button.primary').click();
	await expect.poll(() => saved).toEqual([{ fanart: { personal_key: 'mykey' } }]);
});

test("a copy without Fetchbox's project key: says fanart.tv is only in releases, no field", async ({ page }) => {
	await settings(page, { built_in: false, on: false });
	await expect(page.locator('#fanart')).toContainText('Only Fetchbox’s releases can use fanart.tv');
	await expect(page.getByLabel('fanart.tv personal key')).toHaveCount(0);
});

test("a title's set-once settings fold to one line: how long it's kept and its folder, opened to change", async ({ page }) => {
	await serve(page, artistPage({ on: false, background: null, backgrounds: [], photo: null, albums: {} }));
	await page.goto('/title/t-band');
	const once = page.locator('details.once');
	await expect(once.locator('summary')).toContainText('Keep & folder');
	await expect(once.locator('summary')).toContainText('Portishead');
	await expect(page.getByLabel('Quality')).toBeVisible(); // (what gets the files: still up front)
	await expect(once.getByText('/m/Portishead')).toBeHidden();
	await once.locator('summary').click();
	await expect(once.getByText('/m/Portishead')).toBeVisible();
});
