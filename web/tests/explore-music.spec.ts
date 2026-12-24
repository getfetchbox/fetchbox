// Music on Add, as movies: a mouse resting on an album or artist plays its best-known
// song's video in the card (in place of the cover, the button gone once it plays); one
// YouTube allows only on YouTube: Watch on YouTube; none: no button. "In your library" is
// the first row of every type: the Library page's titles in its order.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const album = (n: number, name: string, ids: { deezer?: number; mbid?: string } = {}) => ({
	key: `a${n}`, name, byline: 'Band', year: 2020, overview: '', poster_url: null, backdrop_url: null,
	album: { name, mbid: ids.mbid ?? '', deezer_id: ids.deezer ?? null },
	artist: { name: 'Band', mbid: '', sort_name: 'Band', type: null, country: null, disambiguation: '', begin_year: null, in_library: null, deezer_id: ids.deezer ? 77 : null },
	hit: null, title_id: null
});
const ALBUMS = [
	album(1, 'Plays Here', { deezer: 101 }),
	album(2, 'YouTube Only', { deezer: 102 }),
	album(3, 'No Video', { mbid: 'mb-3' }),
	album(4, 'Nothing To Go By'),
	album(5, 'Busy Now', { deezer: 105 })
];
// what /music/youtube answers, by the Deezer album (or MusicBrainz) id asked about
const VIDEOS: Record<string, string | null> = { '101': 'album-video', '102': 'embed-blocked', 'mb-3': null, '105': 'busy-video' };
const BAND = '11111111-1111-1111-1111-111111111111';
const title = (id: string, kind: string, name: string, added: string, year: number, extra: object = {}) => ({
	id, kind, name, sort_name: name, year, added_at: added, overview: '', poster_url: null, picture_copy: null, tmdb_id: null, mbid: null,
	wanted: [{ id: `w-${id}`, state: 'acquired', monitored: true }], episodes: null, albums: null, items: null, available_from: null, ...extra
});
const LIBRARY = [
	title('t-b', 'movie', 'Beta Film', '2026-03-01T00:00:00Z', 2001, { tmdb_id: 202 }),
	title('t-a', 'movie', 'Alpha Film', '2026-01-01T00:00:00Z', 2010, { tmdb_id: 201 }),
	title('t-c', 'movie', 'Gamma Film', '2026-02-01T00:00:00Z', 1999, { tmdb_id: 203 }),
	title('t-band', 'music', 'The Band', '2026-02-15T00:00:00Z', 1990, { mbid: BAND, wanted: [], albums: { albums: 2, monitored: 2, acquired: 2, missing: 0 } })
];
let asked: URLSearchParams[] = [];
let busy = true;

async function open(page: Page, kind: 'Movies' | 'Music') {
	await page.goto('/add');
	if (kind === 'Music') await page.getByRole('tab', { name: 'Music' }).click();
}

test.beforeEach(async ({ page }) => {
	asked = [];
	busy = true;
	await serve(page, {
		'trending/kinds': [
			{ id: 'movie', name: 'Movies', popular: '', popular_windows: true },
			{ id: 'music', name: 'Music', popular: '', popular_windows: false }
		],
		'trending/explore': { available: true, source: 'open', region: 'US', hero: [], rows: [{ key: 'new_releases', service: '', service_logo: null, because: '', items: [] }], genres: [], moods: [] },
		'trending/shelves': { available: true, square: true, credit: 'listenbrainz_deezer', hero: [], genres: [], moods: [], rows: [{ key: 'top_albums', name: '', items: ALBUMS }] },
		titles: { items: LIBRARY, next_cursor: null },
		'keep/leaving': [{ title_id: 't-c', expires_at: '2030-01-01T00:00:00Z' }],
		requests: [],
		'music/youtube': (u: URL) => {
			const q = u.searchParams;
			asked.push(q);
			const search = `https://www.youtube.com/results?search_query=${encodeURIComponent(`${q.get('artist')} ${q.get('album')}`.trim())}`;
			if (q.get('what') === 'page') return { video: null, page: q.get('album_mbid') ? 'https://www.youtube.com/playlist?list=OLAK-exact' : null, search, later: false };
			if (q.get('artist_mbid') === BAND) return { video: 'band-video', page: null, search, later: false };
			const id = q.get('deezer_album') !== '0' ? q.get('deezer_album')! : q.get('album_mbid')!;
			if (id === '105' && busy) return ((busy = false), { video: null, page: null, search, later: true });
			return { video: VIDEOS[id] ?? null, page: null, search, later: false };
		},
		'music/album': { album: 'Plays Here', album_kind: 'album', album_mbid: 'mb-pick', artist: 'Band', artist_mbid: BAND, cover: '', have: null, recording: null, title: null, year: 2020, links: [] }
	});
});

const card = (page: Page) => page.locator('.preview');
const poster = (page: Page, name: string, row = 'Top albums now') => page.locator(`section.row-wrap[aria-label="${row}"] .card`, { hasText: name }).locator('.pic');

test('an album: its song plays in the card, the YouTube button gone once it plays', async ({ page }) => {
	await open(page, 'Music');
	await poster(page, 'Plays Here').hover();
	await expect(card(page)).toHaveAttribute('aria-label', 'Plays Here');
	const player = card(page).locator('iframe');
	await expect(player).toHaveAttribute('src', /\/embed\/album-video\?/);
	await expect(player).toHaveClass(/shown/);
	await expect(card(page).getByRole('button', { name: '▶ YouTube', exact: true })).toHaveCount(0);
	await expect(card(page).locator('.sound')).toBeVisible();
	// asked by Deezer's ids (the chart's), not by name
	const q = asked.find((a) => a.get('deezer_album') === '101')!;
	expect(q.get('deezer_artist')).toBe('77');
	expect(q.get('album')).toBe('Plays Here');
});

test('one YouTube allows only on YouTube: Watch on YouTube, in a new tab', async ({ page }) => {
	await open(page, 'Music');
	await poster(page, 'YouTube Only').hover();
	const link = card(page).getByRole('link', { name: /Watch on YouTube/ });
	await expect(link).toHaveAttribute('href', 'https://www.youtube.com/watch?v=embed-blocked');
	await expect(link).toHaveAttribute('target', '_blank');
	await expect(card(page).locator('iframe')).toHaveCount(0);
});

test('none on YouTube, or nothing to find it by: no button, nothing played', async ({ page }) => {
	await open(page, 'Music');
	await poster(page, 'No Video').hover();
	await expect(card(page)).toHaveAttribute('aria-label', 'No Video');
	await page.waitForTimeout(600);
	await expect(card(page).locator('iframe')).toHaveCount(0);
	await expect(card(page).locator('.buttons')).toHaveCount(0);
	await page.mouse.move(2, 2);
	const before = asked.length;
	await poster(page, 'Nothing To Go By').hover();
	await expect(card(page)).toHaveAttribute('aria-label', 'Nothing To Go By');
	await page.waitForTimeout(600);
	await expect(card(page).locator('.buttons')).toHaveCount(0);
	expect(asked.length).toBe(before); // (no ids: not asked)
});

test("one that couldn't be looked up now is asked again next time", async ({ page }) => {
	await open(page, 'Music');
	await poster(page, 'Busy Now').hover();
	await expect(card(page)).toHaveAttribute('aria-label', 'Busy Now');
	await page.waitForTimeout(600);
	await expect(card(page).locator('iframe')).toHaveCount(0);
	await page.mouse.move(2, 2);
	await poster(page, 'Busy Now').hover();
	await expect(card(page).locator('iframe')).toHaveAttribute('src', /\/embed\/busy-video\?/);
	expect(asked.filter((a) => a.get('deezer_album') === '105')).toHaveLength(2);
});

test('In your library: first, the Library page’s titles of that type in its order', async ({ page }) => {
	await open(page, 'Movies');
	const rows = page.locator('.row-name');
	await expect(rows.first()).toHaveText('In your library');
	const names = page.locator('section.row-wrap[aria-label="In your library"] .card > .name');
	await expect(names).toHaveText(['Beta Film', 'Gamma Film', 'Alpha Film']); // (newest added first)
	// the Library page's Sort, this device's
	await page.evaluate(() => localStorage.setItem('fb-library-sort', 'name'));
	await open(page, 'Movies');
	await expect(names).toHaveText(['Alpha Film', 'Beta Film', 'Gamma Film']);
	await page.evaluate(() => localStorage.setItem('fb-library-sort', 'year'));
	await open(page, 'Movies');
	await expect(names).toHaveText(['Alpha Film', 'Beta Film', 'Gamma Film']);
	// leaving soonest: by when each is deleted (kept only a while), as the Library page does
	await page.evaluate(() => localStorage.setItem('fb-library-sort', 'left'));
	await open(page, 'Movies');
	await expect(names).toHaveText(['Gamma Film', 'Alpha Film', 'Beta Film']);
	// music: the artists in the library, first; one opens its page
	await open(page, 'Music');
	await expect(rows.first()).toHaveText('In your library');
	await expect(page.locator('section.row-wrap[aria-label="In your library"] .card > .name')).toHaveText(['The Band']);
});

test('an artist in the library: their best-known song plays, asked by their MusicBrainz id', async ({ page }) => {
	await open(page, 'Music');
	await poster(page, 'The Band', 'In your library').hover();
	await expect(card(page).locator('iframe')).toHaveAttribute('src', /\/embed\/band-video\?/);
	const q = asked.find((a) => a.get('artist_mbid') === BAND)!;
	expect(q.get('album') ?? '').toBe(''); // (an artist: not an album)
	expect(q.get('what') ?? 'video').toBe('video');
});

test("Add's dialog: a YouTube link beside MusicBrainz's (exact when known)", async ({ page }) => {
	await open(page, 'Music');
	await page.locator('section.row-wrap[aria-label="Top albums now"] .card', { hasText: 'Plays Here' }).click();
	const link = page.locator('dialog[open] .links a', { hasText: 'YouTube' });
	await expect(link).toHaveAttribute('href', 'https://www.youtube.com/playlist?list=OLAK-exact');
	await expect(link).toHaveAttribute('target', '_blank');
	const q = asked.find((a) => a.get('what') === 'page')!;
	expect(q.get('album_mbid')).toBe('mb-pick');
	expect(q.get('artist_mbid')).toBe(BAND);
});
