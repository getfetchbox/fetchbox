// Ticked and unticked on a title's page: an album's songs (its own box all of it, – when
// some; a disc's over its songs), and a show's episodes and seasons. Unticking something
// with files asks whether they stay (still yours) or are deleted too; nothing asked when
// there are none, and Cancel puts the box back.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

type Sent = { method: string; url: string; body: unknown };
const rec = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const base = {
	tmdb_id: null, imdb_id: null, tvdb_id: null, year: null, status: null, profile_id: 'p1', destination_id: null, monitor_mode: 'none', alt_titles: [],
	added_at: '2026-12-20T00:00:00Z', refreshed_at: null, wanted: [], about: {}, any_size: false, byline: '', facts: [], genres: [], overview: '',
	items: null, available_from: null, meta: {}, etag: '"1"'
};
const wanted = (id: string, title: string, state: string, monitored: boolean) => ({
	id, title_id: title, state, monitored, next_search_at: null, last_search_at: null, etag: '"1"', asked_only: false, cutoff_met: true, episode_id: null, held: false, lock: null
});
const file = (id: string, w: string, extra: Record<string, unknown> = {}) => ({
	id, relative_path: `x/${id}.flac`, size: 30_000_000, quality: { name: 'FLAC' }, wanted_item_ids: [w], destination_id: 'd1',
	custom_format_score: 0, imported_at: '2026-12-20T00:00:00Z', link_mode: null, mediainfo: null, original_name: null, release_group: null, ...extra
});
const common = (id: string) => ({
	[`titles/${id}/history`]: { items: [], next_cursor: null },
	[`titles/${id}/versions`]: { items: [], versions: [] },
	[`titles/${id}/pictures`]: { automatic: null, chosen: false, current: null, options: [] },
	[`titles/${id}/folder`]: { library_folder_id: 'd1', library_folder_name: 'Lib', library_folder_path: '/m', own: false, path: '/m/x', remembered: false },
	destinations: [{ id: 'd1', name: 'Lib', path: '/m', recycle: true }],
	calendar: [],
	'plugins/panels': [],
	'plugins/actions': [],
	'discovery/related-artists': [],
	'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }]
});
async function record(page: Page, re: RegExp): Promise<Sent[]> {
	const sent: Sent[] = [];
	await page.route(re, (r) => {
		const u = new URL(r.request().url());
		sent.push({ method: r.request().method(), url: u.pathname.replace('/api/v1', ''), body: r.request().postDataJSON() });
		return r.fulfill({ status: 204, body: '' });
	});
	return sent;
}

// ---- an album's songs ----------------------------------------------------------------------

const TRACKS = ['Airbag', 'Paranoid Android', 'Subterranean', 'Exit Music'].map((name, i) => ({
	id: `tr${i + 1}`, disc: i < 2 ? 1 : 2, number: (i % 2) + 1, name, length_ms: 240_000, recording: rec(i + 1), here: i === 0
}));
const artist = { ...base, id: 't-band', kind: 'music', mbid: 'a74b1b7f-71a5-4011-9441-d0b5e4122711', name: 'Radiohead', sort_name: 'radiohead', episodes: null, albums: { albums: 1, monitored: 1, acquired: 1, missing: 0 } };
const album = (songs: number[] | null, monitored = true) => ({
	id: 'ok', name: 'OK Computer', mbid: 'mb-ok', kind: 'album', release_date: '1997-05-21', cover_url: null, edition_mbid: null, editions: 0, secondary_types: [],
	songs: songs && songs.map((n) => TRACKS[n - 1].name), song_ids: songs && songs.map((n) => rec(n)), tracks: TRACKS, about: {},
	wanted: wanted('w-ok', 't-band', 'acquired', monitored)
});

async function openAlbum(page: Page, songs: number[] | null): Promise<Sent[]> {
	await serve(page, {
		...common('t-band'),
		'titles/t-band': artist,
		'titles/t-band/albums': [album(songs)],
		'titles/t-band/files': [file('f1', 'w-ok', { track_id: 'tr1' })]
	});
	const sent = await record(page, /\/api\/v1\/titles\/t-band\/albums\/ok\/songs$/);
	await page.goto('/title/t-band');
	await page.getByRole('button', { name: /OK Computer/ }).first().click();
	return sent;
}
const song = (page: Page, name: string) => page.getByRole('checkbox', { name: `${name} monitored`, exact: true });

test('songs of an album: wanted ones ticked, its box – ; one ticked: just those wanted', async ({ page }) => {
	const sent = await openAlbum(page, [1, 2]);
	await expect(song(page, 'OK Computer')).toHaveJSProperty('indeterminate', true);
	await expect(song(page, 'Airbag')).toBeChecked();
	await expect(song(page, 'Paranoid Android')).toBeChecked();
	await expect(song(page, 'Subterranean')).not.toBeChecked();
	await expect(page.getByRole('checkbox', { name: 'Disc 1 of OK Computer' })).toBeChecked();
	await expect(page.getByRole('checkbox', { name: 'Disc 2 of OK Computer' })).not.toBeChecked();
	await song(page, 'Subterranean').check();
	await expect.poll(() => sent).toEqual([{ method: 'PUT', url: '/titles/t-band/albums/ok/songs', body: { songs: [1, 2, 3].map((n) => ({ recording: rec(n), title: TRACKS[n - 1].name })) } }]);
});

test("a song you don't have unticked: nothing asked", async ({ page }) => {
	const sent = await openAlbum(page, [1, 2]);
	await song(page, 'Paranoid Android').uncheck();
	await expect.poll(() => sent).toEqual([{ method: 'PUT', url: '/titles/t-band/albums/ok/songs', body: { songs: [{ recording: rec(1), title: 'Airbag' }] } }]);
});

test('a song you have unticked: keep its file, delete it, or Cancel (ticked again)', async ({ page }) => {
	const sent = await openAlbum(page, [1, 2]);
	await song(page, 'Airbag').uncheck();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Stop getting Airbag? You have its file.');
	await expect(dialog).toContainText('The file stays where it is and still counts as yours.');
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(song(page, 'Airbag')).toBeChecked();
	expect(sent).toEqual([]);
	await song(page, 'Airbag').uncheck();
	await dialog.getByRole('button', { name: 'Keep files' }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0].body).toEqual({ songs: [{ recording: rec(2), title: 'Paranoid Android' }] });
	// (the fake's answers don't change: opened again, ticked as before)
	await page.reload();
	await page.getByRole('button', { name: /OK Computer/ }).first().click();
	await song(page, 'Airbag').uncheck();
	await dialog.getByText('Delete its files too').click();
	await dialog.getByRole('button', { name: 'Delete files' }).click();
	await expect.poll(() => sent.length).toBe(2);
	expect(sent[1].body).toEqual({ songs: [{ recording: rec(2), title: 'Paranoid Android' }], delete_files: true });
});

test("the album's box: – ticked is all of it; all unticked asks about its files", async ({ page }) => {
	const sent = await openAlbum(page, [1, 2]);
	await song(page, 'OK Computer').check();
	await expect.poll(() => sent).toEqual([{ method: 'PUT', url: '/titles/t-band/albums/ok/songs', body: { songs: null } }]);
	await song(page, 'OK Computer').uncheck();
	await expect(page.getByRole('dialog')).toContainText('Stop getting OK Computer?');
	await page.getByRole('dialog').getByRole('button', { name: 'Keep files' }).click();
	await expect.poll(() => sent.length).toBe(2);
	expect(sent[1].body).toEqual({ songs: [] });
});

test("a disc's box: its songs, the rest as they were", async ({ page }) => {
	const sent = await openAlbum(page, [1]);
	await expect(page.getByRole('checkbox', { name: 'Disc 1 of OK Computer' })).toHaveJSProperty('indeterminate', true);
	await page.getByRole('checkbox', { name: 'Disc 2 of OK Computer' }).check();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0].body).toEqual({ songs: [1, 3, 4].map((n) => ({ recording: rec(n), title: TRACKS[n - 1].name })) });
});

// ---- a show's episodes ---------------------------------------------------------------------

const ep = (n: number, monitored: boolean, state: string) => ({
	id: `e${n}`, number: n, name: `Episode ${n}`, air_date: '2010-01-01', absolute_number: null, overview: '', wanted: { ...wanted(`we${n}`, 't-show', state, monitored), episode_id: `e${n}` }
});
const show = { ...base, id: 't-show', kind: 'series', tmdb_id: 1396, mbid: null, name: 'Breaking Bad', sort_name: 'breaking bad', monitor_mode: 'all', episodes: { episodes: 2, monitored: 2, acquired: 1, missing: 1 }, albums: null };

async function openShow(page: Page): Promise<Sent[]> {
	await serve(page, {
		...common('t-show'),
		'titles/t-show': show,
		'titles/t-show/episodes': [{ number: 1, monitored: true, episodes: [ep(1, true, 'acquired'), ep(2, true, 'missing')] }],
		'titles/t-show/files': [file('f1', 'we1')],
		'discovery/related': { items: [], name: '' }
	});
	const sent = await record(page, /\/api\/v1\/(titles\/t-show\/(unwant|seasons\/1)|wanted\/we\d)$/);
	await page.goto('/title/t-show'); // (its season opens by itself: something to get in it)
	await expect(page.getByRole('button', { name: /Season 1/ })).toHaveAttribute('aria-expanded', 'true');
	return sent;
}

test("an episode you don't have unticked: as before, nothing asked", async ({ page }) => {
	const sent = await openShow(page);
	await page.getByRole('checkbox', { name: 'S01E02 monitored' }).uncheck();
	await expect.poll(() => sent).toEqual([{ method: 'PATCH', url: '/wanted/we2', body: { monitored: false } }]);
});

test('an episode you have unticked: keep (as before) or delete its file', async ({ page }) => {
	const sent = await openShow(page);
	const box = page.getByRole('checkbox', { name: 'S01E01 monitored' });
	await box.uncheck();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Stop getting S01E01?');
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(box).toBeChecked();
	await box.uncheck();
	await dialog.getByRole('button', { name: 'Keep files' }).click();
	await expect.poll(() => sent).toEqual([{ method: 'PATCH', url: '/wanted/we1', body: { monitored: false } }]);
	await page.reload();
	await box.uncheck();
	await dialog.getByText('Delete its files too').click();
	await dialog.getByRole('button', { name: 'Delete files' }).click();
	await expect.poll(() => sent.length).toBe(2);
	expect(sent[1]).toEqual({ method: 'POST', url: '/titles/t-show/unwant', body: { wanted_ids: ['we1'], delete_files: true } });
});

test('a season unticked with files: delete them with it', async ({ page }) => {
	const sent = await openShow(page);
	const box = page.getByRole('checkbox', { name: 'Whole season monitored' }).last();
	await box.uncheck();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Stop getting Season 1?');
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	await expect(box).toBeChecked();
	await box.uncheck();
	await dialog.getByText('Delete its files too').click();
	await dialog.getByRole('button', { name: 'Delete files' }).click();
	await expect.poll(() => sent).toEqual([{ method: 'POST', url: '/titles/t-show/unwant', body: { wanted_ids: ['we1', 'we2'], delete_files: true } }]);
});


// ---- a song's ⋯, an episode's, a season's --------------------------------------------------

test("a song's Choose a release: the album's releases, just the song taken", async ({ page }) => {
	await openAlbum(page, [1]);
	const release = {
		release_id: 'r1',
		candidate: { title: 'Radiohead - OK Computer [FLAC]', source_id: 'i1', source_name: 'One', priority: 25, size: 4e8, seeders: 40, protocol: 'torrent', categories: [], indexer_flags: [] },
		parsed: {}, quality: 'FLAC', tier: 'FLAC', format_score: 0, matched_formats: [], cutoff_met: true, episodes: [], season_pack: false, rejections: [], accepted: true
	};
	const asked: string[] = [];
	await page.route('**/api/v1/releases?**', (r) => (asked.push(new URL(r.request().url()).search), r.fulfill({ json: { wanted_item_id: 'w-ok', title_id: 't-band', season: null, indexers_searched: 1, releases: [release], picks: ['r1'], failures: [] } })));
	const grabs: unknown[] = [];
	await page.route('**/api/v1/grabs', (r) => (grabs.push(r.request().postDataJSON()), r.fulfill({ status: 201, json: { id: 'g1', release_title: release.candidate.title, reason: 'manual', wanted_item_ids: ['w-ok'] } })));
	await page.getByRole('button', { name: 'More for Subterranean' }).click();
	await page.getByRole('menuitem', { name: 'Choose a release' }).click();
	const win = page.locator('dialog[open]');
	await expect(win).toContainText('Subterranean (OK Computer)');
	expect(asked[0]).toContain('wanted_item_id=w-ok');
	await win.locator('li', { hasText: 'OK Computer [FLAC]' }).getByRole('button', { name: 'Download' }).click();
	await expect.poll(() => grabs).toEqual([{ release_id: 'r1', wanted_item_ids: ['w-ok'], songs: [rec(3)], allow_rejected: false }]);
});

test("a song's Remove…: as unticking it, asked first", async ({ page }) => {
	const sent = await openAlbum(page, [1, 2]);
	await page.getByRole('button', { name: 'More for Paranoid Android' }).click();
	await page.getByRole('menuitem', { name: 'Remove…' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Stop getting Paranoid Android?');
	await dialog.getByRole('button', { name: 'Remove' }).click();
	await expect.poll(() => sent).toEqual([{ method: 'PUT', url: '/titles/t-band/albums/ok/songs', body: { songs: [{ recording: rec(1), title: 'Airbag' }] } }]);
	// one not wanted: nothing to remove
	await page.getByRole('button', { name: 'More for Subterranean' }).click();
	await expect(page.getByRole('menuitem', { name: 'Remove…' })).toHaveCount(0);
});

test("an episode's and a season's Remove…: keep or delete their files", async ({ page }) => {
	const sent = await openShow(page);
	const rowOf = (code: string) => page.getByRole('checkbox', { name: `${code} monitored` }).locator('xpath=ancestor::tr[1]');
	await rowOf('S01E01').getByRole('button', { name: 'More actions' }).click();
	await page.getByRole('menuitem', { name: 'Remove…' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Stop getting S01E01?');
	await dialog.getByText('Delete its files too').click();
	await dialog.getByRole('button', { name: 'Delete files' }).click();
	await expect.poll(() => sent).toEqual([{ method: 'POST', url: '/titles/t-show/unwant', body: { wanted_ids: ['we1'], delete_files: true } }]);
	await page.reload();
	await page.locator('tr.season-head').getByRole('button', { name: 'More actions' }).click();
	await page.getByRole('menuitem', { name: 'Remove…' }).click();
	await expect(dialog).toContainText('Stop getting Season 1?');
	await dialog.getByRole('button', { name: 'Keep files' }).click();
	await expect.poll(() => sent.length).toBe(2);
	expect(sent[1]).toEqual({ method: 'PATCH', url: '/titles/t-show/seasons/1', body: { monitored: false } });
});

test("an unticked episode's ⋯ opens over the rows after it", async ({ page }) => {
	await serve(page, {
		...common('t-show'),
		'titles/t-show': show,
		'titles/t-show/episodes': [{ number: 1, monitored: true, episodes: [ep(1, false, 'missing'), ep(2, false, 'missing'), ep(3, true, 'missing')] }],
		'titles/t-show/files': [],
		'discovery/related': { items: [], name: '' }
	});
	await page.goto('/title/t-show');
	await page.getByRole('checkbox', { name: 'S01E01 monitored' }).locator('xpath=ancestor::tr[1]').getByRole('button', { name: 'More actions' }).click();
	await page.getByRole('menuitem', { name: 'Choose a release' }).click({ trial: true, timeout: 3000 });
});

// ---- each wanted song's own state; Change background ----------------------------------------

test("each wanted song not here yet shows it's looked for; one you have, ✓; unticked, nothing", async ({ page }) => {
	await serve(page, {
		...common('t-band'),
		'titles/t-band': artist,
		'titles/t-band/albums': [{ ...album([1, 2]), wanted: wanted('w-ok', 't-band', 'missing', true) }],
		'titles/t-band/files': [file('f1', 'w-ok', { track_id: 'tr1' })]
	});
	await page.goto('/title/t-band');
	await page.getByRole('button', { name: /OK Computer/ }).first().click();
	const row = (name: string) => page.locator('table.tracks tr', { hasText: name });
	await expect(row('Airbag').getByRole('img', { name: 'Have it' })).toBeVisible();
	await expect(row('Paranoid Android').getByRole('img', { name: 'Looking for it' })).toBeVisible();
	await expect(row('Subterranean').getByRole('img')).toHaveCount(0);
});

test('Change background: under Change picture; its wide pictures to choose from, the chosen one behind the header', async ({ page }) => {
	const wide = 'https://assets.fanart.tv/fanart/music/x/artistbackground/radiohead.jpg';
	await serve(page, {
		...common('t-band'),
		'titles/t-band': artist,
		'titles/t-band/albums': [album(null)],
		'titles/t-band/files': [],
		'titles/t-band/backgrounds': { automatic: null, chosen: false, current: null, options: [{ url: wide, label: 'fanart.tv' }] }
	});
	const sent: Sent[] = [];
	await page.route(/\/api\/v1\/titles\/t-band\/background$/, (r) => {
		sent.push({ method: r.request().method(), url: '', body: r.request().postDataJSON() });
		return r.fulfill({ json: { ...artist, background_url: wide, background_copy: '/api/v1/titles/t-band/background?v=1' } });
	});
	await page.goto('/title/t-band');
	await page.locator('summary[aria-label="More actions"]').first().click();
	await expect(page.getByRole('menuitem').first()).toBeVisible(); // (open before it's read)
	const items = await page.getByRole('menuitem').allTextContents();
	expect(items.indexOf('Change background')).toBe(items.indexOf('Change picture') + 1);
	await page.getByRole('menuitem', { name: 'Change background' }).click();
	const dialog = page.getByRole('dialog', { name: 'Background for Radiohead' });
	await dialog.getByRole('button', { name: 'fanart.tv' }).click();
	await expect.poll(() => sent).toEqual([{ method: 'PUT', url: '', body: { url: wide } }]);
	await expect(page.locator('.head.backdrop')).toHaveAttribute('style', /titles\/t-band\/background\?v=1.*radiohead\.jpg/);
});
