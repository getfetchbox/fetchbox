// The Queue: a download's name opens its title's page in the library (one with no title,
// an Other download, is just its name). The tick box beside it still selects it, and a
// click on the name opens the title without ticking it.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const dl = (id: string, name: string, status: string, title_id: string | null, extra: Record<string, unknown> = {}) => ({
	id,
	name,
	status,
	title_id,
	client_id: 'c1',
	grab_id: `g-${id}`,
	info_hash: id,
	live: true,
	media_kind: 'movie',
	in_library: title_id !== null,
	progress: status === 'downloading' ? 0.4 : 1,
	queue_priority: 0,
	ratio: 0,
	size: 1_000_000_000,
	save_path: null,
	seed_seconds: 0,
	seeded_at: null,
	stalls: 0,
	started_at: '2026-12-22T10:00:00Z',
	created_at: '2026-12-22T10:00:00Z',
	completed_at: status === 'downloading' ? null : '2026-12-22T11:00:00Z',
	removed_at: null,
	error: null,
	...extra
});

const DOWNLOADS = [
	dl('d1', 'Dune.2021.1080p.WEB', 'downloading', 't-dune'),
	dl('d2', 'Some.Other.File', 'downloading', null),
	dl('d3', 'Arrival.2016.1080p.BluRay', 'seeding', 't-arrival')
];

test("a download's name opens its title; the tick box still selects", async ({ page }) => {
	await serve(page, {
		downloads: DOWNLOADS,
		imports: [],
		'download-clients': [{ id: 'c1', kind: 'builtin', name: 'Built-in', policy: { seed: true } }]
	});
	await page.goto('/queue');
	const dune = page.getByRole('link', { name: 'Dune.2021.1080p.WEB' });
	await expect(dune).toHaveAttribute('href', '/title/t-dune');
	// an Other download (no title): just its name, no link
	await expect(page.getByText('Some.Other.File')).toBeVisible();
	await expect(page.getByRole('link', { name: 'Some.Other.File' })).toHaveCount(0);

	// the tick box: selects and unselects, as before
	const box = page.getByRole('checkbox', { name: /Dune\.2021/ });
	await box.check();
	await expect(box).toBeChecked();
	await expect(page.getByText('1 selected')).toBeVisible();
	await box.uncheck();
	await expect(box).not.toBeChecked();
	// select all, then clear: every box with it
	await page.getByRole('checkbox', { name: /Select all/ }).check();
	await expect(page.getByRole('checkbox', { name: /Some\.Other/ })).toBeChecked();
	await expect(box).toBeChecked();
	await page.getByRole('button', { name: 'Clear' }).click();
	await expect(box).not.toBeChecked();

	// finished ones too (shown on asking)
	await page.getByRole('button', { name: /Finished \(/ }).click();
	await expect(page.getByRole('link', { name: 'Arrival.2016.1080p.BluRay' })).toHaveAttribute('href', '/title/t-arrival');

	// a click on the name never ticks its box (a new tab's click: the page stays to look)
	const popup = page.context().waitForEvent('page');
	await dune.click({ modifiers: ['ControlOrMeta'] });
	await (await popup).close();
	await expect(box).not.toBeChecked();
	await expect(page.getByText('1 selected')).toHaveCount(0);
	// and a plain click: the title's page
	await dune.click();
	await expect(page).toHaveURL(/\/title\/t-dune$/);
	await page.goBack();
	await expect(page.getByRole('checkbox', { name: /Dune\.2021/ })).not.toBeChecked();
});

test('Finished: the newest first', async ({ page }) => {
	await serve(page, {
		downloads: [
			dl('o1', 'Older.Film', 'seeding', 't-1', { completed_at: '2026-12-20T09:00:00Z' }),
			dl('n1', 'Newest.Film', 'completed', 't-2', { completed_at: '2026-12-22T09:00:00.250Z' }),
			dl('f1', 'Failed.Film', 'failed', null, { completed_at: null, started_at: '2026-12-21T09:00:00Z' }),
			dl('s1', 'Same.Second.Earlier', 'completed', 't-3', { completed_at: '2026-12-22T09:00:00Z' })
		],
		imports: [],
		'download-clients': [{ id: 'c1', kind: 'builtin', name: 'Built-in', policy: { seed: true } }]
	});
	await page.goto('/queue');
	await page.getByRole('button', { name: /Finished \(/ }).click();
	const names = page.locator('tbody td.name');
	await expect(names.first()).toBeVisible();
	const order = (await names.allInnerTexts()).map((t) => t.split('\n')[0].replace('Not in your library', '').trim());
	expect(order).toEqual(['Newest.Film', 'Same.Second.Earlier', 'Failed.Film', 'Older.Film']);
});

test('a phone: each finished download a card, its name across the width, never wider than the screen', async ({ page }) => {
	const long = 'Ray Gunn (2026) [1080p] [WEBRip] [5.1] [YTS.MX] Some.Very.Long.Release.Name.Without.Spaces.x265';
	await serve(page, {
		downloads: [
			dl('a1', 'Dune.Part.Two.2024.2160p.UHD.BluRay.x265.10bit.HDR.DTS-HD.MA.7.1', 'downloading', 't-1'),
			dl('f1', long, 'completed', 't-2', { save_path: '/Users/someone/Downloads/Fetchbox/Torrents/Movies/Ray Gunn (2026) [1080p] [WEBRip] [5.1] [YTS.MX]', imported_to: '/Volumes/Media/Movies/Ray Gunn (2026)/Ray Gunn (2026) WEBRip-1080p.mp4', imported_as: 'hardlink', ratio: 0.03 }),
			dl('f2', 'Short', 'failed', null, { completed_at: null, error: 'No space left on device' })
		],
		imports: [],
		'download-clients': [{ id: 'c1', kind: 'builtin', name: 'Built-in', policy: { seed: true } }]
	});
	for (const width of [320, 360]) {
		await page.setViewportSize({ width, height: 800 });
		await page.goto('/queue');
		await page.getByRole('button', { name: /Finished \(/ }).click();
		const row = page.locator('table.finished tbody tr').first();
		const name = row.locator('td.name');
		await expect(name).toBeVisible();
		// the name takes the card's width (not a letter-wide column)
		const [r, n] = [await row.boundingBox(), await name.boundingBox()];
		expect(n!.width).toBeGreaterThan(r!.width * 0.9);
		await expect(page.locator('table.finished thead')).toBeHidden();
		// its name: plainly a link to its title (the link colour: a phone has no hover)
		const link = name.getByRole('link', { name: /Ray Gunn/ });
		await expect(link).toHaveAttribute('href', '/title/t-2');
		const [linkColour, textColour] = await link.evaluate((el) => [getComputedStyle(el).color, getComputedStyle(el.closest('td')!).color]);
		expect(linkColour).not.toBe(textColour);
		await expect(row.locator('td.ratio')).toHaveText('0.03');
		expect(await row.locator('td.ratio').evaluate((el) => getComputedStyle(el, '::before').content)).toContain('Ratio'); // (said before it)
		// never wider than the screen (scrollbars shown, as a phone's page)
		const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
		expect(wide).toBeLessThanOrEqual(0);
		await page.screenshot({ path: `test-results/queue-phone-${width}.png`, fullPage: true });
	}
	// a wide screen: still the table
	await page.setViewportSize({ width: 1280, height: 800 });
	await expect(page.locator('table.finished thead')).toBeVisible();
});

