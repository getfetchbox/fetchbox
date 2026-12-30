// The footer's "Fetchbox" opens its home on GitHub (in a new tab); the rest of the line
// as it was
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

test('the footer: "Fetchbox" links to GitHub, then its version and computer', async ({ page }) => {
	await serve(page, {});
	await page.goto('/');
	const footer = page.locator('footer').last();
	await expect(footer).toContainText('Fetchbox 0.0.0 is running on test (Linux).');
	const link = footer.getByRole('link', { name: 'Fetchbox', exact: true });
	await expect(link).toHaveAttribute('href', 'https://github.com/getfetchbox/fetchbox');
	await expect(link).toHaveAttribute('target', '_blank');
});

const status = (host: object) => ({
	'system/status': { version: '0.0.0', started_at: '2026-01-01T00:00:00Z', uptime_seconds: 1, database: 'sqlite', schema_revision: 'x', schema_head: 'x', event_subscribers: 0,
		host: { name: 'box', os: 'Linux', wsl_distro: null, data_dir: '/data', downloads_root: '/data', kernel: null, cpus: 8, memory_total: 16e9, memory_available: 9e9, ...host } }
});

for (const [host, line] of [
	[{ os_label: 'Ubuntu 24.04.1 LTS', arch: 'x86-64', install: 'package' }, '(Ubuntu 24.04.1 LTS, x86-64)'],
	[{ os: 'Windows', os_label: 'Windows 11 24H2', arch: 'x86-64', install: 'desktop' }, '(Windows 11 24H2, x86-64)'],
	[{ os: 'macOS', os_label: 'macOS 15.2', arch: 'Apple silicon', install: 'desktop' }, '(macOS 15.2, Apple silicon)'],
	[{ os_label: 'Debian GNU/Linux 12 (bookworm)', arch: 'ARM64', install: 'docker' }, '(Docker on Linux, ARM64)'],
	[{ os_label: 'Ubuntu 24.04.1 LTS', arch: 'x86-64', install: 'source', wsl_distro: 'Ubuntu' }, '(Ubuntu 24.04.1 LTS in WSL, x86-64)']
] as const) {
	test(`the footer says the system and its version: ${line}`, async ({ page }) => {
		await serve(page, status(host));
		await page.goto('/');
		await expect(page.locator('footer').last()).toContainText(`is running on box ${line}.`);
	});
}

test('Settings > System: the system, how it was installed, its kernel, processors and memory', async ({ page }) => {
	await serve(page, {
		...status({ os_label: 'Debian GNU/Linux 12 (bookworm)', arch: 'x86-64', install: 'docker', kernel: '6.8.0-49-generic' }),
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages'].map((k) => [k, []])),
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
		'system/updates': { current: '0.0.0', latest: '0.0.0', update_available: false, can_install: false, can_auto_install: false, checked: true, downloads: [], published_at: null, url: '', installing: null }
	});
	await page.goto('/settings/system');
	const card = page.locator('#computer');
	await expect(card).toContainText('box · Docker on Linux, x86-64');
	await expect(card).toContainText('Installed as');
	await expect(card).toContainText('Docker · its image: Debian GNU/Linux 12 (bookworm)');
	await expect(card).toContainText('6.8.0-49-generic');
	await expect(card).toContainText('8 processors · 16.0 GB memory (9.0 GB free)');
});
