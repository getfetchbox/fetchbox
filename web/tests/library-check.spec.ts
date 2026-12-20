// Settings → Library → Check library: each kind of finding is one line with its count,
// opened to see its files. Missing from disk (the one to act on) starts open; duplicates
// and files Fetchbox doesn't know (often hundreds) start closed.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

const unknown = Array.from({ length: 214 }, (_, n) => ({ path: `/media/Movies/Film ${n} (2001)/Film ${n}.mkv`, folder: '/media/Movies', relative: `Film ${n} (2001)/Film ${n}.mkv` }));

test('the check\'s findings: a line each with its count; missing open, the rest closed', async ({ page }) => {
	await serve(page, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages'].map((k) => [k, []])),
		'library/naming-options': NAMING,
		'library/check/latest': {
			checked_at: '2026-12-20T09:12:00Z', files: 4210, not_checked: 0,
			missing: [
				{ file_id: 'f1', path: '/media/Movies/The Matrix (1999)/The Matrix.mkv', title: 'The Matrix', title_id: 't1' },
				{ file_id: 'f2', path: '/media/Movies/Dune (2021)/Dune.mkv', title: 'Dune', title_id: 't2' }
			],
			duplicates: [[{ file_id: 'd1', path: '/media/Movies/Up (2009)/Up.mkv', title: 'Up', size: 2e9 }, { file_id: 'd2', path: '/media/Movies/Up (2009)/Up (1).mkv', title: 'Up', size: 2e9 }]],
			unknown, unknown_count: 214
		}
	});
	await page.goto('/settings/library');
	const card = page.locator('#check');
	const section = (name: RegExp) => card.locator('details.block').filter({ has: page.locator('summary', { hasText: name }) });
	await expect(section(/Missing/)).toHaveAttribute('open', '');
	await expect(card.getByRole('button', { name: 'Search again' }).first()).toBeVisible();
	await expect(section(/Duplicate/)).not.toHaveAttribute('open', '');
	await expect(section(/Not in Fetchbox/)).not.toHaveAttribute('open', '');
	await expect(section(/Not in Fetchbox/).locator('summary')).toContainText('214');
	await expect(card.getByText('/media/Movies/Film 0 (2001)/Film 0.mkv')).toBeHidden();
	await card.scrollIntoViewIfNeeded();
	await card.screenshot({ path: process.env.SHOT ?? 'test-results/library-check.png' });
	await section(/Not in Fetchbox/).locator('summary').click();
	await expect(card.getByText('/media/Movies/Film 0 (2001)/Film 0.mkv')).toBeVisible();
});
