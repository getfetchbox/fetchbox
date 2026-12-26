// A title that isn't there (removed here, or in another tab): its page says so plainly, with
// the way back to the Library, never the server's "title '…' does not exist", and stops
// asking for it. Removing one from its page doesn't ask for it again on the way out.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const film = {
	id: 't-1', kind: 'movie', tmdb_id: 1, imdb_id: null, tvdb_id: null, name: 'Big Film', sort_name: 'big film', year: 2020, status: 'Released',
	profile_id: 'p1', destination_id: null, monitor_mode: 'all', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null,
	wanted: [{ id: 'w1', title_id: 't-1', state: 'missing', monitored: true, next_search_at: null, last_search_at: null, etag: '"1"' }],
	about: {}, any_size: false, byline: '', facts: [], genres: [], overview: 'A big film.', minimum_availability: 'released', available_from: '2020-01-01', theatrical_date: '2020-01-01', physical_date: null,
	digital_date: '2020-01-01', episodes: null, albums: null, items: null, meta: {}, etag: '"1"'
};
const NOT_THERE = { type: 'about:blank', title: 'Not Found', status: 404, detail: "title 't-1' does not exist" };

async function open(page: Page, there: { now: boolean }): Promise<string[]> {
	const asked: string[] = [];
	await serve(page, {
		titles: { items: [], next_cursor: null },
		'titles/t-1/versions': { items: [], versions: [] },
		'titles/t-1/pictures': { automatic: null, chosen: false, current: null, options: [] },
		'titles/t-1/folder': { library_folder_id: 'd1', library_folder_name: 'Movies', library_folder_path: '/m', own: false, path: '/m/Big Film (2020)', remembered: false },
		calendar: [],
		'plugins/panels': [],
		'plugins/actions': [],
		'discovery/related': { name: '', items: [] },
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'Bluray 1080p', qualities: ['Bluray-1080p'] }], cutoff: 'Bluray 1080p' }]
	});
	await page.route(/\/api\/v1\/titles\/t-1(\/files|\/history)?(\?.*)?$/, (r) => {
		const u = new URL(r.request().url());
		if (r.request().method() === 'DELETE') {
			there.now = false;
			return r.fulfill({ status: 204, body: '' });
		}
		asked.push(u.pathname);
		if (!there.now) return r.fulfill({ status: 404, contentType: 'application/problem+json', body: JSON.stringify(NOT_THERE) });
		const path = u.pathname.slice('/api/v1/'.length);
		return r.fulfill({ json: path === 'titles/t-1' ? film : path.endsWith('files') ? [] : { items: [], next_cursor: null } });
	});
	return asked;
}

const GONE = "This title isn't in your library: it was removed.";

test("a title that isn't there: said plainly, not asked for again", async ({ page }) => {
	const asked = await open(page, { now: false });
	await page.goto('/title/t-1');
	await expect(page.getByText(GONE)).toBeVisible();
	await expect(page.getByRole('link', { name: 'Back to the Library' })).toHaveAttribute('href', '/');
	await expect(page.getByText('does not exist')).toHaveCount(0);
	const n = asked.length;
	await page.waitForTimeout(6000); // (past the 5-second refresh)
	expect(asked.length).toBe(n);
});

test('removed in another tab: the open page says so at its next refresh', async ({ page }) => {
	const there = { now: true };
	await open(page, there);
	await page.goto('/title/t-1');
	await expect(page.getByRole('heading', { name: /Big Film/ })).toBeVisible();
	there.now = false;
	await expect(page.getByText(GONE)).toBeVisible({ timeout: 8000 });
	await expect(page.getByText('does not exist')).toHaveCount(0);
});

test('removed from its page: leaves without asking for it again, no error', async ({ page }) => {
	const there = { now: true };
	const asked = await open(page, there);
	await page.goto('/title/t-1');
	await expect(page.getByRole('heading', { name: /Big Film/ })).toBeVisible();
	await page.locator('summary[aria-label="More actions"]').first().click();
	await page.getByRole('menuitem', { name: /^Remove/ }).click();
	const n = asked.length;
	await page.locator('dialog[open]').getByRole('button', { name: 'Remove' }).click();
	await expect(page).toHaveURL(/\/$/);
	expect(asked.length).toBe(n);
	await expect(page.getByText('does not exist')).toHaveCount(0);
});
