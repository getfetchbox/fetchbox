// Explore (Add): a mouse resting on a poster opens its card, and the card plays the
// title's trailer. (It once never did: the card was found, then dropped as "another
// poster's" because the check compared $state's proxy with the item itself.)
import { expect, test } from '@playwright/test';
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
	title_id: null
});
const ITEMS = [
	movie(101, 'First Film'),
	movie(102, 'Second Film'),
	{ ...movie(103, 'No Trailer Film'), backdrop_url: 'http://fetchbox.test/still.png' },
	movie(104, 'Slow Film'),
	movie(105, 'Blocked Film'),
	movie(106, 'Removed Film')
];
// each film's trailer (the fake player's video ids: "never-plays" never starts)
const TRAILERS: Record<string, string | null> = {
	'101': 'first-trailer',
	'102': 'second-trailer',
	'103': null,
	'104': 'never-plays',
	'105': 'embed-blocked', // (its uploader allows it on YouTube only)
	'106': 'removed'
};
// the details the page asked for (the banner's: the server says, so none)
let asked: string[] = [];

// the banner's one title (set by a test before it opens the page)
let hero: unknown[] = [];

test.beforeEach(async ({ page }) => {
	hero = [];
	asked = [];
	await serveAgain(page);
});

async function serveAgain(page: import('@playwright/test').Page): Promise<void> {
	await serve(page, {
		// (a quality list: Add's dialog opens with one)
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': () => ({
			available: true,
			source: 'open',
			region: 'US',
			hero,
			rows: [{ key: 'new_releases', service: '', service_logo: null, because: '', items: ITEMS }],
			genres: [],
			moods: []
		}),
		'discovery/related': { name: '', items: [] },
		...Object.fromEntries(
			Object.entries(TRAILERS).map(([id, video]) => [
				`discovery/movies/${id}`,
				() => (asked.push(id), { ...movie(Number(id), 'x'), genres: [], alt_titles: [], translated_titles: [], backdrop_urls: [], poster_urls: [], cast: [], credits: [], trailers: video ? [{ url: `https://www.youtube.com/watch?v=${video}`, name: null, type: 'Trailer', official: true }] : [], trailer_url: null })
			])
		)
	});
}

const card = (page: import('@playwright/test').Page) => page.locator('.preview');
const poster = (page: import('@playwright/test').Page, name: string) => page.locator('.track .card', { hasText: name }).locator('.pic');

test('a resting mouse plays the trailer, without the Trailer button, with a sound button', async ({ page }) => {
	await page.goto('/add');
	await poster(page, 'First Film').hover();
	await expect(card(page)).toHaveAttribute('aria-label', 'First Film');
	const player = card(page).locator('iframe');
	await expect(player).toHaveAttribute('src', /\/embed\/first-trailer\?.*start=0/);
	await expect(player).toHaveClass(/shown/); // (playing: shown over the still picture)
	// (and the picture under it hidden: its edge showed as a thin line below the video)
	await expect(card(page).locator('.screen img').first()).toBeHidden();
	await expect(card(page).getByRole('button', { name: '▶ Trailer', exact: true })).toHaveCount(0);
	const sound = card(page).locator('.sound');
	await expect(sound).toBeVisible();
	// the speaker turns the sound on and off, and shows what the player says
	const was = await sound.getAttribute('aria-label');
	await sound.click();
	await expect(sound).not.toHaveAttribute('aria-label', was!);
	await sound.click();
	await expect(sound).toHaveAttribute('aria-label', was!);
});

test('the card keeps its size as the trailer starts: a pointer where the button was stays on it', async ({ page }) => {
	// (it once shrank by the button's height as it started playing: a pointer resting on the
	// button was then off the card, which closed, opened again, played, shrank, ... a loop)
	const opened: string[] = [];
	page.on('request', (r) => {
		if (r.url().includes('/embed/')) opened.push(r.url());
	});
	await page.goto('/add');
	await poster(page, 'Slow Film').hover(); // (never starts: its button stays)
	const button = card(page).getByRole('button', { name: '▶ Trailer', exact: true });
	await expect(button).toBeVisible();
	const before = (await card(page).boundingBox())!;
	await page.mouse.move(2, 2);
	await expect(card(page)).toHaveCount(0);
	await poster(page, 'First Film').hover();
	await expect(card(page).locator('iframe')).toHaveClass(/shown/);
	const playing = (await card(page).boundingBox())!;
	expect(Math.abs(playing.height - before.height)).toBeLessThan(2); // (the same size, playing)
	await expect(button).toHaveCount(0); // (gone from sight and from screen readers)
	// the pointer where the button is (hidden, its room kept): the card stays open, playing
	const room = (await card(page).locator('.buttons').boundingBox())!;
	await page.mouse.move(room.x + 10, room.y + room.height - 3);
	const n = opened.length;
	await page.waitForTimeout(1500);
	await expect(card(page)).toHaveAttribute('aria-label', 'First Film');
	await expect(card(page).locator('iframe')).toHaveClass(/shown/);
	expect(opened.length).toBe(n); // (not closed and opened again)
});

test('coming back to a poster carries on from where its trailer got to', async ({ page }) => {
	await page.goto('/add');
	await poster(page, 'Second Film').hover();
	await expect(card(page).locator('iframe')).toHaveClass(/shown/);
	await page.waitForTimeout(1500); // (the fake player: ~7 s in)
	await page.mouse.move(2, 2);
	await expect(card(page)).toHaveCount(0);
	await poster(page, 'Second Film').hover();
	const src = await card(page).locator('iframe').getAttribute('src');
	expect(Number(new URL(src!).searchParams.get('start'))).toBeGreaterThanOrEqual(4);
	// another trailer starts from its own beginning
	await page.mouse.move(2, 2);
	await poster(page, 'First Film').hover();
	await expect(card(page).locator('iframe')).toHaveAttribute('src', /start=0/);
});

test('a title with no trailer: its picture, and no Trailer button', async ({ page }) => {
	await page.goto('/add');
	await poster(page, 'No Trailer Film').hover();
	await expect(card(page)).toHaveAttribute('aria-label', 'No Trailer Film');
	await expect(card(page).locator('.screen img')).toHaveAttribute('src', /still\.png/);
	await page.waitForTimeout(500); // (its details read: none to play)
	await expect(card(page).locator('iframe')).toHaveCount(0);
	await expect(card(page).getByRole('button', { name: '▶ Trailer', exact: true })).toHaveCount(0);
	await expect(card(page).locator('.sound')).toHaveCount(0);
});

test('the Trailer button shows while a trailer has not started', async ({ page }) => {
	await page.goto('/add');
	await poster(page, 'Slow Film').hover();
	await expect(card(page).locator('iframe')).toHaveAttribute('src', /never-plays/);
	await page.waitForTimeout(500);
	await expect(card(page).locator('iframe')).not.toHaveClass(/shown/);
	await expect(card(page).getByRole('button', { name: '▶ Trailer', exact: true })).toBeVisible();
});

test('the banner: a Trailer button only for a title the server says has one', async ({ page }) => {
	const banner = page.locator('.hero');
	const button = banner.getByRole('button', { name: '▶ Trailer', exact: true });
	hero = [{ ...ITEMS[2], has_trailer: false }];
	await page.goto('/add');
	await expect(banner).toContainText('No Trailer Film');
	await page.waitForTimeout(500);
	await expect(button).toHaveCount(0);
	hero = [{ ...ITEMS[0], has_trailer: true }];
	await page.goto('/add?again');
	await expect(banner).toContainText('First Film');
	await expect(button).toBeVisible();
	expect(asked).toEqual([]); // (the server told: nothing asked)
	// a server that couldn't tell (null): the page asks
	hero = [{ ...ITEMS[0], has_trailer: null }];
	await page.goto('/add?once-more');
	await expect(button).toBeVisible();
	expect(asked).toEqual(['101']);
});

test('a trailer YouTube plays only on YouTube: Watch on YouTube instead', async ({ page }) => {
	await page.goto('/add');
	await poster(page, 'Blocked Film').hover();
	await expect(card(page)).toHaveAttribute('aria-label', 'Blocked Film');
	const link = card(page).getByRole('link', { name: /Watch on YouTube/ });
	await expect(link).toHaveAttribute('href', 'https://www.youtube.com/watch?v=embed-blocked');
	await expect(link).toHaveAttribute('target', '_blank');
	await expect(card(page).locator('iframe')).toHaveCount(0); // (the picture stays)
	await expect(card(page).getByRole('button', { name: '▶ Trailer', exact: true })).toHaveCount(0);
});

test('a trailer that is gone from YouTube: no button at all', async ({ page }) => {
	await page.goto('/add');
	await poster(page, 'Removed Film').hover();
	await expect(card(page)).toHaveAttribute('aria-label', 'Removed Film');
	await page.waitForTimeout(800);
	await expect(card(page).locator('iframe')).toHaveCount(0);
	await expect(card(page).getByRole('button', { name: '▶ Trailer', exact: true })).toHaveCount(0);
	await expect(card(page).getByRole('link', { name: /Watch on YouTube/ })).toHaveCount(0);
});

test('the sound: on until you mute it, and muted for the next cards until you unmute', async ({ page }) => {
	await page.goto('/add');
	await page.getByRole('heading').first().click(); // (a click on the page: sound allowed)
	await poster(page, 'First Film').hover();
	const sound = card(page).locator('.sound');
	await expect(sound).toHaveAttribute('aria-label', 'Turn the sound off'); // (playing with sound)
	await sound.click();
	await expect(sound).toHaveAttribute('aria-label', 'Turn the sound on');
	await page.mouse.move(2, 2);
	await poster(page, 'Second Film').hover();
	await expect(card(page).locator('iframe')).toHaveClass(/shown/);
	await page.waitForTimeout(400);
	await expect(sound).toHaveAttribute('aria-label', 'Turn the sound on'); // (muted: kept)
	await sound.click();
	await page.mouse.move(2, 2);
	await poster(page, 'First Film').hover();
	await expect(card(page).locator('iframe')).toHaveClass(/shown/);
	await expect(sound).toHaveAttribute('aria-label', 'Turn the sound off'); // (unmuted: kept)
});

// the fake player's record of what the page asked of it
async function commands(page: import('@playwright/test').Page): Promise<unknown[][]> {
	const frame = page.frames().find((f) => f.url().includes('youtube-nocookie.com/embed/'));
	return frame ? await frame.evaluate(() => (window as unknown as { commands: unknown[][] }).commands) : [];
}

test("the card's player: in Fetchbox's language, captions off and at half volume, as its own settings", async ({ page }) => {
	await page.goto('/add');
	await poster(page, 'First Film').hover();
	const player = card(page).locator('iframe');
	await expect(player).toHaveClass(/shown/);
	expect(new URL((await player.getAttribute('src'))!).searchParams.get('hl')).toBe('en');
	await expect.poll(() => commands(page)).toContainEqual(['unloadModule', 'captions']);
	expect(await commands(page)).toContainEqual(['setVolume', 50]);
});

test('the banner picture is cut mostly from the bottom (heads stay in)', async ({ page }) => {
	hero = [{ ...ITEMS[2], has_trailer: false }];
	await page.goto('/add');
	const picture = page.locator('.hero .backdrop');
	await expect(picture).toHaveCount(1);
	expect(await picture.evaluate((el) => getComputedStyle(el).objectPosition)).toBe('50% 25%');
});

test("the big player (Shoji) carries on from where the card's preview got to, in Fetchbox's language", async ({ page }) => {
	hero = [{ ...ITEMS[0], has_trailer: true }];
	await page.goto('/add');
	await poster(page, 'First Film').hover();
	await expect(card(page).locator('iframe')).toHaveClass(/shown/);
	await page.waitForTimeout(1500); // (the fake player: ~7 s in)
	await page.mouse.move(2, 2);
	await expect(card(page)).toHaveCount(0);
	await page.locator('.hero').getByRole('button', { name: '▶ Trailer', exact: true }).click();
	const big = page.locator('.shoji-dialog:visible .shoji-slide-provider-video iframe');
	await expect(big).toHaveCount(1, { timeout: 10000 });
	const src = new URL((await big.getAttribute('src'))!);
	expect(src.hostname).toBe('www.youtube-nocookie.com');
	expect(src.pathname).toBe('/embed/first-trailer');
	expect(Number(src.searchParams.get('start'))).toBeGreaterThanOrEqual(4);
	expect(src.searchParams.get('hl')).toBe('en');
});

test('the banner stays on its slide while its trailer plays, and moves on after', async ({ page }) => {
	hero = [
		{ ...ITEMS[0], has_trailer: true },
		{ ...ITEMS[1], has_trailer: true }
	];
	await page.clock.install();
	await page.goto('/add');
	const banner = page.locator('.hero');
	await expect(banner).toContainText('First Film');
	await banner.getByRole('button', { name: '▶ Trailer', exact: true }).click();
	const big = page.locator('.shoji-dialog:visible');
	await expect(big.locator('.shoji-slide-provider-video iframe')).toHaveCount(1, { timeout: 10000 });
	// (the pointer off the banner, which would hold it too)
	await page.mouse.move(2, 2);
	await banner.dispatchEvent('pointerleave');
	await page.clock.runFor(10000); // (more than one turn: 8 s)
	await expect(banner).toContainText('First Film');
	await page.keyboard.press('Escape');
	await expect(big).toHaveCount(0);
	await page.clock.runFor(9000);
	await expect(banner).toContainText('Second Film');
});

test("the banner stays on its slide while a title's Add card is open, and moves on after", async ({ page }) => {
	hero = [
		{ ...ITEMS[0], has_trailer: true },
		{ ...ITEMS[1], has_trailer: true }
	];
	await page.clock.install();
	await page.goto('/add');
	const banner = page.locator('.hero');
	await expect(banner).toContainText('First Film');
	await banner.locator('.hit').click();
	const dialog = page.locator('dialog[open]');
	await expect(dialog).toHaveCount(1);
	await page.mouse.move(2, 2);
	await banner.dispatchEvent('pointerleave');
	await page.clock.runFor(10000); // (more than one turn: 8 s)
	await expect(banner).toContainText('First Film');
	await page.keyboard.press('Escape');
	await expect(dialog).toHaveCount(0);
	await page.clock.runFor(9000);
	await expect(banner).toContainText('Second Film');
});

// ---- the banner: its shape, and a trailer's frame as its picture (no TMDB key) ----

test('the banner is 16:9 at the full column width, never taller than most of the window', async ({ page }) => {
	hero = [{ ...ITEMS[2], has_trailer: false }];
	await page.setViewportSize({ width: 1600, height: 1000 });
	await page.goto('/add');
	const banner = page.locator('.hero');
	await expect(banner).toContainText('No Trailer Film');
	const column = (await page.locator('main').boundingBox())!;
	let box = (await banner.boundingBox())!;
	expect(Math.abs(box.width / box.height - 16 / 9)).toBeLessThan(0.02);
	expect(box.width).toBeGreaterThan(column.width - 40); // (the column, less its padding)
	// a short window: its height kept to 80% of it, its width the same
	await page.setViewportSize({ width: 1600, height: 600 });
	box = (await banner.boundingBox())!;
	expect(box.height).toBeLessThanOrEqual(600 * 0.8 + 1);
	expect(box.width).toBeGreaterThan(column.width - 40);
});

// a 1280x720 picture (as YouTube's frames are), drawn: black bars where asked
const frame = (bars: 'none' | 'above-below' | 'sides' | 'top-only') => {
	const scene = { none: [0, 0, 1280, 720], 'above-below': [0, 90, 1280, 540], sides: [160, 0, 960, 720], 'top-only': [0, 90, 1280, 630] }[bars];
	return `<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><rect width="1280" height="720" fill="#000"/><rect x="${scene[0]}" y="${scene[1]}" width="${scene[2]}" height="${scene[3]}" fill="#c84"/></svg>`;
};

async function bannerWith(page: import('@playwright/test').Page, video: string, missing = false): Promise<import('@playwright/test').Locator> {
	await page.route('https://i.ytimg.com/**', (route) => {
		const url = route.request().url();
		const which = /\/vi\/([\w-]+)\//.exec(url)![1] as Parameters<typeof frame>[0];
		if (missing && url.includes('/maxres')) return route.fulfill({ status: 404, body: '' });
		return route.fulfill({ status: 200, contentType: 'image/svg+xml', headers: { 'Access-Control-Allow-Origin': '*' }, body: frame(which) });
	});
	hero = [{ ...ITEMS[0], has_trailer: true, backdrop_url: `https://i.ytimg.com/vi/${video}/maxres2.jpg` }];
	await page.goto('/add');
	const picture = page.locator('.hero img.backdrop');
	await expect(picture).toHaveCount(1);
	await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);
	await page.waitForTimeout(100);
	return picture;
}
const scaleOf = (picture: import('@playwright/test').Locator) =>
	picture.evaluate((img) => {
		const m = /scale\(([\d.]+)\)/.exec((img as HTMLElement).style.transform);
		return m ? Number(m[1]) : 1;
	});

test("a trailer frame's black bars above and below are zoomed past", async ({ page }) => {
	const picture = await bannerWith(page, 'above-below');
	const s = await scaleOf(picture);
	expect(s).toBeGreaterThan(720 / 540); // (the bars: a quarter of its height)
	expect(s).toBeLessThan(1.5);
	expect(await picture.evaluate((img) => (img as HTMLElement).style.transformOrigin)).toMatch(/^50% 50%/);
});

test("a trailer frame's black bars at the sides are zoomed past", async ({ page }) => {
	const picture = await bannerWith(page, 'sides');
	expect(await scaleOf(picture)).toBeGreaterThan(1280 / 960);
});

test('a frame with no bars, or one dark edge (a dark scene, not bars): shown as it is', async ({ page }) => {
	expect(await scaleOf(await bannerWith(page, 'none'))).toBe(1);
	await page.unrouteAll({ behavior: 'ignoreErrors' });
	await serveAgain(page);
	expect(await scaleOf(await bannerWith(page, 'top-only'))).toBe(1);
});

test('a trailer with no 1280x720 frame: its 480x360 one', async ({ page }) => {
	const picture = await bannerWith(page, 'above-below', true);
	await expect(picture).toHaveAttribute('src', 'https://i.ytimg.com/vi/above-below/hq2.jpg');
});


// ---- the big player (Shoji): each trailer plays as its slide is shown ----

// YouTube's player script, stood in: players that are ready at once, play and pause when
// told, and record it (window.calls: [video id, what])
const IFRAME_API = `
window.calls = [];
window.YT = { PlayerState: { ENDED: 0, PLAYING: 1, PAUSED: 2 }, Player: class {
	constructor(el, opts) {
		this.id = opts.videoId; this.ev = opts.events || {}; this.muted = false;
		calls.push([this.id, 'made']);
		setTimeout(() => this.ev.onReady && this.ev.onReady(), 30);
	}
	playVideo() { calls.push([this.id, 'play']); this.ev.onStateChange && this.ev.onStateChange({ data: 1 }); }
	pauseVideo() { calls.push([this.id, 'pause']); this.ev.onStateChange && this.ev.onStateChange({ data: 2 }); }
	mute() { this.muted = true; } unMute() { this.muted = false; } isMuted() { return this.muted; }
	setVolume() {} unloadModule() {} destroy() { calls.push([this.id, 'destroyed']); }
} };
window.onYouTubeIframeAPIReady && window.onYouTubeIframeAPIReady();
`;

test('the big player plays each trailer as its slide is shown, and carries on with one shown again', async ({ page }) => {
	await page.route('https://www.youtube.com/iframe_api', (route) =>
		route.fulfill({ status: 200, contentType: 'text/javascript', body: IFRAME_API })
	);
	await page.route('**/api/v1/discovery/movies/101', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				...movie(101, 'x'),
				trailer_url: null,
				trailers: ['one', 'two', 'three'].map((v) => ({ url: `https://www.youtube.com/watch?v=${v}`, name: v, type: 'Trailer', official: true }))
			})
		})
	);
	hero = [{ ...ITEMS[0], has_trailer: true }];
	await page.goto('/add');
	await page.locator('.hero').getByRole('button', { name: '▶ Trailer', exact: true }).click();
	const calls = () => page.evaluate(() => (window as unknown as { calls: string[][] }).calls ?? []);
	await expect.poll(calls).toContainEqual(['one', 'play']);
	await page.keyboard.press('ArrowRight');
	await expect.poll(calls).toContainEqual(['two', 'play']);
	expect(await calls()).toContainEqual(['one', 'pause']);
	const made = (await calls()).filter(([, what]) => what === 'made').length;
	await page.keyboard.press('ArrowLeft');
	await expect.poll(async () => (await calls()).filter(([id, what]) => id === 'one' && what === 'play').length).toBe(2);
	// (the same player, carried on: not made again)
	expect((await calls()).filter(([, what]) => what === 'made').length).toBe(made);
	expect(await calls()).toContainEqual(['two', 'pause']);
});

test("a trailer YouTube won't play here: its slide says so with a link; no tab opened, the slides stay", async ({ page }) => {
	// (the stand-in player: "blocked" answers YouTube's error 150, as a label's video does)
	await page.route('https://www.youtube.com/iframe_api', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'text/javascript',
			body: IFRAME_API.replace("setTimeout(() => this.ev.onReady && this.ev.onReady(), 30);", "setTimeout(() => this.id === 'blocked' ? this.ev.onError && this.ev.onError({ data: 150 }) : this.ev.onReady && this.ev.onReady(), 30);")
		})
	);
	await page.route('**/api/v1/discovery/movies/101', (route) =>
		route.fulfill({
			status: 200,
			contentType: 'application/json',
			body: JSON.stringify({
				...movie(101, 'x'),
				trailer_url: null,
				trailers: ['one', 'blocked'].map((v) => ({ url: `https://www.youtube.com/watch?v=${v}`, name: v, type: 'Trailer', official: true }))
			})
		})
	);
	hero = [{ ...ITEMS[0], has_trailer: true }];
	let tabs = 0;
	page.context().on('page', () => tabs++);
	await page.goto('/add');
	await page.locator('.hero').getByRole('button', { name: '▶ Trailer', exact: true }).click();
	const calls = () => page.evaluate(() => (window as unknown as { calls: string[][] }).calls ?? []);
	await expect.poll(calls).toContainEqual(['one', 'play']);
	await page.keyboard.press('ArrowRight'); // (onto the one that can't play here)
	const link = page.getByRole('link', { name: /Watch on YouTube/ });
	await expect(link).toBeVisible();
	await expect(link).toHaveAttribute('href', /watch\?v=blocked/);
	await expect(page.getByText('This trailer can’t play here.')).toBeVisible();
	await page.waitForTimeout(500);
	expect(tabs).toBe(0);
	await expect(page.locator('.shoji-slide-media').first()).toBeAttached(); // (still open)
	await page.keyboard.press('ArrowLeft'); // (and back: the first plays again, nothing opened)
	await expect.poll(async () => (await calls()).filter(([id, what]) => id === 'one' && what === 'play').length).toBe(2);
	expect(tabs).toBe(0);
});

for (const [w, h, size] of [[1280, 800, 'desktop'], [360, 760, 'phone']] as const) {
	test(`the banner's status sits on the second line, after its year and rating (${size})`, async ({ page }) => {
		await page.setViewportSize({ width: w, height: h });
		const banner = page.locator('.hero');
		hero = [{ ...ITEMS[0], rating: 7.8, title_id: 't-mine', has_trailer: true }];
		await page.goto('/add');
		const line = banner.locator('.copy .facts-line');
		await expect(line.locator('.facts')).toContainText('7.8');
		await expect(line.locator('.smark.acquired')).toBeVisible();
		// one line: the status after the facts, the title alone above
		const [f, s] = await Promise.all([line.locator('.facts').boundingBox(), line.locator('.smark').boundingBox()]);
		expect(Math.abs(f!.y + f!.height / 2 - (s!.y + s!.height / 2))).toBeLessThan(4);
		expect(s!.x).toBeGreaterThan(f!.x + f!.width);
		expect(await banner.locator('.copy h3').evaluate((h) => h.nextElementSibling?.className ?? '')).toContain('facts-line');
		// the words on a desktop, the icon alone on a phone
		const wordsWide = (await line.locator('.smark .words').boundingBox())?.width ?? 0;
		expect(size === 'desktop' ? wordsWide > 20 : wordsWide <= 1).toBe(true); // (a phone's: for screen readers only)
		await expect(banner.locator('.buttons .smark')).toHaveCount(0);
	});
}

test("a poster's card: its status after its year and rating, the icon alone (its words the hover text)", async ({ page }) => {
	hero = [];
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'open', region: 'US', hero: [], rows: [{ key: 'new_releases', service: '', service_logo: null, because: '', items: [{ ...ITEMS[0], title_id: 't-mine' }, ...ITEMS.slice(1)] }], genres: [], moods: [] },
		'discovery/movies/101': { ...movie(101, 'x'), trailers: [{ url: 'https://www.youtube.com/watch?v=never-plays', name: null, type: 'Trailer', official: true }], trailer_url: null }
	});
	await page.goto('/add');
	await poster(page, 'First Film').hover();
	const line = card(page).locator('.p-body .facts-line');
	await expect(line).toContainText('2026');
	const mark = line.locator('.smark.acquired');
	await expect(mark).toBeVisible();
	await expect(mark).toHaveAttribute('title', /Have it/);
	expect((await mark.locator('.words').boundingBox())?.width ?? 0).toBeLessThanOrEqual(1);
	await expect(card(page).locator('.p-body .buttons .smark')).toHaveCount(0);
});
