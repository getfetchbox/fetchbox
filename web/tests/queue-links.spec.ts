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
	const showDone = page.getByRole('button', { name: /finished|done|seeding/i }).first();
	if (await showDone.isVisible()) await showDone.click();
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
