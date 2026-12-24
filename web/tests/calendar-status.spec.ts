// The calendar: each entry shows its status as the key's icon, in its colour, before its
// name (the words for screen readers and the hover text), on a computer's month grid and a
// phone's list; a long name is cut with "…", never wider than its day.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const entry = (title_id: string, name: string, date: string, state: string, extra: object = {}) => ({
	kind: 'movie', title_id, name, date, state, monitored: true, season: null, episode: null, episode_name: null,
	release: 'digital', album: null, available_from: null, poster_url: null, ...extra
});
// (a month in the past and future both: 2026-12-23 is "today" for none of it)
const ENTRIES = [
	entry('t-ok', 'Got It', '2030-03-03', 'acquired'),
	entry('t-busy', 'On Its Way', '2030-03-03', 'downloading'),
	entry('t-miss', 'Want It', '2030-03-04', 'missing'),
	entry('t-later', 'Coming Later With A Really Very Long Name That Goes On And On', '2030-03-20', 'missing', { release: 'cinema' }),
	entry('t-off', 'Not Wanted', '2030-03-21', 'missing', { monitored: false, kind: 'episode', season: 0, episode: 50, episode_name: 'A Special' })
];
// what each says, its icon's shape (StatusIcon's), and its colour (the key's)
const SAYS: [string, string, string][] = [
	['Got It', 'Have it', 'ok'],
	['On Its Way', 'Downloading', 'busy'],
	['Want It', 'Looking for it', 'missing'],
	['Coming Later', 'Not out yet', 'upcoming'],
	['Not Wanted', 'Not monitored', 'off']
];

async function open(page: Page) {
	await page.clock.setFixedTime(new Date('2030-03-10T12:00:00'));
	await serve(page, { calendar: ENTRIES });
	await page.goto('/calendar?month=2030-03');
}
const item = (page: Page, name: string) => page.locator('a.entry', { hasText: name });

for (const [w, h, size] of [[1280, 800, 'computer'], [800, 700, 'narrow window'], [360, 760, 'phone'], [320, 640, 'small phone']] as const) {
	test(`each entry: its status icon in its colour, before its name (${size})`, async ({ page }) => {
		await page.setViewportSize({ width: w, height: h });
		await open(page);
		for (const [name, words, tone] of SAYS) {
			const e = item(page, name);
			await expect(e).toHaveClass(new RegExp(`\\b${tone}\\b`));
			const icon = e.locator('.mark svg.status-icon');
			await expect(icon).toBeVisible();
			await expect(e.locator('.mark .sr')).toHaveText(words); // (for screen readers)
			await expect(e).toHaveAttribute('title', new RegExp(`${words}$`));
			// the icon on the name's line, before it
			const [ib, nb] = await Promise.all([icon.boundingBox(), e.locator('.name').boundingBox()]);
			expect(ib!.x + ib!.width).toBeLessThanOrEqual(nb!.x + 1);
			expect(Math.abs(ib!.y + ib!.height / 2 - (nb!.y + nb!.height / 2))).toBeLessThan(4);
		}
		// the colours: the key's (green; blue for looking for it and downloading; the greys told
		// apart by their icons)
		const colour = (name: string) => item(page, name).locator('.mark').evaluate((el) => getComputedStyle(el).color);
		const key = (tone: string) => page.locator(`.legend .key.${tone} svg`).evaluate((el) => getComputedStyle(el).color);
		for (const tone of ['ok', 'busy', 'missing'] as const) {
			const name = SAYS.find(([, , t]) => t === tone)![0];
			expect(await colour(name)).toBe(await key(tone));
		}
		// one meaning per colour: green you have it, blue Fetchbox is on it (looking for it and
		// downloading alike, told apart by their icons)
		expect(await colour('Want It')).toBe(await colour('On Its Way'));
		expect(await colour('Got It')).not.toBe(await colour('On Its Way'));
		// the key: each status's words in its icon's colour (the greys: grey)
		for (const tone of ['ok', 'busy', 'missing', 'upcoming', 'off'] as const) {
			const k = page.locator(`.legend .key.${tone}`);
			const [words, icon] = await Promise.all([k.evaluate((el) => getComputedStyle(el).color), key(tone)]);
			expect(words).toBe(icon);
		}
		expect(await key('ok')).not.toBe(await key('upcoming'));
		// never wider than the screen; a long name cut inside its day
		expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
		const long = item(page, 'Coming Later');
		const [eb, db] = await Promise.all([long.boundingBox(), long.locator('xpath=ancestor::div[contains(@class,"day")]').boundingBox()]);
		expect(eb!.x + eb!.width).toBeLessThanOrEqual(db!.x + db!.width + 1);
		expect(await long.locator('.name').evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true); // (cut with "…")
		await page.screenshot({ path: `test-results/calendar-${size}.png`, fullPage: true });
	});
}
