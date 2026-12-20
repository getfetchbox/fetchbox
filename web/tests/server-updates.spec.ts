// Somebody updates Fetchbox while others have it open: every open page says so, then
// reloads by itself once it's back; a page that missed the restart loads fully on its
// next click; and Settings asks before an update interrupts somebody else.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

type Server = { up: boolean; boot: string; version: string; updating_to: string | null };

async function open(page: Page, s: Server, api: Record<string, unknown> = {}) {
	await page.clock.install();
	await serve(page, {
		calendar: [],
		titles: { items: [], next_cursor: null },
		...api
	});
	// (the server's state: changed by the test; down = the request fails, as a stopped server's)
	await page.route('**/api/v1/system/state', (r) =>
		s.up ? r.fulfill({ json: { version: s.version, boot: s.boot, updating_to: s.updating_to, restarting: false } }) : r.abort('connectionrefused')
	);
	const first = checked(page);
	await page.goto('/');
	await first;
	await page.evaluate(() => ((window as unknown as { loadedOnce: boolean }).loadedOnce = true));
}
// the page's next check of the server, answered or failed (then a moment to act on it)
function checked(page: Page): Promise<void> {
	const mine = (r: { url(): string }) => r.url().includes('/system/state');
	return Promise.race([
		page.waitForEvent('requestfinished', { predicate: mine }),
		page.waitForEvent('requestfailed', { predicate: mine })
	]).then(() => page.waitForTimeout(50));
}
async function after(page: Page, ms: number) {
	const next = checked(page);
	await page.clock.fastForward(ms);
	await next;
}
const sameLoad = (page: Page) => page.evaluate(() => !!(window as unknown as { loadedOnce?: boolean }).loadedOnce);
const banner = (page: Page) => page.locator('.server-says');

test('an update: every open page says so, says it\'s away while it restarts, and reloads once it\'s back', async ({ page }) => {
	const s: Server = { up: true, boot: 'b1', version: '0.21.25', updating_to: null };
	await open(page, s);
	await expect(banner(page)).toHaveCount(0);
	s.updating_to = '0.21.26';
	await after(page, 10_000);
	await expect(banner(page)).toHaveText('Fetchbox is updating to 0.21.26: back in a moment. This page reloads by itself.');
	expect(await sameLoad(page)).toBe(true);
	// stopped: one missed check is a hiccup, two say it's away
	s.up = false;
	await after(page, 3_000);
	await after(page, 3_000);
	await expect(banner(page)).toHaveText('Fetchbox is updating to 0.21.26: back in a moment. This page reloads by itself.');
	// back, the new version: the page reloads by itself
	Object.assign(s, { up: true, boot: 'b2', version: '0.21.26', updating_to: null });
	await after(page, 3_000);
	await expect.poll(() => sameLoad(page)).toBe(false);
	await expect(banner(page)).toHaveCount(0);
});

test('not answering (a restart nobody said): said after two missed checks, gone when it\'s back', async ({ page }) => {
	const s: Server = { up: true, boot: 'b1', version: '0.21.25', updating_to: null };
	await open(page, s);
	s.up = false;
	await after(page, 10_000);
	await expect(banner(page)).toHaveCount(0); // (one miss: a hiccup)
	await after(page, 10_000);
	await expect(banner(page)).toHaveText('Fetchbox isn\'t answering: it may be restarting. This page reloads by itself when it\'s back.');
	s.up = true; // the same start: it was only the network
	await after(page, 3_000);
	await expect(banner(page)).toHaveCount(0);
	expect(await sameLoad(page)).toBe(true);
});

test('a page that missed a restart (asleep) loads fully on its next click, not before', async ({ page }) => {
	const s: Server = { up: true, boot: 'b1', version: '0.21.25', updating_to: null };
	await open(page, s);
	Object.assign(s, { boot: 'b2', version: '0.21.26' });
	await after(page, 10_000);
	expect(await sameLoad(page)).toBe(true); // (nothing taken from under you while reading)
	await expect(banner(page)).toHaveCount(0);
	await page.locator('header nav a', { hasText: 'Calendar' }).click();
	await expect(page).toHaveURL(/\/calendar$/);
	await expect.poll(() => sameLoad(page)).toBe(false);
});

test('Settings asks before an update interrupts somebody else', async ({ page }) => {
	const s: Server = { up: true, boot: 'b1', version: '0.21.25', updating_to: null };
	let installs = 0;
	let others = ['Sam', 'Alex'];
	await open(page, s, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages'].map((k) => [k, []])),
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
		'system/updates': { current: '0.21.25', latest: '0.21.26', update_available: true, can_install: true, can_auto_install: true, checked: true, downloads: [], published_at: null, url: 'https://example.invalid', installing: null },
		'system/presence': () => ({ others }),
		'system/updates/install': () => (installs++, { version: '0.21.26' })
	});
	await page.goto('/settings/system');
	const install = page.getByRole('button', { name: /Install/ });
	await install.click();
	const dialog = page.locator('dialog[open]');
	await expect(dialog).toContainText('Sam, Alex have Fetchbox open right now.');
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	expect(installs).toBe(0);
	// nobody else: no question
	others = [];
	await install.click();
	await expect.poll(() => installs).toBe(1);
	await expect(page.locator('dialog[open]')).toHaveCount(0);
});
