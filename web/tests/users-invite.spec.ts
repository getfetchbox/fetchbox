// Settings > Users: a requester needs a way to get what they ask for: an account on your
// media server, or Can save files (on for someone new). No server: they save files. A
// server: invite picks them from it, invites them onto it (Plex emails its invite;
// Jellyfin, Emby: made with the password they choose), or none (they save files); one with
// neither can't request, and says so.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';
import CONFIG from './fixtures/config.json' with { type: 'json' };
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

const OPTIONS = {
	email: false,
	from_name: 'Admin',
	public_url: null,
	server: '',
	plex_pass: null
};
const USER = {
	username: 'u',
	role: 'requester',
	enabled: true,
	auto_approve: false,
	keep_forever: false,
	can_save: false,
	kinds: null,
	version_profiles: [],
	email: null,
	notify_email: false,
	ntfy_url: null,
	signs_in_with: ['password'],
	media_user: null,
	watchlist: null,
	invite_pending: false,
	new_on: null,
	created_at: '2026-12-01T00:00:00Z',
	requests: 0,
	waiting: 0
};

async function users(page: Page, options: object, list: object[] = [], people: object[] = []): Promise<unknown[]> {
	const posted: unknown[] = [];
	await serve(page, {
		...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages', 'quality-profiles', 'plugins/kinds', 'destinations', 'users/saving'].map((k) => [k, []])),
		'system/config': CONFIG,
		'library/naming-options': NAMING,
		'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
		titles: { items: [], total: 0 },
		users: list,
		'users/invite-options': { ...OPTIONS, ...options },
		'users/media-users': people
	});
	await page.route('**/api/v1/users', (r) => {
		if (r.request().method() !== 'POST') return r.fallback();
		const body = r.request().postDataJSON();
		posted.push(body);
		return r.fulfill({ json: { ...USER, id: 'n1', name: body.name, email: body.email, new_on: body.new_account ? 'plex' : null, invite_pending: true, invite: '/invite/tok', invite_url: null } });
	});
	await page.goto('/settings/users');
	return posted;
}

test('no media server: people invited save what they ask for to their device', async ({ page }) => {
	const posted = await users(page, {});
	await expect(page.getByText('No media server: people you invite save what they ask for')).toBeVisible();
	await expect(page.getByText('you approve, and they save the files to their device')).toBeVisible();
	await expect(page.getByText('Already share Plex with them?')).toHaveCount(0);
	await expect(page.getByRole('link', { name: 'Connect Plex, Jellyfin or Emby' })).toHaveAttribute('href', '/settings/media-servers');
	await page.getByRole('button', { name: 'Invite someone' }).click();
	await expect(page.getByLabel('Role').locator('option')).toHaveText(['Requester', 'Admin']);
	await expect(page.getByLabel(/Their .* account/)).toHaveCount(0); // (no server to be on)
	const save = page.getByLabel('Can save files');
	await expect(save).toBeChecked(); // (on for someone new)
	await expect(page.getByText('Through a Cloudflare tunnel or proxy')).toBeVisible();
	await page.getByPlaceholder('Sam', { exact: true }).fill('Bro');
	const create = page.getByRole('button', { name: 'Create invite' });
	await save.uncheck();
	await expect(create).toBeDisabled(); // (no way to get what they ask for)
	await expect(page.getByText('With no media server, they need Can save files')).toBeVisible();
	await save.check();
	await create.click();
	expect(posted).toEqual([{ name: 'Bro', role: 'requester', email: null, media_user: null, new_account: false, can_save: true }]);
});

test('Plex: someone not on it is invited onto it, their email needed; the message says what to do', async ({ page }) => {
	const posted = await users(page, { server: 'Plex', plex_pass: false }, [], [{ kind: 'plex', id: 'f-sam', name: 'sam', where: 'friend' }]);
	await page.getByRole('button', { name: 'Invite someone' }).click();
	await page.getByPlaceholder('Sam', { exact: true }).fill('Bro');
	const account = page.getByLabel('Their Plex account');
	await expect(account).toHaveValue('new');
	await expect(account.locator('option')).toHaveText(['Not on Plex yet: invite them', 'None: they save files instead', /sam/]);
	await expect(page.getByText('Plex emails them an invite to your Plex')).toBeVisible();
	await expect(page.getByText('only plays for them with your Plex Pass')).toBeVisible(); // (no Plex Pass)
	const create = page.getByRole('button', { name: 'Create invite' });
	await expect(create).toBeDisabled(); // (no email yet: Plex sends its invite there)
	await page.getByPlaceholder('Plex emails it here').fill('bro@example.com');
	await create.click();
	expect(posted).toEqual([{ name: 'Bro', role: 'requester', email: 'bro@example.com', media_user: null, new_account: true, can_save: true }]);
	await expect(page.getByLabel('Invite message')).toHaveValue(/Accept the Plex invite in your email[\s\S]*Sign in with Plex/);
});

test('someone on your Plex: picked from it, no invite sent by Plex', async ({ page }) => {
	const posted = await users(page, { server: 'Plex', plex_pass: true }, [], [{ kind: 'plex', id: 'f-sam', name: 'sam', where: 'friend' }]);
	await page.getByRole('button', { name: 'Invite someone' }).click();
	await page.getByPlaceholder('Sam', { exact: true }).fill('Sam');
	await expect(page.getByLabel('Their Plex account')).toHaveValue('plex:f-sam'); // (the name matched)
	await expect(page.getByText('Plex Pass')).toHaveCount(0);
	await page.getByRole('button', { name: 'Create invite' }).click();
	expect(posted).toMatchObject([{ name: 'Sam', media_user: { kind: 'plex', id: 'f-sam' }, new_account: false }]);
});

test("a requester not on the server says they can't request", async ({ page }) => {
	await users(page, { server: 'Plex', plex_pass: true }, [
		{ ...USER, id: 'a', name: 'Alex' },
		{ ...USER, id: 'b', name: 'Bro', new_on: 'plex' },
		{ ...USER, id: 'c', name: 'Sam', media_user: { kind: 'plex', id: 'f-sam', name: 'sam' } },
		{ ...USER, id: 'd', name: 'Kim', can_save: true }
	]);
	const row = (n: string) => page.locator('.users > li').filter({ hasText: n });
	await expect(row('Alex')).toContainText('No Plex account linked');
	await expect(row('Alex').getByText("Can't request", { exact: true })).toBeVisible();
	await expect(row('Bro')).toContainText('Invited to Plex: waiting for them to accept');
	await expect(row('Sam')).toContainText('Plex: sam');
	await expect(row('Sam').getByText("Can't request", { exact: true })).toHaveCount(0);
	await expect(row('Kim')).toContainText('Saves files (no Plex account)'); // (not a warning: saving is how they get things)
	await expect(row('Kim')).not.toContainText('No Plex account linked');
	await expect(row('Kim').getByText("Can't request", { exact: true })).toHaveCount(0);
	await row('Alex').getByRole('button').first().click();
	await expect(page.getByLabel('Their Plex account')).toBeVisible();
	await expect(page.getByText('Needed to request. Pick them from the people on your Plex.')).toBeVisible();
	await row('Kim').getByRole('button').first().click();
	await expect(page.getByText('Optional: they save files. Link them to watch in Plex too.')).toBeVisible();
});

test('Plex: someone who only saves files, no Plex account', async ({ page }) => {
	const posted = await users(page, { server: 'Plex', plex_pass: true });
	await page.getByRole('button', { name: 'Invite someone' }).click();
	await page.getByPlaceholder('Sam', { exact: true }).fill('Bro');
	const account = page.getByLabel('Their Plex account');
	await page.getByLabel('Can save files').uncheck();
	await expect(account).toHaveValue('new'); // (unchanged by the switch)
	await expect(account.locator('option')).toHaveText(['Not on Plex yet: invite them', 'None: they save files instead']);
	await account.selectOption('none');
	await expect(page.getByLabel('Can save files')).toHaveCount(0); // (None: saving is how they get things)
	await expect(page.getByText('They can save copies of what')).toBeVisible();
	await page.getByRole('button', { name: 'Create invite' }).click();
	expect(posted).toEqual([{ name: 'Bro', role: 'requester', email: null, media_user: null, new_account: false, can_save: true }]);
});

test('the page: what it says, which button to use, Create invite last, the sign-in switch under the people', async ({ page }) => {
	await users(page, { server: 'Plex', plex_pass: true }, [{ ...USER, id: 'a', name: 'Alex' }], [{ kind: 'plex', id: 'f-sam', name: 'sam', where: 'friend' }]);
	await expect(page.getByText('you approve, and they watch in Plex or save the files to their device')).toBeVisible();
	await expect(page.getByText('Already share Plex with them? Add from Plex. Anyone else: Invite someone.')).toBeVisible();
	const signIn = page.getByLabel('Anyone I share Plex with can sign in');
	const list = page.locator('.users');
	expect((await signIn.boundingBox())!.y).toBeGreaterThan((await list.boundingBox())!.y);
	await page.getByRole('button', { name: 'Invite someone' }).click();
	const create = page.getByRole('button', { name: 'Create invite' });
	expect((await create.boundingBox())!.y).toBeGreaterThan((await page.getByLabel('Can save files').boundingBox())!.y);
});

test('the invite asks for an email only when something will use it', async ({ page }) => {
	await users(page, { server: 'Plex', plex_pass: true }); // (email not set up)
	await page.getByRole('button', { name: 'Invite someone' }).click();
	await expect(page.getByPlaceholder('Plex emails it here')).toBeVisible(); // (Plex sends its invite there)
	await page.getByLabel('Their Plex account').selectOption('none');
	await expect(page.getByLabel('Email', { exact: true })).toHaveCount(0);
});

test('with email set up, the invite can take an email to send the link to', async ({ page }) => {
	const posted = await users(page, { server: 'Plex', plex_pass: true, email: true });
	await page.getByRole('button', { name: 'Invite someone' }).click();
	await page.getByPlaceholder('Sam', { exact: true }).fill('Bro');
	await page.getByLabel('Their Plex account').selectOption('none');
	await page.getByPlaceholder('Optional: to email the link').fill('bro@example.com');
	await page.getByRole('button', { name: 'Create invite' }).click();
	expect(posted).toMatchObject([{ name: 'Bro', email: 'bro@example.com', can_save: true }]);
	await expect(page.getByRole('button', { name: 'Send by email' })).toBeVisible();
});

test('sign out everywhere: on your own name too, asked first, then the sign-in page; someone else at once', async ({ page }) => {
	const me = { ...USER, id: 'u1', name: 'admin', username: 'admin', role: 'admin' };
	const other = { ...USER, id: 'u2', name: 'Sam', username: 'sam' };
	await users(page, {}, [me, other]);
	const out: string[] = [];
	await page.route('**/api/v1/users/*/sign-out', (r) => {
		out.push(new URL(r.request().url()).pathname.split('/')[4]);
		return r.fulfill({ status: 204, body: '' });
	});
	// someone else: straight away, no question, still here
	await page.getByRole('button', { name: /Sam/ }).click();
	await page.getByRole('button', { name: 'Sign out everywhere' }).click();
	await expect.poll(() => out).toEqual(['u2']);
	await expect(page.getByRole('dialog')).toHaveCount(0);
	await expect(page).toHaveURL(/\/settings\/users$/);
	// yourself: the button is there; asked first (No: nothing), then signed out and to sign-in
	await page.getByRole('button', { name: /admin/ }).first().click();
	const mine = page.getByRole('button', { name: 'Sign out everywhere' });
	await expect(mine).toHaveCount(1);
	await mine.click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('this one too');
	await dialog.getByRole('button', { name: 'Cancel' }).click();
	expect(out).toEqual(['u2']);
	await mine.click();
	await page.getByRole('dialog').getByRole('button', { name: 'Sign out everywhere' }).click();
	await expect.poll(() => out).toEqual(['u2', 'u1']);
	await expect(page).toHaveURL(/\/login/);
});
