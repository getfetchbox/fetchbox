// The Queue: what the built-in downloader is really doing with each finished download
// (sharing, paused, gone, files left behind), each row's ⋯ menu, ticking finished ones to
// stop or delete at once, a download's files, and what no download owns. On a computer
// and a phone (nothing wider than the screen, the menu on it).
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const dl = (id: string, name: string, status: string, extra: Record<string, unknown> = {}) => ({
	id,
	name,
	status,
	title_id: `t-${id}`,
	client_id: 'c1',
	grab_id: `g-${id}`,
	info_hash: id,
	live: null,
	media_kind: 'movie',
	in_library: true,
	progress: status === 'downloading' ? 0.4 : 1,
	queue_priority: 0,
	ratio: 0.1,
	size: 8_000_000_000,
	save_path: '/Volumes/Seagate Portabl/Fetchbox/Torrents/TV',
	seed_seconds: 0,
	seeded_at: null,
	stalls: 0,
	started_at: '2026-12-22T10:00:00Z',
	created_at: '2026-12-22T10:00:00Z',
	completed_at: status === 'downloading' ? null : '2026-12-22T11:00:00Z',
	removed_at: null,
	error: null,
	imported_to: status === 'downloading' ? null : '/Volumes/Public/Media/TV/Show (2008)/S02/Show - S02E23 - A Very Long Episode Title Indeed.m4v',
	imported_as: 'copy',
	now: null,
	files_left: false,
	...extra
});

const DOWNLOADS = [
	dl('a1', 'Fringe.2008.S03.1080p.REPACK.WEBRip-DataDiva', 'downloading', { live: { state: 'downloading', download_rate: 1000, upload_rate: 0, seeds: 4, seeds_total: 62, peers: 4, eta_seconds: 100, downloaded: 1, uploaded: 0 } }),
	dl('a2', 'Second.Download.2026.1080p.WEB', 'downloading'),
	dl('s1', 'Fringe S02 S02 (1080p Bluray x265 HEVC AAC 5.1 Joy)[UTR]', 'completed', { now: 'seeding' }),
	dl('p1', 'Paused.Sharing.2026.1080p', 'completed', { now: 'paused' }),
	dl('g1', 'Gone.With.Files.Left.2026.1080p', 'completed', { now: 'gone', seeded_at: '2026-12-22T11:01:00Z', files_left: true }),
	dl('g2', 'Gone.And.Clean.2026.1080p', 'completed', { now: 'gone', seeded_at: '2026-12-22T11:01:00Z' })
];

const UNLINKED = [
	{ client_id: 'c1', info_hash: 'u1', name: 'Stray.Torrent.No.Download.Owns.It.2026.2160p', state: 'seeding', size: 4e9, progress: 1, save_path: '/Volumes/Seagate Portabl/Fetchbox/Torrents/Movies', can_delete_files: true },
	{ client_id: 'c1', info_hash: 'u2', name: 'In.A.Library.Folder', state: 'paused', size: 1e9, progress: 1, save_path: '/Volumes/Public/Media/Movies', can_delete_files: false }
];
const LEFTOVERS = [{ path: '/Volumes/Seagate Portabl/Fetchbox/Torrents/Movies/Old.Film.2001/sample.mkv', size: 30_000_000 }];

type Sent = { method: string; path: string; body: unknown };

async function open(page: Page): Promise<Sent[]> {
	const sent: Sent[] = [];
	page.on('request', (r) => {
		const u = new URL(r.url());
		if (r.method() !== 'GET' && u.pathname.startsWith('/api/v1/')) {
			sent.push({ method: r.method(), path: u.pathname.slice(8) + u.search, body: r.postDataJSON() });
		}
	});
	await serve(page, {
		downloads: DOWNLOADS,
		'download-clients': [{ id: 'c1', kind: 'builtin', name: 'Built-in', policy: { seed: true } }],
		'downloads/unlinked': UNLINKED,
		'downloads/leftovers': LEFTOVERS,
		'downloads/g1/files': [
			{ path: '/Volumes/Seagate Portabl/Fetchbox/Torrents/TV/Gone Folder/Gone.mkv', size: 4_000_000_000, progress: null },
			{ path: '/Volumes/Seagate Portabl/Fetchbox/Torrents/TV/Gone Folder/info.nfo', size: 2_000, progress: null }
		],
		'downloads/g1/delete-files': { freed: 4_000_002_000, failed: [] }
	});
	await page.goto('/queue');
	await page.getByRole('button', { name: /Finished \(/ }).click();
	return sent;
}

const row = (page: Page, name: string) => page.locator('table.finished tr', { hasText: name });

async function menu(page: Page, where: ReturnType<typeof row>) {
	await where.getByRole('button', { name: 'More actions' }).click();
	const m = page.getByRole('menu');
	await expect(m).toBeVisible();
	return m;
}

async function noSideScroll(page: Page) {
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide).toBeLessThanOrEqual(0);
}

for (const width of [1280, 360]) {
	test.describe(`at ${width}px`, () => {
		test.use({ viewport: { width, height: 900 } });

		test('finished downloads say what the downloader is doing, and their menus fit', async ({ page }) => {
			await open(page);
			await expect(row(page, 'Fringe S02').locator('td.status')).toContainText('Downloaded · seeding');
			await expect(row(page, 'Paused.Sharing').locator('td.status')).toContainText('Downloaded · seeding paused');
			const gone = row(page, 'Gone.With.Files');
			await expect(gone.locator('td.status')).toContainText('Downloaded');
			const left = gone.locator('.badge', { hasText: 'Files left' });
			await expect(left).toHaveAttribute('title', /no longer in the downloader/);
			await expect(row(page, 'Gone.And.Clean').locator('.badge', { hasText: 'Files left' })).toHaveCount(0);

			// sharing: pause it, check its files, show them; stop is its own button
			let m = await menu(page, row(page, 'Fringe S02'));
			await expect(m.getByRole('menuitem')).toHaveText(['Pause seeding', 'Check files', 'Show files']);
			const box = await m.boundingBox();
			expect(box && box.x >= 0 && box.x + box.width <= width).toBeTruthy();
			await page.keyboard.press('Escape');
			await expect(row(page, 'Fringe S02').getByRole('button', { name: 'Stop seeding' })).toBeVisible();

			m = await menu(page, row(page, 'Paused.Sharing'));
			await expect(m.getByRole('menuitem')).toHaveText(['Resume seeding', 'Stop seeding', 'Check files', 'Show files']);
			await page.keyboard.press('Escape');

			m = await menu(page, gone);
			await expect(m.getByRole('menuitem')).toHaveText(['Show files', 'Delete download files']);
			await page.keyboard.press('Escape');
			// gone with nothing left: nothing to do but download again (no ⋯ at all)
			await expect(row(page, 'Gone.And.Clean').getByRole('button', { name: 'More actions' })).toHaveCount(0);
			await noSideScroll(page);
		});

		test("a copy left behind: its files shown, then deleted after asking", async ({ page }) => {
			const sent = await open(page);
			const gone = row(page, 'Gone.With.Files');
			await (await menu(page, gone)).getByRole('menuitem', { name: 'Show files' }).click();
			const files = page.locator('dialog.dl-files');
			await expect(files).toBeVisible();
			await expect(files).toContainText('Files of Gone.With.Files.Left.2026.1080p');
			await expect(files).toContainText('2 files');
			await expect(files).toContainText('Gone.mkv');
			const fb = await files.boundingBox();
			expect(fb && fb.x >= 0 && fb.x + fb.width <= width).toBeTruthy();
			await noSideScroll(page);
			await files.getByRole('button', { name: 'Close' }).click();
			await expect(files).toBeHidden();

			await (await menu(page, gone)).getByRole('menuitem', { name: 'Delete download files' }).click();
			const ask = page.locator('dialog[open]');
			await expect(ask).toContainText("Your library's copy isn't touched");
			await ask.getByRole('button', { name: 'Delete download files' }).click();
			await expect(page.getByText('Deleted the download files of Gone.With.Files.Left.2026.1080p')).toBeVisible();
			expect(sent.filter((s) => s.path.startsWith('downloads/'))).toEqual([{ method: 'POST', path: 'downloads/g1/delete-files', body: null }]);
		});

		test('ticked finished downloads are stopped or have their files deleted at once', async ({ page }) => {
			const sent = await open(page);
			// only those with something to do get a box
			await expect(row(page, 'Gone.And.Clean').getByRole('checkbox')).toHaveCount(0);
			for (const n of ['Fringe S02', 'Paused.Sharing', 'Gone.With.Files']) await row(page, n).getByRole('checkbox').check();
			await expect(page.getByText('3 selected')).toBeVisible();
			await page.getByRole('button', { name: 'Stop seeding (2)' }).click();
			const ask = page.locator('dialog[open]');
			await expect(ask).toContainText('Stop seeding 2 downloads?');
			await ask.getByRole('button', { name: 'Stop seeding' }).click();
			await expect.poll(() => sent.map((s) => `${s.method} ${s.path}`)).toEqual([
				'DELETE downloads/s1?delete_data=true&blocklist=false',
				'DELETE downloads/p1?delete_data=true&blocklist=false'
			]);
			await noSideScroll(page);
		});

		test("what no download owns is listed, with what can be done to each", async ({ page }) => {
			const sent = await open(page);
			const box = page.locator('#unlinked');
			await box.getByRole('button', { name: /Not linked to anything/ }).click(); // (folded to one line)
			const stray = box.locator('li', { hasText: 'Stray.Torrent' });
			await expect(stray.getByRole('button')).toHaveText(['Remove, keep files', 'Remove with files']);
			const inLib = box.locator('li', { hasText: 'In.A.Library.Folder' });
			await expect(inLib.getByRole('button')).toHaveText(['Remove, keep files']);
			await expect(inLib).toContainText('In a library folder: its files stay.');
			await expect(box).toContainText('sample.mkv');
			await expect(box.getByRole('button', { name: 'Clean up' })).toBeVisible();
			await noSideScroll(page);

			await stray.getByRole('button', { name: 'Remove with files' }).click();
			const ask = page.locator('dialog[open]');
			await expect(ask).toContainText('and delete its files?');
			await ask.getByRole('button', { name: 'Remove with files' }).click();
			await expect.poll(() => sent).toEqual([
				{ method: 'POST', path: 'downloads/unlinked/remove', body: { client_id: 'c1', info_hash: 'u1', delete_files: true } }
			]);
		});

		test('a download under way: move to top, show files', async ({ page }) => {
			const sent = await open(page);
			const second = page.locator('.item', { hasText: 'Second.Download' });
			const m = await menu(page, second);
			await expect(m.getByRole('menuitem')).toHaveText(['Move to top', 'Show files']);
			await m.getByRole('menuitem', { name: 'Move to top' }).click();
			await expect.poll(() => sent).toEqual([{ method: 'POST', path: 'downloads/reorder', body: { ids: ['a2', 'a1'] } }]);
			// the first one: already on top
			const first = await menu(page, page.locator('.item', { hasText: 'Fringe.2008.S03' }));
			await expect(first.getByRole('menuitem')).toHaveText(['Check files', 'Show files']);
			await noSideScroll(page);
		});
	});
}

test.describe('a download on a phone', () => {
	test.use({ viewport: { width: 360, height: 900 } });
	test("its buttons stay together, and no line of its numbers starts with a dot", async ({ page }) => {
		await open(page);
		const card = page.locator('.card.item', { hasText: 'Fringe.2008.S03' });
		const pause = await card.getByRole('button', { name: 'Pause', exact: true }).boundingBox();
		const more = await card.getByRole('button', { name: 'More actions' }).boundingBox();
		expect(Math.abs(pause!.y - more!.y)).toBeLessThan(4); // (the menu isn't on a line by itself)
		const stats = card.locator('div.row.dots');
		await expect(stats).toContainText('4 of 62 seeds, 4 peers');
		for (const t of await stats.locator('span').allTextContents()) expect(t.trim().startsWith('·')).toBe(false);
	});
});
