// Settings → Downloads: "Leftover download files" is only there when there's something
// to clean up; nothing about older versions otherwise.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

for (const found of [[], [{ path: '/media/Downloads/Fetchbox/Torrents/Movies/Old.Film.2001/sample.mkv', size: 30_000_000 }]]) {
	test(`leftovers card: ${found.length ? 'shown with some' : 'not there without any'}`, async ({ page }) => {
		await serve(page, {
			...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages'].map((k) => [k, []])),
			'library/naming-options': NAMING,
			'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
			'downloads/folder': { path: '/media/Downloads/Fetchbox/Torrents', default: '/media/Downloads/Fetchbox/Torrents', free: 1e11, custom: false, separate_drives: false },
			'downloads/leftovers': found
		});
		await page.goto('/settings/downloads');
		await expect(page.getByRole('heading', { name: 'Download folder' })).toBeVisible();
		const card = page.locator('#leftovers');
		if (!found.length) {
			await expect(card).toHaveCount(0);
		} else {
			await expect(card).toContainText('Leftover download files');
			await expect(card).toContainText('sample.mkv');
			await expect(card).not.toContainText('older versions');
		}
		await expect(page.getByText(/older versions/i)).toHaveCount(0);
	});
}
