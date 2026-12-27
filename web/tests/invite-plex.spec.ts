// An invite onto your Plex: accept Plex's invite, then Sign in with Plex (the one way: no
// password); onto Jellyfin or Emby: the password chosen is their account there too.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const INFO = { name: 'Bro', username: 'Bro', plex: false, jellyfin: false, emby: false };

test('invited onto Plex: the steps, and Sign in with Plex alone', async ({ page }) => {
	await serve(page, { 'auth/me': null, 'invites/tok': { ...INFO, plex: true, new_on: 'plex' } });
	await page.goto('/invite/tok');
	await expect(page.getByText('Accept the Plex invite in your email')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Sign in with Plex' })).toBeVisible();
	await expect(page.getByLabel('Choose a password')).toHaveCount(0);
});

test('invited onto Jellyfin: their password is their Jellyfin login too', async ({ page }) => {
	await serve(page, { 'auth/me': null, 'invites/tok': { ...INFO, new_on: 'jellyfin' } });
	await page.goto('/invite/tok');
	await expect(page.getByText('also sign you in to Jellyfin')).toBeVisible();
	await expect(page.getByLabel('Choose a password')).toBeVisible();
	await expect(page.getByRole('button', { name: 'Sign in with Plex' })).toHaveCount(0);
});
