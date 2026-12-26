// The same person in movies and in Music: a person's page shows their albums (a composer's
// first, after what's in the library), each card's own status; not in the library: Add artist
// opens Add's dialog for them, an album Add's dialog for it; in the library: the row links to
// their page. A Music artist's page: Movies and shows, when they're on TMDB too. Nothing found
// (or the lookup failing): nothing extra, the page as before.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const ZIM = 'e6de1f3b-6484-491c-88dd-6d619f142abc';
const film = (tmdb_id: number, name: string, extra: Record<string, unknown> = {}) => ({
	kind: 'movie', tmdb_id, name, original_name: null, original_language: null, year: 2024, released: '2024-06-01', overview: '', poster_url: null,
	rating: null, votes: null, animation: null, backdrop_url: null, genre_ids: [], title_id: null, has_trailer: false, part: null, ...extra
});
const mrow = (key: string, items: unknown[]) => ({ key, name: '', because: '', watched: false, items });
const row = (key: string, items: unknown[]) => ({ key, service: '', service_logo: null, because: '', watched: false, items });
const person = (known_for: string, rows: unknown[]) => ({
	available: true, source: 'tmdb', region: '', hero: [], genres: [], moods: [], rows,
	person: { tmdb_id: 947, name: 'Hans Zimmer', photo_url: null, biography: '', birthday: null, deathday: null, place_of_birth: null, known_for, imdb_id: null, wikidata_id: 'Q76364' }
});
const artist = (in_library: string | null) => ({ mbid: ZIM, name: 'Hans Zimmer', sort_name: 'Zimmer, Hans', type: null, country: null, disambiguation: '', begin_year: null, in_library });
const album = (n: number, name: string, in_library: string | null) => ({
	key: `mb:${n}`, name, year: 2020 + n, byline: 'Hans Zimmer', overview: '', poster_url: null, backdrop_url: null,
	title_id: in_library, artist: artist(in_library), album: { mbid: `mb-${n}`, name, year: 2020 + n, deezer_id: null }, hit: null
});
const own = (n: number, name: string, state: string) => ({
	id: `al-${n}`, name, mbid: `mb-${n}`, kind: 'other', release_date: '2020-01-01', cover_url: null, edition_mbid: null,
	editions: [], secondary_types: ['Soundtrack'], songs: null, tracks: [], about: null, wanted: { id: `w-${n}`, state, monitored: true }
});
const libraryTitle = {
	id: 't-zim', kind: 'music', tmdb_id: null, imdb_id: null, tvdb_id: null, mbid: ZIM, name: 'Hans Zimmer', sort_name: 'Zimmer, Hans', year: null, status: null,
	profile_id: 'p1', destination_id: null, monitor_mode: 'all', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null, wanted: [],
	about: {}, any_size: false, byline: '', facts: [], genres: [], overview: '', episodes: null, albums: { albums: 2, monitored: 2, acquired: 1, missing: 1 },
	items: null, available_from: null, meta: {}, etag: '"1"'
};
const titlePage = {
	'titles/t-zim': libraryTitle,
	'titles/t-zim/albums': [],
	'titles/t-zim/files': [],
	'titles/t-zim/history': { items: [], next_cursor: null },
	'titles/t-zim/versions': { items: [], versions: [] },
	'titles/t-zim/pictures': { automatic: null, chosen: false, current: null, options: [] },
	'titles/t-zim/folder': { library_folder_id: 'd1', library_folder_name: 'Music', library_folder_path: '/m', own: false, path: '/m/Hans Zimmer', remembered: false },
	calendar: [],
	'plugins/panels': [],
	'plugins/actions': [],
	'discovery/related-artists': [],
	'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }]
};

async function start(page: Page, known_for: string, music: unknown, more: Record<string, unknown> = {}) {
	const asked: string[] = [];
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore/person/947': person(known_for, [row('person_library', [film(1, 'Mine Already', { title_id: 't1' })]), row('person_music', [film(2, 'Dune')]), row('person_acting', [film(3, 'A Cameo')])]),
		'trending/explore/person/947/music': () => (asked.push('music'), music),
		'music/album': () => (asked.push('album'), { album: 'Score One', album_kind: 'other', album_mbid: 'mb-1', artist: 'Hans Zimmer', artist_mbid: ZIM, cover: '', have: null, recording: null, title: null, year: 2021, links: [] }),
		'music/search': () => (asked.push('search'), [artist(null)]),
		'discovery/related-artists': [],
		'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }],
		...more
	});
	return asked;
}
const names = (page: Page) => page.locator('.row-wrap .row-name').allInnerTexts();
const card = (page: Page, name: string) => page.locator(`.track .card[aria-label="${name}"]`);

test("a composer's albums: after the library's row, square, each opens Add's dialog for it", async ({ page }) => {
	const asked = await start(page, 'Sound', { artist: artist(null), rows: [mrow('music_soundtracks', [album(1, 'Score One', null), album(2, 'Score Two', null)])] });
	await page.goto('/add?person=947');
	await expect(page.getByRole('heading', { level: 3, name: /^Soundtracks/ })).toBeVisible();
	const n = await names(page);
	expect([n[0], n[2], n[3]]).toEqual(['In your library', 'Music', 'Acting']);
	expect(n[1]).toContain('Soundtracks');
	const albums = page.locator('.row-wrap.square');
	await expect(albums.locator('.card')).toHaveCount(2);
	// square covers (the movie rows' stay tall)
	const box = (await albums.locator('.card .pic').first().boundingBox())!;
	expect(Math.abs(box.width - box.height)).toBeLessThan(2);
	await card(page, 'Score One').click();
	const dialog = page.locator('dialog[open]');
	await expect(dialog).toContainText('Score One');
	expect(asked).toContain('album');
});

test('Add artist: Add\'s dialog for them', async ({ page }) => {
	await start(page, 'Sound', { artist: artist(null), rows: [mrow('music_soundtracks', [album(1, 'Score One', null)])] });
	await page.goto('/add?person=947');
	await page.getByRole('button', { name: 'Add artist' }).click();
	await expect(page.locator('dialog[open]')).toContainText('Hans Zimmer');
});

test('in the library: the first row links to their page; each album its own status; a card opens their page', async ({ page }) => {
	await start(page, 'Acting', { artist: artist('t-zim'), rows: [mrow('music_soundtracks', [album(1, 'Had Score', 't-zim'), album(2, 'Wanted Score', 't-zim')])] }, {
		'titles/t-zim/albums': [own(1, 'Had Score', 'acquired'), own(2, 'Wanted Score', 'missing')],
		titles: { items: [libraryTitle], next_cursor: null },
		'titles/t-zim': libraryTitle
	});
	await page.goto('/add?person=947');
	await expect(page.getByRole('heading', { level: 3, name: /Soundtracks/ })).toBeVisible();
	// in the library: at the top (after the library's row), whatever they're known for
	expect((await names(page))[1]).toContain('Soundtracks');
	await expect(page.getByRole('link', { name: 'Their page in Music' })).toHaveAttribute('href', '/title/t-zim');
	await expect(page.getByRole('button', { name: 'Add artist' })).toHaveCount(0);
	await expect(card(page, 'Had Score').locator('.chip.acquired')).toHaveCount(1);
	await expect(card(page, 'Wanted Score').locator('.chip.acquired')).toHaveCount(0);
	await card(page, 'Had Score').click();
	await expect(page).toHaveURL(/\/title\/t-zim$/);
});

test('an actor who also sings: their albums after their movies and shows', async ({ page }) => {
	await start(page, 'Acting', { artist: artist(null), rows: [mrow('music_albums', [album(1, 'Songs', null)])] });
	await page.goto('/add?person=947');
	await expect(page.getByRole('heading', { level: 3, name: /^Albums/ })).toBeVisible();
	expect((await names(page)).at(-1)).toContain('Albums');
});

test('none found, or the lookup failing: the page as before', async ({ page }) => {
	await start(page, 'Sound', { artist: null, rows: [] });
	await page.goto('/add?person=947');
	await expect(page.getByRole('heading', { level: 3, name: 'Acting' })).toBeVisible();
	await page.waitForTimeout(300);
	expect(await names(page)).toEqual(['In your library', 'Music', 'Acting']);
});

test("a Music artist's page: Movies and shows, when they're on TMDB too", async ({ page }) => {
	await serve(page, {
		...titlePage,
		[`trending/explore/artist/${ZIM}/person`]: { tmdb_id: 947, name: 'Hans Zimmer' }
	});
	await page.goto('/title/t-zim');
	await expect(page.getByRole('link', { name: 'Movies and shows' })).toHaveAttribute('href', '/add?person=947');
});

test("a Music artist who isn't: no button", async ({ page }) => {
	const asked: string[] = [];
	await serve(page, {
		...titlePage,
		[`trending/explore/artist/${ZIM}/person`]: () => (asked.push('person'), { tmdb_id: null, name: '' })
	});
	await page.goto('/title/t-zim');
	await expect(page.getByRole('heading', { name: 'Hans Zimmer' })).toBeVisible();
	await expect.poll(() => asked.length).toBe(1);
	await expect(page.getByRole('link', { name: 'Movies and shows' })).toHaveCount(0);
});
