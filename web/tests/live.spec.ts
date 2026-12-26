// Live updates: pages reload what they show when an event says it changed, not every few
// seconds. The stream is the browser's EventSource, replaced here by one the test drives
// (open it, send an event, drop it). Without the stream, pages ask on their old timer.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

// a stand-in EventSource: window.__live.open(), .send(event), .drop(), .gap()
const FAKE = () => {
	type ES = { url: string; readyState: number; onopen: (() => void) | null; onmessage: ((m: { data: string }) => void) | null; onerror: (() => void) | null; close: () => void };
	const all: ES[] = [];
	class FakeEventSource implements ES {
		static CONNECTING = 0;
		static OPEN = 1;
		static CLOSED = 2;
		readyState = 0;
		onopen: (() => void) | null = null;
		onmessage: ((m: { data: string }) => void) | null = null;
		onerror: (() => void) | null = null;
		constructor(public url: string) {
			all.push(this);
		}
		close() {
			this.readyState = 2;
		}
	}
	const cur = () => all.filter((e) => e.readyState !== 2).at(-1);
	(window as unknown as { EventSource: unknown }).EventSource = FakeEventSource;
	(window as unknown as { __live: unknown }).__live = {
		urls: () => all.map((e) => e.url),
		open: () => {
			const e = cur();
			if (!e) return false;
			e.readyState = 1;
			e.onopen?.();
			return true;
		},
		send: (ev: object) => cur()?.onmessage?.({ data: JSON.stringify({ id: String(Math.random()), subject: null, data: {}, ...ev }) }),
		drop: () => {
			const e = cur();
			if (e) (e.readyState = 0), e.onerror?.();
		}
	};
};

const film = {
	id: 't-1', kind: 'movie', tmdb_id: 1, imdb_id: null, tvdb_id: null, name: 'Big Film', sort_name: 'big film', year: 2020, status: 'Released',
	profile_id: 'p1', destination_id: null, monitor_mode: 'all', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null,
	wanted: [{ id: 'w1', title_id: 't-1', state: 'missing', monitored: true, next_search_at: null, last_search_at: null, etag: '"1"' }],
	about: {}, any_size: false, byline: '', facts: [], genres: [], overview: 'A big film.', minimum_availability: 'released', available_from: '2020-01-01', theatrical_date: '2020-01-01', physical_date: null,
	digital_date: '2020-01-01', episodes: null, albums: null, items: null, meta: {}, etag: '"1"'
};

/** Serve the app with the fake stream; counts the GETs of each API path. */
async function start(page: Page, api: Record<string, unknown> = {}): Promise<Map<string, number>> {
	const asked = new Map<string, number>();
	page.on('request', (r) => {
		const u = new URL(r.url());
		if (r.method() === 'GET' && u.pathname.startsWith('/api/v1/')) asked.set(u.pathname.slice(8), (asked.get(u.pathname.slice(8)) ?? 0) + 1);
	});
	await page.addInitScript(FAKE);
	await serve(page, {
		'titles/t-1': film,
		'titles/t-1/files': [],
		'titles/t-1/history': { items: [], next_cursor: null },
		'titles/t-1/versions': { items: [], versions: [] },
		'titles/t-1/pictures': { automatic: null, chosen: false, current: null, options: [] },
		'titles/t-1/folder': { library_folder_id: 'd1', library_folder_name: 'Movies', library_folder_path: '/m', own: false, path: '/m/Big Film (2020)', remembered: false },
		calendar: [],
		'plugins/panels': [],
		'plugins/actions': [],
		'discovery/related': { name: '', items: [] },
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'Bluray 1080p', qualities: ['Bluray-1080p'] }], cutoff: 'Bluray 1080p' }],
		...api
	});
	return asked;
}
const live = (page: Page, fn: string, arg?: object) => page.evaluate(([f, a]) => (window as never as Record<string, Record<string, (x?: unknown) => unknown>>).__live[f as string](a), [fn, arg] as const);
const n = (asked: Map<string, number>, path: string) => asked.get(path) ?? 0;

test('the title page: quiet while nothing changes, reloads on its own events only', async ({ page }) => {
	const asked = await start(page);
	await page.goto('/title/t-1');
	await expect(page.getByRole('heading', { name: /Big Film/ })).toBeVisible();
	await expect.poll(() => live(page, 'open')).toBe(true);
	expect(await live(page, 'urls')).toEqual(['/api/v1/events/stream?messages=true']); // (one connection)
	const first = n(asked, 'titles/t-1');
	await page.waitForTimeout(6500); // (past the old 5-second refresh)
	expect(n(asked, 'titles/t-1')).toBe(first);

	// another title's event: nothing; its own: reloaded
	await live(page, 'send', { type: 'title.updated', subject: { type: 'title', id: 't-2' } });
	await page.waitForTimeout(800);
	expect(n(asked, 'titles/t-1')).toBe(first);
	await live(page, 'send', { type: 'title.updated', subject: { type: 'title', id: 't-1' } });
	await expect.poll(() => n(asked, 'titles/t-1')).toBe(first + 1);

	// a burst (a download's events, one after another): reloaded once
	for (const type of ['download.started', 'download.completed', 'import.started', 'import.completed'])
		await live(page, 'send', { type, subject: { type: 'download', id: 'd1' } });
	await expect.poll(() => n(asked, 'titles/t-1')).toBe(first + 2);
	await page.waitForTimeout(800);
	expect(n(asked, 'titles/t-1')).toBe(first + 2);
	// a percentage: this page shows none
	await live(page, 'send', { type: 'download.progress', subject: { type: 'download', id: 'd1' } });
	await page.waitForTimeout(800);
	expect(n(asked, 'titles/t-1')).toBe(first + 2);
});

test('removed in another tab: the title page says so at once, without asking', async ({ page }) => {
	const asked = await start(page);
	await page.goto('/title/t-1');
	await expect(page.getByRole('heading', { name: /Big Film/ })).toBeVisible();
	await expect.poll(() => live(page, 'open')).toBe(true);
	const before = n(asked, 'titles/t-1');
	await live(page, 'send', { type: 'title.removed', subject: { type: 'title', id: 't-1' } });
	await expect(page.getByText("This title isn't in your library: it was removed.")).toBeVisible();
	expect(n(asked, 'titles/t-1')).toBe(before);
});

test('back after a drop: reloaded once, to catch up on what it missed', async ({ page }) => {
	const asked = await start(page);
	await page.goto('/title/t-1');
	await expect(page.getByRole('heading', { name: /Big Film/ })).toBeVisible();
	await expect.poll(() => live(page, 'open')).toBe(true);
	const before = n(asked, 'titles/t-1');
	await live(page, 'drop');
	await live(page, 'open');
	await expect.poll(() => n(asked, 'titles/t-1')).toBe(before + 1);
	// a gap the server reports: the same
	await live(page, 'send', { type: 'stream.gap' });
	await expect.poll(() => n(asked, 'titles/t-1')).toBe(before + 2);
});

test('without the stream: the old timer, as before', async ({ page }) => {
	const asked = await start(page);
	await page.goto('/title/t-1');
	await expect(page.getByRole('heading', { name: /Big Film/ })).toBeVisible();
	const first = n(asked, 'titles/t-1'); // (never opened: not live)
	await expect.poll(() => n(asked, 'titles/t-1'), { timeout: 8000 }).toBeGreaterThan(first);
});

test('the Queue: a download finishing reloads it; nothing changing, no asking', async ({ page }) => {
	const asked = await start(page, { downloads: [] });
	await page.goto('/queue');
	await expect(page.getByRole('heading', { name: 'Queue' })).toBeVisible();
	await expect.poll(() => live(page, 'open')).toBe(true);
	await page.waitForTimeout(1000);
	const first = n(asked, 'downloads');
	await page.waitForTimeout(3000); // (past the old 2-second refresh)
	expect(n(asked, 'downloads')).toBe(first);
	await live(page, 'send', { type: 'download.completed', subject: { type: 'download', id: 'd1' } });
	await expect.poll(() => n(asked, 'downloads')).toBeGreaterThan(first);
});
