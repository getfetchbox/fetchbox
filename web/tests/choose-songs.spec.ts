// An album's songs, ticked in Add's dialog: a song searched for comes ticked alone (from
// the album it's on); an album searched for, all of it. Any can be changed; all of them is
// the album, none can't be added. What's sent is exactly what's ticked.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const U2 = 'a3cb23fc-acd3-4ce0-8f36-1e5aa6a18432';
const ATYCLB = 'b9a6b2b5-0000-4000-8000-000000000001';
const rec = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const TRACKS = ['Beautiful Day', 'Stuck in a Moment', 'Elevation', 'Walk On', 'Kite'].map((title, i) => ({ disc: 1, number: i + 1, title, length_ms: 240_000, recording: rec(i + 1) }));
const PICK = { artist_mbid: U2, artist: 'U2', album_mbid: ATYCLB, album: "All That You Can't Leave Behind", album_kind: 'album', year: 2000, cover: '' };

async function open(page: Page, what: 'song' | 'album', mine: unknown = null, slowFolders = 0): Promise<unknown[]> {
	const sent: unknown[] = [];
	await serve(page, {
		'music/find': {
			artists: [],
			songs: [{ title: 'Elevation', artist: 'U2', album: 'U218 Singles', isrc: 'GBAAN0000229', cover: null, seconds: 227 }],
			albums: [{ title: "All That You Can't Leave Behind", artist: 'U2', kind: 'album', tracks: 11, cover: null }],
			first: what === 'song' ? 'songs' : 'albums',
			problem: null
		},
		'music/song': { ...PICK, recording: rec(3), title: 'Elevation', have: null, mine },
		'music/album': { ...PICK, recording: null, title: null, have: null, mine },
		'music/album-tracks': (u: URL) => (expect(u.searchParams.get('album_mbid')).toBe(ATYCLB), TRACKS),
		'music/about': { album: {}, artist: {}, photo: null },
		'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }],
		destinations: [{ id: 'd1', name: 'Music', path: '/m', kind: 'music', recycle: true }]
	});
	if (slowFolders)
		await page.route('**/api/v1/destinations', async (r) => {
			await new Promise((done) => setTimeout(done, slowFolders));
			await r.fulfill({ json: [{ id: 'd1', name: 'Music', path: '/data/Music', media_kind: 'music', is_default: true, recycle: true }] });
		});
	await page.route('**/api/v1/music/want-later', (r) => (sent.push(r.request().postDataJSON()), r.fulfill({ status: 202, json: { job_id: 'j1' } })));
	await page.goto('/add');
	await page.getByRole('tab', { name: 'Music' }).click();
	await page.getByRole('textbox', { name: 'Search' }).fill('elevation');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	if (what === 'song') await page.getByRole('button', { name: 'Add the song Elevation by U2' }).click();
	else await page.getByRole('button', { name: /All That You Can't Leave Behind/ }).first().click();
	return sent;
}
const list = (page: Page) => page.getByRole('group', { name: "Songs of All That You Can't Leave Behind" });
const box = (page: Page, n: number, title: string) => list(page).getByRole('checkbox', { name: `${n}. ${title}` });

test('a song searched for: ticked alone, from the album it is on; more ticked, just those', async ({ page }) => {
	const sent = await open(page, 'song');
	const dialog = page.getByRole('dialog');
	await expect(box(page, 3, 'Elevation')).toBeChecked();
	for (const [n, t] of [[1, 'Beautiful Day'], [2, 'Stuck in a Moment'], [4, 'Walk On'], [5, 'Kite']] as const) await expect(box(page, n, t)).not.toBeChecked();
	await expect(dialog).toContainText('Only this song is downloaded');
	await box(page, 4, 'Walk On').check();
	await expect(dialog).toContainText("2 songs of All That You Can't Leave Behind: only those are downloaded");
	// Select all says how many while some are ticked; ticked all, it's the album
	await expect(list(page).getByRole('checkbox', { name: '2 selected' })).toHaveJSProperty('indeterminate', true);
	await list(page).getByRole('checkbox', { name: '2 selected' }).check();
	await expect(dialog).toContainText('Only this album is downloaded');
	// none: Add waits, and says why
	await list(page).getByRole('checkbox', { name: 'Select all' }).uncheck();
	await expect(dialog).toContainText('Tick at least one song to add.');
	await expect(dialog.getByRole('button', { name: 'Add', exact: true })).toBeDisabled();
	await box(page, 3, 'Elevation').check();
	await box(page, 5, 'Kite').check();
	await dialog.getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0]).toMatchObject({
		what: 'song',
		pick: { artist_mbid: U2, album_mbid: ATYCLB, song: null, songs: [{ recording: rec(3), title: 'Elevation' }, { recording: rec(5), title: 'Kite' }] }
	});
});

test('just the song searched for: sent as that song', async ({ page }) => {
	const sent = await open(page, 'song');
	await expect(box(page, 3, 'Elevation')).toBeChecked();
	await page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0]).toMatchObject({ pick: { songs: [{ recording: rec(3), title: 'Elevation' }] } });
});

test('an album searched for: all of it ticked, sent as the album; one unticked, the rest', async ({ page }) => {
	const sent = await open(page, 'album');
	const dialog = page.getByRole('dialog');
	for (const [i, t] of TRACKS.entries()) await expect(box(page, i + 1, t.title)).toBeChecked();
	await expect(dialog).toContainText('Only this album is downloaded');
	await dialog.getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0]).toMatchObject({ what: 'album', pick: { song: null, songs: null } });
});

test('an album with one song unticked: the other four', async ({ page }) => {
	const sent = await open(page, 'album');
	await box(page, 2, 'Stuck in a Moment').uncheck();
	await page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect((sent[0] as { pick: { songs: { title: string }[] } }).pick.songs.map((x) => x.title)).toEqual(['Beautiful Day', 'Elevation', 'Walk On', 'Kite']);
});

// some of the album yours already: ticked for good (said: here, or looked for), and only
// what's newly ticked is sent; all of it ticked: the album
const MINE = { whole: false, wanted: [{ recording: rec(1), title: 'Beautiful Day' }, { recording: rec(4), title: 'Walk On' }], here: [{ recording: rec(1), title: 'Beautiful Day' }] };

test('songs yours already: ticked for good, said so; only the new one sent', async ({ page }) => {
	const sent = await open(page, 'song', MINE);
	const dialog = page.getByRole('dialog');
	await expect(box(page, 1, 'Beautiful Day')).toBeChecked();
	await expect(box(page, 1, 'Beautiful Day')).toBeDisabled();
	await expect(box(page, 4, 'Walk On')).toBeChecked();
	await expect(box(page, 4, 'Walk On')).toBeDisabled();
	await expect(list(page).getByText('Have it')).toHaveCount(1);
	await expect(list(page).getByText('Looking for it')).toHaveCount(1);
	await expect(box(page, 3, 'Elevation')).toBeChecked();
	await expect(dialog).toContainText('Only this song is downloaded');
	// Select all off: yours stay ticked; nothing new, Add waits
	await list(page).getByRole('checkbox', { name: '3 selected' }).check(); // (–: all, then none)
	await list(page).getByRole('checkbox', { name: 'Select all' }).uncheck();
	await expect(box(page, 1, 'Beautiful Day')).toBeChecked();
	await expect(box(page, 3, 'Elevation')).not.toBeChecked();
	await expect(dialog).toContainText('The songs ticked are yours already');
	await expect(dialog.getByRole('button', { name: 'Add', exact: true })).toBeDisabled();
	await box(page, 3, 'Elevation').check();
	await dialog.getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0]).toMatchObject({ pick: { song: null, songs: [{ recording: rec(3), title: 'Elevation' }] } });
});

test('the rest of an album some of which is yours: sent as the album', async ({ page }) => {
	const sent = await open(page, 'album', MINE);
	for (const [i, t] of TRACKS.entries()) await expect(box(page, i + 1, t.title)).toBeChecked();
	await page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0]).toMatchObject({ pick: { song: null, songs: null } });
});

test('all of it yours: nothing to add, said so', async ({ page }) => {
	await open(page, 'album', { whole: true, wanted: [], here: [] });
	const dialog = page.getByRole('dialog');
	await expect(box(page, 2, 'Stuck in a Moment')).toBeDisabled();
	await expect(dialog).toContainText('All of it is yours already');
	await expect(dialog.getByRole('button', { name: 'Add', exact: true })).toBeDisabled();
});

test("Library folder: the type's folder from Settings, even when the folder list comes after the window opened", async ({ page }) => {
	await open(page, 'album', null, 1500);
	await expect(page.getByRole('dialog').getByRole('combobox', { name: 'Library folder' })).toHaveValue('/data/Music');
});
