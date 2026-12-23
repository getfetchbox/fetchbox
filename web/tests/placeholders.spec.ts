// Every picture has a placeholder in its place until it has loaded, and for good when it
// won't load (here no outside picture loads); albums' covers come from Fetchbox's copy.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';
import { fitting, kept, small } from '../src/lib/imageSizes.ts';

const U2 = 'a3cb23fc-acd3-4ce0-8f36-1e5aa6a18432';
const ALBUM = '48140466-cff6-3222-bd55-63c27e43190d';

test("a photo that won't load leaves its placeholder (the artist's initial)", async ({ page }) => {
	await serve(page, {
		'trending/kinds': [{ id: 'music', name: 'Music', popular: '', popular_windows: true }],
		'music/find': {
			artists: [{ mbid: U2, name: 'U2', sort_name: 'U2', type: 'Group', country: 'IE', disambiguation: '', begin_year: 1976, in_library: null, picture: 'https://cdn.example.com/u2.jpg' }],
			songs: [],
			albums: [],
			first: 'artists',
			problem: null,
			photos: true
		}
	});
	await page.goto('/add');
	await page.getByRole('tab', { name: 'Music' }).click();
	await page.getByRole('textbox', { name: 'Search' }).fill('u2');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	const avatar = page.locator('.result', { hasText: 'U2' }).first().locator('.avatar');
	await expect(avatar).toContainText('U');
	await expect(avatar.locator('img')).toHaveClass(/img-broken/);
	await expect(avatar.locator('img')).toHaveCSS('visibility', 'hidden');
	expect(await avatar.evaluate((e) => getComputedStyle(e).backgroundColor)).not.toBe('rgba(0, 0, 0, 0)');
});

test("albums' covers from Fetchbox's copy, at the size asked; other pictures as they are", () => {
	const caa = `https://coverartarchive.org/release-group/${ALBUM}/front-250`;
	expect(kept(caa)).toBe(`/api/v1/covers/${ALBUM}/250`);
	expect(kept(`https://coverartarchive.org/release-group/${ALBUM}/front`)).toBe(`/api/v1/covers/${ALBUM}/1200`);
	expect(small(caa.replace('-250', '-1200'))).toBe(`/api/v1/covers/${ALBUM}/250`);
	expect(fitting(caa, 500)).toBe(`/api/v1/covers/${ALBUM}/500`);
	expect(fitting(caa, 1600)).toBe(`/api/v1/covers/${ALBUM}/1200`);
	const tmdb = 'https://image.tmdb.org/t/p/w500/x.jpg';
	expect(kept(tmdb)).toBe(tmdb);
	expect(kept('https://coverartarchive.org/release-group/not-an-id/front-250')).toContain('coverartarchive.org');
});

test("a chosen picture from Fetchbox's copy; that copy unavailable: its own address", async ({ page }) => {
	const RED = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='2' height='3'%3E%3Crect width='2' height='3' fill='red'/%3E%3C/svg%3E";
	const band = (copy: string) => ({ id: 't-band', kind: 'music', tmdb_id: null, name: 'Band', poster_url: RED, picture_copy: copy, wanted: [], episodes: null, albums: { albums: 0, monitored: 0, acquired: 0, missing: 0 }, items: null, available_from: null });
	// (here every path under /api/v1/ answers JSON, not a picture: the copy won't load)
	await serve(page, {
		titles: { items: [band('/api/v1/titles/t-band/picture?v=abc')], next_cursor: null },
		'plugins/kinds': [],
		downloads: [],
		calendar: [],
		requests: [],
		'keep/leaving': [],
		'keep/not-kept': []
	});
	await page.goto('/');
	const img = page.locator('.cover img').first();
	await expect(img).toHaveAttribute('src', RED); // (fell back to its own address)
	await expect(img).toHaveClass(/shown/);
});
