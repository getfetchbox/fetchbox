// Activity: Fetchbox's own housekeeping (started, stopping, health back and forth, details it
// read again by itself) is left out of Everything unless asked for; searches, grabs, imports
// and every problem always show; a category picked shows all of it.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

let n = 0;
const entry = (category: string, action: string, message: string, extra: Record<string, unknown> = {}) => ({
	id: `e${++n}`, category, action, actor: 'system', subject_type: null, subject_id: null, outcome: 'success', message, data: {}, created_at: '2026-12-27T00:00:00Z', ...extra
});
const LOG = [
	entry('system', 'started', 'Fetchbox 0.21.74 started'),
	entry('system', 'health_changed', 'Overall health is now warning'),
	entry('title', 'updated', 'Updated Akira (1992)'),
	entry('release', 'grabbed', 'Grabbed Dune.Part.Two.2024.1080p', { actor: 'automatic search' }),
	entry('system', 'stopping', 'Fetchbox is shutting down'),
	entry('source', 'failed', 'Prowlarr failed', { outcome: 'failure' }),
	entry('title', 'updated', 'Updated Portishead (1991)', { actor: 'admin' })
];

test('housekeeping left out of Everything; shown when asked, or with its category', async ({ page }) => {
	await serve(page, {
		activity: (u: URL) => ({ items: u.searchParams.get('filter[category]') === 'system' ? LOG.filter((e) => e.category === 'system') : LOG, next_cursor: null }),
		blocklist: [],
		titles: { items: [], next_cursor: null }
	});
	await page.goto('/activity');
	const lines = page.locator('table.log tr');
	await expect(lines).toHaveCount(3);
	await expect(page.locator('table.log')).toContainText('Grabbed Dune.Part.Two.2024.1080p');
	await expect(page.locator('table.log')).toContainText('Prowlarr failed');
	await expect(page.locator('table.log')).toContainText('Updated Portishead (1991)'); // (a person's change: not housekeeping)
	await page.getByLabel('Show Fetchbox’s housekeeping').check();
	await expect(lines).toHaveCount(7);
	await page.getByLabel('Show Fetchbox’s housekeeping').uncheck();
	await page.getByLabel('What').selectOption('system');
	await expect(lines).toHaveCount(3);
	await expect(page.getByLabel('Show Fetchbox’s housekeeping')).toHaveCount(0);
});
