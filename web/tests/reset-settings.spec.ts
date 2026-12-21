// Settings → Delete all data: "Also reset all settings" sends reset_settings, says what's
// kept (the login, backups, how Fetchbox starts), and that Fetchbox restarts as new.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

test('delete all data, settings too', async ({ page }) => {
	const sent: unknown[] = [];
	await serve(page, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages'].map((k) => [k, []])),
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 }
	});
	await page.route('**/api/v1/system/reset-data', async (r) => {
		sent.push(r.request().postDataJSON());
		await r.fulfill({ json: { backup: 'b1', downloads_stopped: 0, files_deleted: 0, not_stopped: [], not_deleted: [], restarting: true } });
	});
	await page.goto('/settings/backup');
	const zone = page.locator('.zone');
	await expect(zone).toContainText('Kept: everything on this page');
	await zone.getByRole('checkbox', { name: /Also reset all settings/ }).check();
	await expect(zone).toContainText('Kept: your login (you stay signed in), the backups');
	await zone.getByPlaceholder('delete all data').fill('delete all data');
	await zone.getByRole('button', { name: 'Delete all data' }).click();
	const dialog = page.locator('dialog[open]');
	await expect(dialog).toContainText('and reset every setting?');
	await dialog.getByRole('button', { name: 'Delete' }).click();
	await expect(zone).toContainText('Fetchbox is restarting as new');
	expect(sent).toEqual([{ confirm: 'delete all data', delete_files: false, reset_settings: true }]);
});
