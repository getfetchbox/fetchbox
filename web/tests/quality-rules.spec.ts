// Settings > Quality & rules: All types first (what applies to every type, saying so), then
// a tab per type, each saying its settings are for it only, with the way to All types.
// Release Pick Priority (with the preferred protocol) is one list, under All types; season
// packs are TV's; a type's Never says it's that type's. On a computer and a phone.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';
import CONFIG from './fixtures/config.json' with { type: 'json' };
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

async function open(page: Page, path = '/settings/rules') {
	const saved: unknown[] = [];
	await serve(page, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages', 'qualities', 'quality-kinds', 'download-rules/preview'].map((k) => [k, []])),
		'system/config': CONFIG,
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
		titles: { items: [], total: 0 },
		'release-scoring/movie': { presets: [], groups: [], formats: [] },
		'release-scoring/movie/resolve': { formats: [] },
		'release-scoring/series': { presets: [], groups: [], formats: [] },
		'release-scoring/series/resolve': { formats: [] }
	});
	await page.route('**/api/v1/system/config', (r) => {
		if (r.request().method() !== 'PATCH') return r.fallback();
		saved.push(r.request().postDataJSON());
		return r.fulfill({ json: CONFIG });
	});
	const errors: string[] = [];
	page.on('pageerror', (e) => errors.push(e.message));
	await page.goto(path);
	return { saved, errors };
}

const heading = (page: Page, name: string | RegExp) => page.getByRole('heading', { name, level: 3 });

async function noSideScroll(page: Page) {
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide).toBeLessThanOrEqual(0);
}

for (const width of [1280, 360]) {
	test.describe(`at ${width}px`, () => {
		test.use({ viewport: { width, height: 900 } });

		test('All types comes first and says it covers every type', async ({ page }) => {
			const { saved, errors } = await open(page);
			await expect(page.getByRole('tab')).toHaveText(['All types', 'Movies', 'TV', 'Music']);
			await expect(page.getByRole('tab', { name: 'All types' })).toHaveAttribute('aria-selected', 'true');
			await expect(page.getByText('These settings apply to movies, TV, music and every other type.')).toBeVisible();
			await expect(heading(page, 'Never (every type)')).toBeVisible();
			await expect(heading(page, 'Release Pick Priority')).toBeVisible();
			// the preferred protocol is a tie-break: with the others, not under Searching
			const pick = page.locator('.card', { has: heading(page, 'Release Pick Priority') });
			await expect(pick.getByText('Between equally good releases, prefer')).toBeVisible();
			const searching = page.locator('.card', { has: heading(page, 'Searching') });
			await expect(searching.getByText('Between equally good releases')).toHaveCount(0);
			await expect(searching.getByText(/A season pack/)).toHaveCount(0);
			// moving a line saves one list for every type
			await pick.getByRole('button', { name: 'Move Higher quality down' }).click();
			await pick.getByRole('button', { name: 'Save' }).click();
			await expect.poll(() => (saved[0] as { rules?: { choose_by?: string[] } })?.rules?.choose_by).toEqual(['prefer', 'kind', 'seeders', 'indexer', 'size']);
			await noSideScroll(page);
			expect(errors).toEqual([]);
		});

		test("a type's tab says it's for that type only, with the way to All types", async ({ page }) => {
			const { errors } = await open(page);
			await page.getByRole('tab', { name: 'Movies' }).click();
			await expect(page.getByText('These settings are for Movies only.')).toBeVisible();
			await expect(heading(page, 'Release Pick Priority')).toHaveCount(0);
			await expect(page.getByText('Never (Movies only)')).toBeVisible();
			await expect(heading(page, 'Season packs')).toHaveCount(0);
			await noSideScroll(page);

			await page.getByRole('tab', { name: 'TV' }).click();
			await expect(page.getByText('These settings are for TV only.')).toBeVisible();
			await expect(heading(page, 'Season packs')).toBeVisible();
			await expect(page.getByLabel('A season pack, when at least this much of its season is monitored (%)')).toHaveValue('100');
			await noSideScroll(page);

			await page.getByRole('button', { name: 'Settings for every type are under All types.' }).click();
			await expect(page.getByRole('tab', { name: 'All types' })).toHaveAttribute('aria-selected', 'true');
			expect(errors).toEqual([]);
		});
	});
}

test("a link to a type's tab opens it (Find a setting)", async ({ page }) => {
	await open(page, '/settings/rules#series');
	await expect(page.getByRole('tab', { name: 'TV' })).toHaveAttribute('aria-selected', 'true');
	await expect(heading(page, 'Season packs')).toBeVisible();
});
