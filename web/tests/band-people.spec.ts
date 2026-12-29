// Everything linked: a band's page shows its members (still in it first, then who left, with
// their years), a solo artist's shows them first (even alone) and the bands they're in; each
// face opens that person's page in Music, else their own page (their music; on TMDB too, their
// person page). A musician's page: who they are, their bands, their music a row a kind (a song
// opens Add's dialog for that song). Nothing known, or MusicBrainz not answering: no row.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const BAND = 'a74b1b7f-71a5-4011-9441-d0b5e4122711';
const THOM = '8ed2e0b3-aa4c-4e13-bec3-dc7393ed4d6b';
const JONNY = '0bdb0ba0-4f0d-4ae4-bc4d-40e5e8a6c8a9';
const SYD = '4fbb1d8a-1e6c-4c3d-9f42-0f2c2c6d1b6e';
const PHOTO = 'data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==';

const musicTitle = (id: string, mbid: string, name: string) => ({
	id, kind: 'music', tmdb_id: null, imdb_id: null, tvdb_id: null, mbid, name, sort_name: name, year: null, status: null,
	profile_id: 'p1', destination_id: null, monitor_mode: 'all', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null, wanted: [],
	about: {}, any_size: false, byline: '', facts: [], genres: [], overview: '', episodes: null, albums: { albums: 0, monitored: 0, acquired: 0, missing: 0 },
	items: null, available_from: null, meta: {}, etag: '"1"'
});
const titlePage = (id: string, mbid: string, name: string) => ({
	[`titles/${id}`]: musicTitle(id, mbid, name),
	[`titles/${id}/albums`]: [],
	[`titles/${id}/files`]: [],
	[`titles/${id}/history`]: { items: [], next_cursor: null },
	[`titles/${id}/versions`]: { items: [], versions: [] },
	[`titles/${id}/pictures`]: { automatic: null, chosen: false, current: null, options: [] },
	[`titles/${id}/folder`]: { library_folder_id: 'd1', library_folder_name: 'Music', library_folder_path: '/m', own: false, path: `/m/${name}`, remembered: false },
	calendar: [],
	'plugins/panels': [],
	'plugins/actions': [],
	'discovery/related-artists': [],
	'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }]
});
const who = (mbid: string, name: string, extra: Record<string, unknown> = {}) => ({ mbid, name, current: true, begin_year: null, end_year: null, in_library: null, self: false, ...extra });
const faces = (page: Page) => page.locator('.cast .person');

test("a band's members: still in it first, then who left; each opens their page", async ({ page }) => {
	const photos: string[] = [];
	await serve(page, {
		...titlePage('t-band', BAND, 'Radiohead'),
		'music/members': (u: URL) => (
			expect(u.searchParams.get('artist')).toBe(BAND),
			{ kind: 'members', people: [who(JONNY, 'Jonny Greenwood', { begin_year: 1985 }), who(THOM, 'Thom Yorke', { in_library: 't-thom' }), who(SYD, 'Syd Old', { current: false, begin_year: 1985, end_year: 1990 })] }
		),
		'music/artist-photo': (u: URL) => (photos.push(u.searchParams.get('artist')!), { photo: u.searchParams.get('artist') === THOM ? PHOTO : null })
	});
	await page.goto('/title/t-band');
	await expect(page.getByRole('heading', { level: 2, name: 'Members' })).toBeVisible();
	await expect(faces(page)).toHaveCount(3);
	await expect(faces(page).nth(0)).toContainText('Jonny Greenwood');
	await expect(faces(page).nth(0)).toContainText('Since 1985');
	await expect(faces(page).nth(2)).toContainText('Former · 1985–1990');
	// in the library: their page there; not: their own page (by id)
	await expect(faces(page).nth(1)).toHaveAttribute('href', '/title/t-thom');
	await expect(faces(page).nth(0)).toHaveAttribute('href', `/add?artist=${JONNY}`);
	await expect(faces(page).nth(0)).not.toHaveAttribute('target', '_blank');
	// photos one by one, only what MusicBrainz links to them
	await expect(faces(page).nth(1).locator('img')).toHaveAttribute('src', PHOTO);
	await expect.poll(() => photos.length).toBe(3);
	await expect(faces(page).nth(0).locator('img')).toHaveCount(0);
});

test('a solo artist: themselves first (to their movies and shows), then their bands', async ({ page }) => {
	await serve(page, {
		...titlePage('t-thom', THOM, 'Thom Yorke'),
		'music/members': { kind: 'solo', people: [who(THOM, 'Thom Yorke', { self: true, in_library: 't-thom' }), who(BAND, 'Radiohead'), who(SYD, 'On a Friday', { current: false, end_year: 1991 })] },
		'music/artist-photo': { photo: null },
		[`trending/explore/artist/${THOM}/person`]: { tmdb_id: 74336, name: 'Thom Yorke' }
	});
	await page.goto('/title/t-thom');
	await expect(page.getByRole('heading', { level: 2, name: 'Artist & bands' })).toBeVisible();
	await expect(faces(page).nth(0)).toContainText('Solo artist');
	await expect(faces(page).nth(0)).toHaveAttribute('href', '/add?person=74336');
	await expect(faces(page).nth(1)).toHaveAttribute('href', `/add?artist=${BAND}`);
	await expect(faces(page).nth(2)).toContainText('Former · –1991');
});

test('a solo artist alone, not on TMDB: their face, no link (their own page)', async ({ page }) => {
	await serve(page, {
		...titlePage('t-solo', THOM, 'Solo Singer'),
		'music/members': { kind: 'solo', people: [who(THOM, 'Solo Singer', { self: true, in_library: 't-solo' })] },
		'music/artist-photo': { photo: null },
		[`trending/explore/artist/${THOM}/person`]: { tmdb_id: null, name: '' }
	});
	await page.goto('/title/t-solo');
	await expect(page.getByRole('heading', { level: 2, name: 'Artist', exact: true })).toBeVisible();
	await expect(faces(page)).toHaveCount(1);
	await expect(page.locator('.cast div.person')).toContainText('Solo Singer');
});

test('nothing known, or MusicBrainz not answering: no row', async ({ page }) => {
	await serve(page, { ...titlePage('t-band', BAND, 'Radiohead'), 'music/members': { kind: '', people: [] } });
	await page.goto('/title/t-band');
	await expect(page.getByRole('heading', { name: 'Radiohead' })).toBeVisible();
	await page.waitForTimeout(400);
	await expect(page.getByRole('heading', { name: 'Members' })).toHaveCount(0);
	await expect(faces(page)).toHaveCount(0);
});

const artistAsk = (artist: string | null, rows: unknown[], person_tmdb_id: number | null = null) => ({
	artist: artist === null ? null : { mbid: JONNY, name: 'Jonny Greenwood', sort_name: 'Greenwood, Jonny', type: null, country: null, disambiguation: '', begin_year: null, in_library: artist || null },
	rows,
	person_tmdb_id
});
const mrow = (key: string, items: unknown[]) => ({ key, name: '', because: '', watched: false, items });
const shelf = (key: string, name: string, extra: Record<string, unknown>) => ({
	key, name, year: 2020, byline: 'Jonny Greenwood', overview: '', poster_url: null, backdrop_url: null, title_id: null, hit: null, album: null, song: null,
	artist: { mbid: JONNY, name: 'Jonny Greenwood', sort_name: 'Greenwood, Jonny', type: null, country: null, disambiguation: '', begin_year: null, in_library: null },
	...extra
});
const musicianApi = (page_: unknown) => ({
	[`trending/explore/artist/${JONNY}`]: page_,
	'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
	'music/members': { kind: 'solo', people: [who(JONNY, 'Jonny Greenwood', { self: true }), who(BAND, 'Radiohead')] },
	'music/artist-photo': { photo: null },
	'music/about': { artist: { en: { text: 'An English musician.', url: 'https://en.wikipedia.org/wiki/x' } }, album: {}, photo: null },
	'music/song': { album: 'Phantom Thread', album_kind: 'album', album_mbid: 'mb-pt', artist: 'Jonny Greenwood', artist_mbid: JONNY, cover: '', have: null, recording: 'rec-1', title: 'House of Woodcock', year: 2017, links: [] },
	'discovery/related-artists': [],
	'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }],
	[`trending/explore/artist/${JONNY}/person`]: { tmdb_id: null, name: '' }
});

test("a musician's page: who they are, their bands, their music; a song opens Add's dialog for it", async ({ page }) => {
	const asked: string[] = [];
	await serve(page, {
		...musicianApi(
			artistAsk('', [
				mrow('music_songs', [shelf('song:0', 'House of Woodcock', { song: { name: 'House of Woodcock', artist: 'Jonny Greenwood', isrc: null } })]),
				mrow('music_soundtracks', [shelf('mb:1', 'Phantom Thread', { album: { mbid: 'mb-pt', name: 'Phantom Thread', year: 2017, deezer_id: null } })])
			])
		),
		'music/song': (u: URL) => (asked.push(`${u.searchParams.get('title')}|${u.searchParams.get('artist')}`), musicianApi(null)['music/song'])
	});
	await page.goto(`/add?artist=${JONNY}`);
	await expect(page.getByRole('heading', { level: 1, name: 'Jonny Greenwood' })).toBeVisible();
	await expect(page.getByText('An English musician.')).toBeVisible();
	await expect(page.getByRole('link', { name: 'MusicBrainz ↗' })).toHaveAttribute('href', `https://musicbrainz.org/artist/${JONNY}`);
	await expect(page.getByRole('link', { name: 'TMDB ↗' })).toHaveCount(0);
	await expect(page.getByRole('heading', { level: 3, name: 'Artist & bands' })).toBeVisible();
	await expect(page.getByRole('heading', { level: 3, name: /^Popular songs/ })).toBeVisible();
	await expect(page.getByRole('heading', { level: 3, name: 'Soundtracks' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Add artist' })).toBeVisible();
	await page.locator('.track .card[aria-label="House of Woodcock"]').click();
	await expect(page.locator('dialog[open]')).toContainText('House of Woodcock');
	expect(asked).toEqual(['House of Woodcock|Jonny Greenwood']);
});

test("a musician who's on TMDB: their person page is theirs", async ({ page }) => {
	await serve(page, {
		...musicianApi(artistAsk('', [], 74333)),
		'trending/explore/person/74333': { available: true, source: 'tmdb', region: '', hero: [], genres: [], moods: [], rows: [], person: { tmdb_id: 74333, name: 'Jonny Greenwood', photo_url: null, biography: '', birthday: null, deathday: null, place_of_birth: null, known_for: 'Sound', imdb_id: null, wikidata_id: 'Q1' } },
		'trending/explore/person/74333/music': artistAsk('', [mrow('music_soundtracks', [shelf('mb:1', 'Phantom Thread', { album: { mbid: 'mb-pt', name: 'Phantom Thread', year: 2017, deezer_id: null } })])])
	});
	await page.goto(`/add?artist=${JONNY}`);
	await expect(page).toHaveURL(/\/add\?person=74333$/);
	await expect(page.getByRole('heading', { level: 1, name: 'Jonny Greenwood' })).toBeVisible();
	// their music, and their bands, on it too
	await expect(page.getByRole('heading', { level: 3, name: /^Soundtracks/ })).toBeVisible();
	await expect(page.getByRole('heading', { level: 3, name: 'Artist & bands' })).toBeVisible();
});

test('a musician in the library: their page there', async ({ page }) => {
	await serve(page, { ...musicianApi(artistAsk('t-jonny', [])), ...titlePage('t-jonny', JONNY, 'Jonny Greenwood') });
	await page.goto(`/add?artist=${JONNY}`);
	await expect(page).toHaveURL(/\/title\/t-jonny$/);
});

test('MusicBrainz busy: said so, not a page left loading', async ({ page }) => {
	await serve(page, musicianApi(artistAsk(null, [])));
	await page.goto(`/add?artist=${JONNY}`);
	await expect(page.getByText('MusicBrainz is busy right now: try again in a minute.')).toBeVisible();
});

test("who they've worked with: a row of its own, the most often first, not the members again", async ({ page }) => {
	const ED = 'b8a7c51f-362c-4dcb-a259-bc6e0095f0a6';
	await serve(page, {
		...titlePage('t-thom', THOM, 'Thom Yorke'),
		'music/members': { kind: 'solo', people: [who(THOM, 'Thom Yorke', { self: true, in_library: 't-thom' }), who(BAND, 'Radiohead')] },
		'music/artist-photo': { photo: null },
		[`trending/explore/artist/${THOM}/person`]: { tmdb_id: null, name: '' },
		[`trending/explore/artist/${THOM}/worked-with`]: {
			people: [
				{ mbid: BAND, name: 'Radiohead', releases: 9, in_library: null }, // (in the row above: not again)
				{ mbid: ED, name: 'Ed Sheeran', releases: 2, in_library: 't-ed' },
				{ mbid: JONNY, name: 'Jonny Greenwood', releases: 1, in_library: null }
			]
		}
	});
	await page.goto('/title/t-thom');
	await expect(page.getByRole('heading', { level: 2, name: 'Worked with' })).toBeVisible();
	const row = page.locator('h2:has-text("Worked with") + .cast .person');
	await expect(row).toHaveCount(2);
	await expect(row.nth(0)).toContainText('Ed Sheeran');
	await expect(row.nth(0)).toContainText('On 2 releases');
	await expect(row.nth(0)).toHaveAttribute('href', '/title/t-ed');
	await expect(row.nth(1)).toContainText('On 1 release');
	await expect(row.nth(1)).toHaveAttribute('href', `/add?artist=${JONNY}`);
});

test("Add's dialog: the members, not who they worked with (Add's own look-ups first)", async ({ page }) => {
	const asked: string[] = [];
	await serve(page, {
		...musicianApi(artistAsk('', [mrow('music_albums', [shelf('mb:1', 'An Album', { album: { mbid: 'mb-1', name: 'An Album', year: 2020, deezer_id: null } })])])),
		'music/members': { kind: 'solo', people: [who(JONNY, 'Jonny Greenwood', { self: true }), who(BAND, 'Radiohead')] },
		[`trending/explore/artist/${JONNY}/worked-with`]: () => (asked.push('worked-with'), { people: [] }),
		destinations: []
	});
	await page.goto(`/add?artist=${JONNY}`);
	await expect(page.getByRole('heading', { level: 3, name: 'Artist & bands' })).toBeVisible();
	await expect.poll(() => asked.length).toBe(1); // (the page's own row)
	await page.getByRole('button', { name: 'Add artist' }).click();
	const dialog = page.locator('dialog[open]');
	await expect(dialog.getByText('Artist & bands')).toBeVisible();
	await expect(dialog.locator('.cast .person').first()).toContainText('Jonny Greenwood');
	await page.waitForTimeout(400);
	expect(asked.length).toBe(1);
});

test('back to the tab: the page reads its title again, but the members and who they worked with stay as they are', async ({ page }) => {
	const asked = { members: 0, worked: 0 };
	await serve(page, {
		...titlePage('t-band', BAND, 'Radiohead'),
		'music/members': () => (asked.members++, { kind: 'members', people: [who(THOM, 'Thom Yorke')] }),
		[`trending/explore/artist/${BAND}/worked-with`]: () => (asked.worked++, { people: [] }),
		'music/artist-photo': { photo: null }
	});
	const titleReads: string[] = [];
	page.on('request', (r) => r.url().endsWith('/titles/t-band') && titleReads.push(r.url()));
	await page.goto('/title/t-band');
	await expect(faces(page)).toHaveCount(1);
	await expect.poll(() => asked.worked).toBe(1);
	const reads = titleReads.length;
	await page.evaluate(() => {
		for (const s of ['hidden', 'visible']) {
			Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => s });
			document.dispatchEvent(new Event('visibilitychange'));
		}
	});
	await expect.poll(() => titleReads.length).toBeGreaterThan(reads);
	await page.waitForTimeout(1000);
	expect(asked).toEqual({ members: 1, worked: 1 });
	await expect(faces(page)).toHaveCount(1);
});
