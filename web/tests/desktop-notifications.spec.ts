// Settings > Notifications: "This computer" (pop-ups from the desktop app's tray icon) is
// offered only where the server says so (the desktop app); it has no address to fill in.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';
import CONFIG from './fixtures/config.json' with { type: 'json' };
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

const EVENTS = [
	{ event: 'import.completed', label: 'Downloaded and added to the library', default: true },
	{ event: 'system.update_available', label: 'A new Fetchbox version is out', default: false }
];
const MINE = { id: 't1', kind: 'desktop', name: 'This computer', enabled: true, settings: {}, events: ['system.update_available'], last_sent_at: null, last_error: null, language: null, etag: '"1"' };

async function open(page: Page, kinds: string[], targets: object[] = []): Promise<unknown[]> {
	const posted: unknown[] = [];
	await serve(page, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages', 'quality-profiles', 'plugins/kinds', 'destinations', 'users', 'users/saving', 'users/media-users'].map((k) => [k, []])),
		'system/config': CONFIG,
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
		titles: { items: [], total: 0 },
		'notifications/targets': targets,
		'notifications/events': EVENTS,
		'notifications/kinds': kinds
	});
	await page.route('**/api/v1/notifications/targets', (r) => {
		if (r.request().method() !== 'POST') return r.fallback();
		posted.push(r.request().postDataJSON());
		return r.fulfill({ json: { ...MINE, id: 't2' } });
	});
	await page.route('**/api/v1/notifications/targets/*/test', (r) => r.fulfill({ json: { ok: true, message: 'Sent: it pops up on this computer in a moment' } }));
	await page.goto('/settings/notifications');
	return posted;
}

test('the desktop app: This computer, set up telling of new versions; another can be added', async ({ page }) => {
	const posted = await open(page, ['desktop', 'discord', 'email', 'webhook'], [MINE]);
	const card = page.locator('.target').filter({ hasText: 'This computer' });
	await expect(card).toContainText('A new Fetchbox version is out');
	await page.getByRole('button', { name: 'Add a notification' }).click();
	await page.getByRole('radio', { name: 'This computer' }).click();
	await expect(page.getByText("Pops up on this computer, from Fetchbox's icon by the clock")).toBeVisible();
	const form = page.locator('form').filter({ has: page.getByRole('radio', { name: 'This computer' }) });
	await expect(form.locator('input:not([type=checkbox])')).toHaveCount(1); // (its name: no address)
	await form.getByLabel('Name').fill('Desk');
	await page.getByRole('button', { name: 'Save and send a test' }).click();
	expect(posted).toMatchObject([{ kind: 'desktop', name: 'Desk', settings: {} }]);
});

test('not the desktop app: no This computer', async ({ page }) => {
	await open(page, ['discord', 'email', 'webhook']);
	await page.getByRole('button', { name: 'Add a notification' }).click();
	await expect(page.getByRole('radio', { name: 'Discord' })).toBeVisible();
	await expect(page.getByRole('radio', { name: 'This computer' })).toHaveCount(0);
});
