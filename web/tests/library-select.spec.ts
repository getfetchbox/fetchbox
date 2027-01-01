// The Library's Select: tick titles (each poster its own button), then Remove… asks keep or
// delete their files, and one job removes them, followed here; Remove… only once something's
// ticked; Cancel leaves it as it was.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const NAMES = ['Dune', 'Arrival', 'Severance'];
const TITLES = NAMES.map((name, i) => ({
	id: `t${i}`, kind: i === 2 ? 'series' : 'movie', tmdb_id: null, name, year: 2020 + i, poster_url: null,
	wanted: [{ state: 'acquired', monitored: true, asked_only: false }],
	episodes: i === 2 ? { episodes: 2, monitored: 2, acquired: 2, missing: 0, asked_only: 0 } : null,
	albums: null, items: null, available_from: null, added_at: `2026-12-2${i}T00:00:00Z`
}));

async function library(page: Page) {
	const files: Record<string, unknown> = {};
	for (const t of TITLES) files[`titles/${t.id}/files`] = [{ id: `f-${t.id}`, size: 2_000_000_000, destination_id: 'd1', relative_path: 'x.mkv', wanted_item_ids: [] }];
	await serve(page, { titles: { items: TITLES, next_cursor: null }, requests: [], 'keep/leaving': [], calendar: [], ...files, 'jobs/j1': { id: 'j1', status: 'succeeded', progress: 1, result: { removed: 2, failed: [] } } });
	const sent: unknown[] = [];
	await page.route('**/api/v1/titles/remove', (r) => (sent.push(r.request().postDataJSON()), r.fulfill({ status: 202, json: { job_id: 'j1' } })));
	await page.goto('/');
	return sent;
}
const bar = (page: Page) => page.getByRole('toolbar', { name: 'Selected titles' });

test('ticked titles removed with their files: one job, the posters gone after', async ({ page }) => {
	const sent = await library(page);
	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await expect(bar(page)).toContainText('0 selected');
	await expect(bar(page).getByRole('button', { name: 'Remove…' })).toHaveCount(0); // (nothing ticked: no button)
	await page.getByRole('button', { name: 'Select Dune', exact: true }).click();
	await page.getByRole('button', { name: 'Select Severance', exact: true }).click();
	await expect(page.getByRole('button', { name: 'Select Dune', exact: true })).toHaveAttribute('aria-pressed', 'true');
	await expect(bar(page)).toContainText('2 selected');
	await bar(page).getByRole('button', { name: 'Remove…' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Remove 2 titles from Fetchbox?');
	await expect(dialog).toContainText('Their 2 files (4.0 GB)');
	await dialog.getByText('Delete files too').click();
	await dialog.getByRole('button', { name: 'Remove and delete files' }).click();
	await expect.poll(() => sent).toEqual([{ ids: ['t0', 't2'], delete_files: true }]);
	await expect(page.locator('a.card-poster[href="/title/t0"]')).toHaveCount(0);
	await expect(page.locator('a.card-poster[href="/title/t2"]')).toHaveCount(0);
	await expect(page.locator('a.card-poster[href="/title/t1"]')).toHaveCount(1);
	await expect(bar(page)).toHaveCount(0); // (done: back to the Library as it was)
});

test('Select all, then Cancel: nothing removed, the Library as it was', async ({ page }) => {
	const sent = await library(page);
	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await bar(page).getByRole('button', { name: 'Select all 3' }).click();
	await expect(bar(page)).toContainText('3 selected');
	await page.getByRole('button', { name: 'Cancel', exact: true }).click();
	await expect(bar(page)).toHaveCount(0);
	await expect(page.locator('a.card-poster')).toHaveCount(3);
	expect(sent).toEqual([]);
});

test('selecting with the keys: the arrows go tick to tick, Space and Enter tick, Esc is Cancel', async ({ page }) => {
	await library(page);
	await page.getByRole('button', { name: 'Select', exact: true }).click();
	const tick = (name: string) => page.getByRole('button', { name: `Select ${name}`, exact: true });
	await tick('Dune').focus();
	await page.keyboard.press(' ');
	await expect(tick('Dune')).toHaveAttribute('aria-pressed', 'true');
	await page.keyboard.press('ArrowLeft'); // (newest first: Severance, Arrival, Dune)
	await expect(tick('Arrival')).toBeFocused(); // (the tick, not the poster's link)
	await page.keyboard.press('Enter');
	await expect(tick('Arrival')).toHaveAttribute('aria-pressed', 'true');
	await expect(page).toHaveURL(/\/$/); // (nothing opened)
	await expect(bar(page)).toContainText('2 selected');
	await page.keyboard.press('Escape');
	await expect(bar(page)).toHaveCount(0);
	await expect(page.locator('a.card-poster')).toHaveCount(3);
});

test('a long library: some posters at first, more as you scroll to the end; Select all takes every one', async ({ page }) => {
	const many = Array.from({ length: 130 }, (_, i) => ({ ...TITLES[0], id: `m${i}`, name: `Film ${String(i).padStart(3, '0')}`, added_at: '2026-12-01T00:00:00Z' }));
	await serve(page, { titles: { items: many, next_cursor: null }, requests: [], 'keep/leaving': [], calendar: [] });
	await page.goto('/');
	await page.getByRole('combobox', { name: 'Show' }).selectOption('acquired'); // (no shelves: just the grid)
	const posters = page.locator('[data-poster-grid] .poster-box');
	await expect(posters).toHaveCount(60);
	await posters.last().scrollIntoViewIfNeeded();
	await expect(posters).toHaveCount(120);
	await posters.last().scrollIntoViewIfNeeded();
	await expect(posters).toHaveCount(130);
	await page.getByRole('button', { name: 'Select', exact: true }).click();
	await bar(page).getByRole('button', { name: 'Select all 130' }).click();
	await expect(bar(page)).toContainText('130 selected');
});
