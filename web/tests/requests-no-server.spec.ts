// Requests without a media server: inviting someone still works (what they ask for downloads
// to the library); never a "connect a media server first" wall.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';
import CONFIG from './fixtures/config.json' with { type: 'json' };
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

const OPTIONS = {
	email: false,
	from_name: 'Admin',
	public_url: null,
	server: '',
	invite: 'http://fetchbox.test/invite/',
	invite_url: null,
	interface: '0.0.0.0',
	protected: true,
	through_vpn: null
};

test('Users with no media server: the invite is there, and no wall in front of it', async ({ page }) => {
	await serve(page, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages', 'quality-profiles', 'plugins/kinds', 'destinations'].map((k) => [k, []])),
		'system/config': CONFIG,
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
		titles: { items: [], total: 0 },
		users: [],
		'users/invite-options': OPTIONS,
		'users/media-users': []
	});
	await page.goto('/settings/users');
	await expect(page.getByText('you approve, and it downloads to your library.')).toBeVisible();
	await expect(page.getByText('Requests need a media server')).toHaveCount(0);
	await expect(page.getByRole('button', { name: 'Add from Plex' })).toHaveCount(0);
	await page.getByRole('button', { name: 'Invite someone' }).click();
	await expect(page.getByRole('button', { name: 'Create invite' })).toBeVisible();
});
