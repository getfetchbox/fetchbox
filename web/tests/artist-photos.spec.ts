// Artists' photos in Add's music search and its dialog: only what MusicBrainz links to each
// artist (they come with the search; when they couldn't be looked for, a search's together,
// /music/artist-photos; never one at a time, so the dialog never waits behind them for
// MusicBrainz), never a photo found by name (another U2's once showed for U2's). One with
// no linked photo: its initial, never a guess.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const U2 = 'a3cb23fc-acd3-4ce0-8f36-1e5aa6a18432';
const OTHER = 'b0000000-0000-0000-0000-000000000002';
const artist = (mbid: string, name: string, picture: string | null = null) => ({
	mbid,
	name,
	sort_name: name,
	type: 'Group',
	country: 'IE',
	disambiguation: '',
	begin_year: 1976,
	in_library: null,
	picture
});
const LINKED = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='4' height='4'%3E%3Crect width='4' height='4' fill='red'/%3E%3C/svg%3E";
const BIG = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='8' height='8'%3E%3Crect width='8' height='8' fill='blue'/%3E%3C/svg%3E";

test('a search brings its photos: nothing more asked for them', async ({ page }) => {
	const asked: string[] = [];
	await serve(page, {
		'trending/kinds': [{ id: 'music', name: 'Music', popular: '', popular_windows: true }],
		'music/find': { artists: [artist(U2, 'U2', LINKED), artist(OTHER, 'U2 NL')], songs: [], albums: [], first: 'artists', problem: null, photos: true },
		'music/artist-photos': (u: URL) => {
			asked.push(u.searchParams.get('artists') ?? '');
			return { photos: {} };
		},
		'music/artist-photo': (u: URL) => {
			asked.push(u.searchParams.get('artist') ?? '');
			return { photo: null };
		}
	});
	await page.goto('/add');
	await page.getByRole('tab', { name: 'Music' }).click();
	await page.getByRole('textbox', { name: 'Search' }).fill('u2');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	await expect(page.locator('.result', { hasText: 'U2' }).first().locator('.avatar img')).toHaveAttribute('src', LINKED);
	const other = page.locator('.result', { hasText: 'U2 NL' });
	await expect(other.locator('div.avatar')).toHaveText('U');
	await expect(other.locator('img')).toHaveCount(0);
	expect(asked).toEqual([]); // (the one with none keeps its initial: nothing to ask again)
});

test("photos that couldn't be looked for: asked for together; none linked: their initial", async ({ page }) => {
	const asked: string[] = [];
	const batches: string[] = [];
	await serve(page, {
		'trending/kinds': [{ id: 'music', name: 'Music', popular: '', popular_windows: true }],
		'music/find': { artists: [artist(U2, 'U2'), artist(OTHER, 'U2 NL')], songs: [], albums: [], first: 'artists', problem: null, photos: false },
		// a search's artists together (one MusicBrainz request): the ones found
		'music/artist-photos': (u: URL) => {
			batches.push(u.searchParams.get('artists') ?? '');
			return { photos: { [U2]: LINKED } };
		},
		// never one at a time (MusicBrainz is a request a second: the dialog would wait)
		'music/artist-photo': (u: URL) => {
			asked.push(u.searchParams.get('artist') ?? '');
			return { photo: null };
		},
		'music/about': { artist: {}, album: {}, photo: BIG },
		destinations: [],
		'discovery/related-artists': [],
		'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }]
	});
	await page.goto('/add');
	await page.getByRole('tab', { name: 'Music' }).click();
	await page.getByRole('textbox', { name: 'Search' }).fill('u2');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	const u2 = page.locator('.result', { hasText: 'U2' }).first();
	await expect(u2.locator('.avatar img')).toHaveAttribute('src', LINKED);
	const other = page.locator('.result', { hasText: 'U2 NL' });
	await expect(other.locator('div.avatar')).toHaveText('U');
	await expect(other.locator('img')).toHaveCount(0);
	expect(batches).toEqual([`${U2},${OTHER}`]); // (one call for the list)
	expect(asked).toEqual([]); // (the one it didn't find keeps its initial)

	// the dialog: the large linked photo (its About's), never the name's
	await u2.click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Add U2');
	await expect(dialog.locator(`img[src="${BIG}"]`).first()).toBeAttached();
});

test("the dialog's photo comes before its words", async ({ page }) => {
	const order: string[] = [];
	let words: () => void = () => {};
	await serve(page, {
		'trending/kinds': [{ id: 'music', name: 'Music', popular: '', popular_windows: true }],
		'music/find': { artists: [artist(U2, 'U2')], songs: [], albums: [], first: 'artists', problem: null, photos: true },
		'music/artist-photo': (u: URL) => {
			order.push(`photo big=${u.searchParams.get('big')}`);
			return { photo: BIG };
		},
		// Wikipedia slow: the photo doesn't wait for it
		'music/about': () => {
			order.push('about');
			return new Promise((done) => (words = () => done({ artist: { en: { text: 'An Irish band.', url: null } }, album: {}, photo: BIG })));
		},
		destinations: [],
		'discovery/related-artists': [],
		'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }]
	});
	await page.goto('/add');
	await page.getByRole('tab', { name: 'Music' }).click();
	await page.getByRole('textbox', { name: 'Search' }).fill('u2');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	await page.locator('.result', { hasText: 'U2' }).first().click();
	const dialog = page.getByRole('dialog');
	await expect(dialog.locator(`img[src="${BIG}"]`).first()).toBeAttached();
	await expect(dialog).not.toContainText('An Irish band.');
	expect(order).toEqual(['photo big=true', 'about']);
	words();
	await expect(dialog).toContainText('An Irish band.');
});
