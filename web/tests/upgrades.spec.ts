// Look for upgrades: Off / Ask first / Automatically (Settings > Download rules >
// All types), and Ask first's better copies waiting in the Queue: several at once, ticked
// and downloaded or dismissed together; one whose item is downloading right now waits.
// On a computer and a phone (nothing wider than the screen).
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';
import CONFIG from './fixtures/config.json' with { type: 'json' };
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

const offer = (id: string, extra: Record<string, unknown> = {}) => ({
	id,
	title_id: `t-${id}`,
	title_name: 'Dune',
	kind: 'movie',
	items: [`w-${id}`],
	label: null,
	have: 'WEBDL-720p',
	quality: 'WEBDL-1080p',
	release_title: 'Dune.2021.1080p.WEB-DL.DDP5.1.Atmos.H.264-FLUX.A.Really.Long.Release.Name.That.Wraps',
	size: 4_000_000_000,
	indexer: 'One',
	found_at: '2026-12-25T10:00:00Z',
	busy: false,
	...extra
});

const OFFERS = [
	offer('o1'),
	offer('o2', { title_name: 'Fringe', kind: 'series', label: 'S02E01-E23', have: 'HDTV-720p', quality: 'Bluray-1080p', release_title: 'Fringe.S02.1080p.BluRay.x265-UTR' }),
	offer('o3', { title_name: 'Severance', kind: 'series', label: 'S01E04', busy: true, release_title: 'Severance.S01E04.2160p.WEB' })
];

type Sent = { path: string; body: unknown };

async function open(page: Page, offers = OFFERS): Promise<Sent[]> {
	const sent: Sent[] = [];
	page.on('request', (r) => {
		const u = new URL(r.url());
		if (r.method() === 'POST' && u.pathname.startsWith('/api/v1/')) sent.push({ path: u.pathname.slice(8), body: r.postDataJSON() });
	});
	await serve(page, {
		upgrades: offers,
		'upgrades/confirm': { grabbed: ['g1', 'g2'], failed: [] },
		'upgrades/dismiss': { dismissed: 1 }
	});
	await page.goto('/queue');
	return sent;
}

async function noSideScroll(page: Page) {
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide).toBeLessThanOrEqual(0);
}

for (const width of [1280, 360]) {
	test.describe(`at ${width}px`, () => {
		test.use({ viewport: { width, height: 900 } });

		test('better copies wait in the Queue, several confirmed at once', async ({ page }) => {
			const sent = await open(page);
			const box = page.locator('#upgrades');
			await expect(box.getByRole('heading')).toHaveText('Upgrades to confirm (3)');
			const items = box.locator('li');
			await expect(items).toHaveCount(3);
			await expect(items.nth(0)).toContainText('WEBDL-720p → WEBDL-1080p');
			await expect(items.nth(1)).toContainText('Fringe · S02E01-E23');
			// downloading right now: can't be confirmed yet, and says why
			const busy = items.nth(2).getByRole('button', { name: 'Download' });
			await expect(busy).toBeDisabled();
			await expect(busy).toHaveAttribute('title', /Being downloaded right now/);
			await noSideScroll(page);

			// tick all: Download counts only those that can go now
			await box.getByRole('checkbox', { name: 'Select all' }).check();
			await expect(box.getByText('3 selected')).toBeVisible();
			await box.getByRole('button', { name: 'Download (2)' }).click();
			await expect.poll(() => sent.find((s) => s.path === 'upgrades/confirm')?.body).toEqual({ ids: ['o1', 'o2'] });
			await expect(page.getByText('Downloading 2 upgrades.')).toBeVisible();
			await noSideScroll(page);
		});

		test('one dismissed on its own', async ({ page }) => {
			const sent = await open(page);
			await page.locator('#upgrades li').nth(1).getByRole('button', { name: 'Dismiss' }).click();
			await expect.poll(() => sent.find((s) => s.path === 'upgrades/dismiss')?.body).toEqual({ ids: ['o2'] });
			await expect(page.getByText('Dismissed 1 upgrade.')).toBeVisible();
		});
	});
}

test('nothing waiting: no section', async ({ page }) => {
	await open(page, []);
	await expect(page.locator('#upgrades')).toHaveCount(0);
});

for (const width of [1280, 360]) {
	test(`the setting has three choices, off to begin with (${width}px)`, async ({ page }) => {
		await page.setViewportSize({ width, height: 900 });
		await serve(page, {
			...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages', 'qualities', 'quality-kinds', 'download-rules/preview'].map((k) => [k, []])),
			'system/config': CONFIG,
			'library/naming-options': NAMING,
			'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
			titles: { items: [], total: 0 },
			'release-scoring/movie': { presets: [], groups: [], formats: [] },
			'release-scoring/movie/resolve': { formats: [] }
		});
		const errors: string[] = [];
		page.on('pageerror', (e) => errors.push(e.message));
		await page.goto('/settings/rules');
		await expect(page.getByRole('tab', { name: 'All types' })).toHaveAttribute('aria-selected', 'true');
		const pick = page.locator('label.field', { has: page.locator('span', { hasText: /^Look for upgrades$/ }) }).locator('select');
		await expect(pick).toHaveValue('off');
		await expect(pick.locator('option')).toHaveText(['Off', 'Ask first', 'Automatically']);
		await expect(page.getByLabel('Look for upgrades every (hours)')).toHaveCount(0);
		await pick.selectOption('ask');
		await expect(page.getByLabel('Look for upgrades every (hours)')).toBeVisible();
		await noSideScroll(page);
		expect(errors).toEqual([]);
	});
}
