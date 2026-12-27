// Leftover download files: in the Queue, under "Not linked to anything", only when there's
// something to clean up (nothing about older versions otherwise); no longer in Settings.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

for (const found of [[], [{ path: '/media/Downloads/Fetchbox/Torrents/Movies/Old.Film.2001/sample.mkv', size: 30_000_000 }]]) {
	test(`leftovers: ${found.length ? 'shown with some' : 'not there without any'}`, async ({ page }) => {
		await serve(page, { 'downloads/leftovers': found });
		await page.goto('/queue');
		await expect(page.getByRole('heading', { name: 'Queue' })).toBeVisible();
		const card = page.locator('#unlinked');
		if (!found.length) {
			await expect(card).toHaveCount(0);
		} else {
			// folded to one line: what and how much, Clean up right there; opened, the list
			await expect(card).toContainText('Leftover download files: 1 item, 30.0 MB');
			await expect(card.getByRole('button', { name: 'Clean up' })).toBeVisible();
			await expect(card).not.toContainText('sample.mkv');
			await card.getByRole('button', { name: /Not linked to anything/ }).click();
			await expect(card).toContainText('sample.mkv');
			await expect(card).not.toContainText('older versions');
		}
		await expect(page.getByText(/older versions/i)).toHaveCount(0);
	});
}

test('Settings → Downloads keeps the download folder, with no leftovers card', async ({ page }) => {
	await serve(page, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages'].map((k) => [k, []])),
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
		'downloads/folder': { path: '/media/Downloads/Fetchbox/Torrents', default: '/media/Downloads/Fetchbox/Torrents', free: 1e11, custom: false, separate_drives: false },
		'downloads/leftovers': [{ path: '/media/x/sample.mkv', size: 1 }]
	});
	await page.goto('/settings/downloads');
	await expect(page.getByRole('heading', { name: 'Download folder' })).toBeVisible();
	await expect(page.getByText('Leftover download files')).toHaveCount(0);
});
