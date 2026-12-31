// Explore (Add) with the keyboard: ← → (and A D) turn the banner, starting its 8 s again;
// a poster with the keyboard's focus moves along its row and between rows (arrows or
// W A S D), its card opening after a moment; Esc closes the card, then leaves the rows;
// Enter opens it. Not while typing, nor with Ctrl/Shift. W A S D always (no switch).
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const movie = (tmdb_id: number, name: string) => ({
	kind: 'movie',
	tmdb_id,
	name,
	original_name: null,
	original_language: null,
	year: 2026,
	released: '2026-06-01',
	overview: `${name}: what it's about.`,
	poster_url: null,
	rating: null,
	votes: null,
	animation: null,
	backdrop_url: null,
	genre_ids: [],
	title_id: null,
	has_trailer: false
});
const HERO = [movie(1, 'Banner One'), movie(2, 'Banner Two'), movie(3, 'Banner Three')];
const ROW_A = Array.from({ length: 14 }, (_, n) => movie(100 + n, `Alpha ${n + 1}`));
const ROW_B = Array.from({ length: 14 }, (_, n) => movie(200 + n, `Beta ${n + 1}`));

test.beforeEach(async ({ page }) => {
	await serve(page, {
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': {
			available: true,
			source: 'open',
			region: 'US',
			hero: HERO,
			rows: [
				{ key: 'new_releases', service: '', service_logo: null, because: '', items: ROW_A },
				{ key: 'upcoming', service: '', service_logo: null, because: '', items: ROW_B }
			],
			genres: [],
			moods: []
		},
		'discovery/related': { name: '', items: [] },
		...Object.fromEntries(
			[...HERO, ...ROW_A, ...ROW_B].map((m) => [
				`discovery/movies/${m.tmdb_id}`,
				{ ...m, genres: [], alt_titles: [], translated_titles: [], backdrop_urls: [], poster_urls: [], cast: [], credits: [], trailers: [], trailer_url: null }
			])
		)
	});
});

const banner = (page: Page) => page.locator('.hero h3');
const focusedName = (page: Page) => page.evaluate(() => document.activeElement?.getAttribute('aria-label') ?? document.activeElement?.tagName);
// a poster given the keyboard's focus (as Tab would: a key pressed first, so it shows)
async function focusPoster(page: Page, name: string) {
	await page.keyboard.press('Shift');
	await page.locator(`.track .card[aria-label="${name}"]`).focus();
}

test('← → and A D turn the banner; not while typing, nor with Shift', async ({ page }) => {
	await page.goto('/add');
	await expect(banner(page)).toHaveText('Banner One');
	await page.keyboard.press('ArrowRight');
	await expect(banner(page)).toHaveText('Banner Two');
	await page.keyboard.press('d');
	await expect(banner(page)).toHaveText('Banner Three');
	await page.keyboard.press('ArrowRight'); // (round to the first)
	await expect(banner(page)).toHaveText('Banner One');
	await page.keyboard.press('a');
	await expect(banner(page)).toHaveText('Banner Three');
	await page.keyboard.press('ArrowLeft');
	await expect(banner(page)).toHaveText('Banner Two');
	// with Shift (the browser's, or a capital): nothing
	await page.keyboard.press('Shift+D');
	await page.keyboard.press('Control+ArrowRight');
	await expect(banner(page)).toHaveText('Banner Two');
	// typing in Search: the letters are the search's
	const search = page.getByLabel('Search', { exact: true });
	await search.click();
	await page.keyboard.type('dad');
	await page.keyboard.press('ArrowLeft');
	await expect(search).toHaveValue('dad');
	await expect(banner(page)).toHaveText('Banner Two');
});

test('W A S D are always on: no switch in the theme menu, an old "off" from 0.21.22 ignored', async ({ page }) => {
	await page.addInitScript(() => localStorage.setItem('fetchbox-letter-keys', 'off'));
	await page.goto('/add');
	await expect(banner(page)).toHaveText('Banner One');
	await page.locator('.picker .trigger').click();
	await expect(page.locator('.picker').getByRole('checkbox')).toHaveCount(0);
	await page.locator('.picker .trigger').click(); // (closed)
	await page.locator('body').click({ position: { x: 2, y: 400 } });
	await page.keyboard.press('d');
	await expect(banner(page)).toHaveText('Banner Two');
});

test('a turn by hand starts its 8 seconds again', async ({ page }) => {
	await page.clock.install();
	await page.goto('/add');
	await expect(banner(page)).toHaveText('Banner One');
	await page.mouse.move(2, 600); // (off the banner, which holds it)
	await page.clock.runFor(6000);
	await page.keyboard.press('ArrowRight');
	await expect(banner(page)).toHaveText('Banner Two');
	await page.clock.runFor(5000); // (11 s in: 5 since the turn)
	await expect(banner(page)).toHaveText('Banner Two');
	await page.clock.runFor(4000); // (9 since the turn)
	await expect(banner(page)).toHaveText('Banner Three');
});

test('a focused poster moves along its row and between rows, its card following', async ({ page }) => {
	await page.goto('/add');
	await focusPoster(page, 'Alpha 1');
	await page.keyboard.press('ArrowRight');
	expect(await focusedName(page)).toBe('Alpha 2');
	await page.keyboard.press('d');
	expect(await focusedName(page)).toBe('Alpha 3');
	// the card opens after a moment, for the poster now chosen
	await expect(page.locator('.preview strong')).toHaveText('Alpha 3');
	// the banner didn't turn meanwhile
	await expect(banner(page)).toHaveText('Banner One');
	// down a row: the poster across from it
	await page.keyboard.press('s');
	expect(await focusedName(page)).toBe('Beta 3');
	await expect(page.locator('.preview strong')).toHaveText('Beta 3');
	await page.keyboard.press('ArrowUp');
	expect(await focusedName(page)).toBe('Alpha 3');
	// further along: the row scrolls with it, the poster clear of the row's ends
	for (let n = 0; n < 8; n++) await page.keyboard.press('ArrowRight');
	expect(await focusedName(page)).toBe('Alpha 11');
	await expect
		.poll(async () => {
			const at = await page.locator('.track .card[aria-label="Alpha 11"]').boundingBox();
			const row = await page.locator('.track').first().boundingBox();
			return at && row ? row.x + row.width - (at.x + at.width) : -1;
		})
		.toBeGreaterThanOrEqual(40);
	// past the first row, up: the banner; down again: the first row
	await page.keyboard.press('ArrowUp');
	expect(await page.evaluate(() => document.activeElement?.classList.contains('hit'))).toBe(true);
	await page.keyboard.press('ArrowRight'); // (on the banner: it turns)
	await expect(banner(page)).toHaveText('Banner Two');
	await page.keyboard.press('ArrowDown');
	expect(await focusedName(page)).toMatch(/^Alpha /);
});

test('Esc closes the card, then leaves the rows (the arrows turn the banner again); Enter opens it', async ({ page }) => {
	await page.goto('/add');
	await focusPoster(page, 'Alpha 1');
	await page.keyboard.press('ArrowRight');
	await expect(page.locator('.preview strong')).toHaveText('Alpha 2');
	await page.keyboard.press('Escape');
	await expect(page.locator('.preview')).toHaveCount(0);
	expect(await focusedName(page)).toBe('Alpha 2'); // (still on it)
	await page.keyboard.press('Escape');
	expect(await focusedName(page)).toBe('BODY');
	await page.keyboard.press('ArrowRight');
	await expect(banner(page)).toHaveText('Banner Two');
	// Enter: its Add card
	await focusPoster(page, 'Alpha 4');
	await page.keyboard.press('Enter');
	await expect(page.locator('dialog[open]')).toHaveCount(1);
	// under the dialog, the arrows aren't the rows' or the banner's
	await page.keyboard.press('ArrowRight');
	await expect(banner(page)).toHaveText('Banner Two');
});

test('skimming a row with a key held opens no card on the way, only where it stops', async ({ page }) => {
	await page.goto('/add');
	await focusPoster(page, 'Alpha 1');
	for (let n = 0; n < 5; n++) {
		await page.keyboard.press('ArrowRight');
		await page.waitForTimeout(80);
	}
	expect(await page.locator('.preview').count()).toBe(0);
	await expect(page.locator('.preview strong')).toHaveText('Alpha 6');
});

test('a poster focused by a click (not Tab) moves along its row too, not the banner', async ({ page }) => {
	await page.goto('/add');
	await page.locator('.track .card[aria-label="Alpha 1"]').focus(); // (no key first: as a click leaves it)
	await page.keyboard.press('ArrowRight');
	expect(await focusedName(page)).toBe('Alpha 2');
	await page.keyboard.press('d');
	expect(await focusedName(page)).toBe('Alpha 3');
	await expect(banner(page)).toHaveText('Banner One');
});

test("a row's ‹ › with the focus: ← → scroll its row, the banner stays", async ({ page }) => {
	await page.goto('/add');
	const row = page.locator('.track').first();
	const scroller = row.locator('.scroller');
	await row.locator('button.nav.next').focus();
	await page.keyboard.press('ArrowRight');
	await expect.poll(() => scroller.evaluate((el) => el.scrollLeft)).toBeGreaterThan(100);
	const there = await scroller.evaluate((el) => el.scrollLeft);
	await page.keyboard.press('a');
	await expect.poll(() => scroller.evaluate((el) => el.scrollLeft)).toBeLessThan(there);
	await expect(banner(page)).toHaveText('Banner One');
});

test('a poster opened with Enter keeps its highlight once Esc closes the dialog; the keys go on from it', async ({ page }) => {
	// every focus change and history step, with where it came from: said if this goes wrong
	await page.addInitScript(() => {
		const w = window as unknown as { __focus: string[] };
		w.__focus = [];
		const at = () => performance.now().toFixed(0);
		document.addEventListener('focusin', (e) => {
			const t = e.target as HTMLElement;
			const from = (new Error().stack ?? '').split('\n').slice(2, 6).map((l) => l.trim()).join(' < ');
			w.__focus.push(`${at()} focus ${t.getAttribute('aria-label') ?? t.tagName} :: ${from}`);
		}, true);
		addEventListener('popstate', () => w.__focus.push(`${at()} popstate`));
		addEventListener('keydown', (e) => w.__focus.push(`${at()} key ${e.key}`), true);
	});
	const focusLog = async () => (await page.evaluate(() => (window as unknown as { __focus: string[] }).__focus)).join('\n');
	await page.goto('/add');
	await focusPoster(page, 'Alpha 2');
	await page.keyboard.press('Enter');
	await expect(page.getByRole('dialog')).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(page.getByRole('dialog')).toBeHidden();
	await expect.poll(() => focusedName(page)).toBe('Alpha 2');
	// (its highlight back once the dialog's history step is done: a moment after it closes)
	await expect.poll(() => page.evaluate(() => document.activeElement?.matches(':focus-visible'))).toBe(true);
	await page.keyboard.press('ArrowRight');
	expect(await focusedName(page)).toBe('Alpha 3');
	// and stays there once the dialog's history step is done (never handed back to Alpha 2)
	await page.waitForTimeout(700);
	expect(await focusedName(page), await focusLog()).toBe('Alpha 3');
	expect(await page.evaluate(() => document.activeElement?.matches(':focus-visible'))).toBe(true);
});

test('a poster opened with a click: no highlight left once the dialog closes', async ({ page }) => {
	await page.goto('/add');
	await page.locator('.track .card[aria-label="Alpha 2"]').click();
	await expect(page.getByRole('dialog')).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(page.getByRole('dialog')).toBeHidden();
	expect(await page.evaluate(() => document.activeElement?.matches('.card:focus-visible') ?? false)).toBe(false);
});

test("the mouse resting on a poster's card (its trailer): an arrow key starts from that poster", async ({ page }) => {
	await page.goto('/add');
	await page.locator('.track .card[aria-label="Alpha 2"] .pic').hover();
	const card = page.locator('.preview');
	await expect(card).toBeVisible();
	const box = (await card.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.keyboard.press('ArrowRight');
	await expect.poll(() => focusedName(page)).toBe('Alpha 2');
	await page.keyboard.press('ArrowRight');
	expect(await focusedName(page)).toBe('Alpha 3');
	await expect(banner(page)).toHaveText('Banner One'); // (the banner didn't turn)
});
