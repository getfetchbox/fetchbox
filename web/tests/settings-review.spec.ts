// Settings that say what they do: Look for upgrades off greys out upgrading for a better
// score; Search automatically off hides how often it searches; season packs as a percent;
// Your country (Explore's services and cinemas); a watchlist's choice from before Quality &
// rules shown, with the way to let it go.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';
import CONFIG from './fixtures/config.json' with { type: 'json' };
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

type Cfg = typeof CONFIG;
const tweak = (fn: (c: Cfg['config']) => void): Cfg => {
	const c = structuredClone(CONFIG);
	fn(c.config);
	return c;
};

async function open(page: Page, path: string, config: Cfg = CONFIG, more: Record<string, unknown> = {}) {
	const saved: Record<string, Record<string, unknown>>[] = [];
	await serve(page, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages', 'qualities', 'quality-kinds', 'download-rules/preview', 'quality-profiles'].map((k) => [k, []])),
		'system/config': config,
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
		titles: { items: [], total: 0 },
		'release-scoring/movie': { presets: [{ id: 'p1', name: 'HD Bluray + WEB', standard: true, description: '', min_score: 0, until_score: 10000 }], groups: [], formats: [] },
		'release-scoring/movie/resolve': { formats: [], unread: [] },
		'release-scoring/series': { presets: [], groups: [], formats: [] },
		'release-scoring/series/resolve': { formats: [], unread: [] },
		...more
	});
	await page.route('**/api/v1/system/config', (r) => {
		if (r.request().method() !== 'PATCH') return r.fallback();
		saved.push(r.request().postDataJSON());
		return r.fulfill({ json: config });
	});
	const errors: string[] = [];
	page.on('pageerror', (e) => errors.push(e.message));
	await page.goto(path);
	return { saved, errors };
}

const scored = (upgrades: string) =>
	tweak((c) => {
		c.search.upgrades = upgrades;
		(c.rules.movie.scoring as { preset: string }).preset = 'p1';
	});

test('Look for upgrades off: upgrading for a better score is greyed, saying why', async ({ page }) => {
	const { errors } = await open(page, '/settings/rules#movie', scored('off'));
	const box = page.getByLabel('Keep upgrading a file for a better score');
	await expect(box).toBeDisabled();
	await expect(box).not.toBeChecked();
	await expect(page.locator('label', { has: box })).toHaveAttribute('title', 'Look for upgrades is off (All types): a file you have stays as it is.');
	await expect(page.getByText("Off: the score only chooses between releases; a file you have isn't replaced for a better score.")).toBeVisible();
	expect(errors).toEqual([]);
});

test('Look for upgrades on: it can be ticked', async ({ page }) => {
	await open(page, '/settings/rules#movie', scored('auto'));
	const box = page.getByLabel('Keep upgrading a file for a better score');
	await expect(box).toBeEnabled();
	await box.check();
	await expect(page.getByText('Up to a score of')).toBeVisible();
});

test("Search automatically off: how often it searches isn't asked", async ({ page }) => {
	await open(page, '/settings/rules');
	const every = page.getByLabel("Search again for what's missing every (hours)");
	await expect(every).toBeVisible();
	await page.getByLabel('Search automatically').uncheck();
	await expect(every).toHaveCount(0);
});

test('season packs: a percent, saved as a share', async ({ page }) => {
	const { saved } = await open(page, '/settings/rules#series');
	const pack = page.getByLabel('A season pack, when at least this much of its season is monitored (%)');
	await expect(pack).toHaveValue('100');
	await pack.fill('80');
	await pack.blur();
	await page.locator('.card', { has: page.getByRole('heading', { name: 'Season packs' }) }).getByRole('button', { name: 'Save' }).click();
	await expect.poll(() => (saved.at(-1)?.search as { season_pack_share?: number })?.season_pack_share).toBe(0.8);
});

test('Your country: named in words, saved for Explore', async ({ page }) => {
	const { saved, errors } = await open(page, '/settings/metadata');
	const country = page.getByLabel('Your country');
	await expect(country).toHaveValue('US');
	await expect(country.locator('option:checked')).toHaveText('United States');
	await country.selectOption('GB');
	await expect.poll(() => saved.at(-1)?.tmdb).toEqual({ region: 'GB' });
	await expect(page.getByText(/streaming services, In cinemas now, Coming soon and On TV this week are for this country/)).toBeVisible();
	expect(errors).toEqual([]);
});

const LIST = { id: 'l1', kind: 'letterboxd', name: 'Our films', url: 'https://letterboxd.com/x/list/y/', enabled: true, last_count: 3, last_error: null, last_sync_at: null };

test("a watchlist's choice from before Quality & rules: shown, and let go", async ({ page }) => {
	const old = tweak((c) => {
		c.watchlist.movie_profile_id = 'p-old';
		c.watchlist.series_mode = 'future';
	});
	const { saved, errors } = await open(page, '/settings/media-servers', old, {
		'watchlist/lists': [LIST],
		'quality-profiles': [{ id: 'p-old', name: '720p', kind: 'movie', media: 'video' }]
	});
	const note = page.getByText(/Watchlisted titles still use a choice made before Quality & rules/);
	await expect(note).toContainText('Movies: 720p');
	await expect(note).toContainText('Episodes:');
	await page.getByRole('button', { name: 'Use Quality & rules instead' }).click();
	await expect.poll(() => saved.at(-1)?.watchlist).toEqual({ movie_profile_id: null, series_profile_id: null, series_mode: 'all' });
	await expect(note).toHaveCount(0);
	expect(errors).toEqual([]);
});

test('no older choice: nothing extra to read', async ({ page }) => {
	await open(page, '/settings/media-servers', CONFIG, { 'watchlist/lists': [LIST] });
	await expect(page.getByText('Watchlisted titles get the defaults in')).toBeVisible();
	await expect(page.getByText(/still use a choice made before/)).toHaveCount(0);
});
