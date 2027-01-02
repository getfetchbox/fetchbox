// The built web app, served to a test's browser page by the test itself: its files from
// the build, the API from what the test gives (anything else: empty), and YouTube's
// player as a stand-in that tells the page what the real one does (playing, where it's
// got to, muted or not). Every other outside address is refused.
import type { Page, Route } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';
import CONFIG from './fixtures/config.json' with { type: 'json' };

const BUILD = fileURLToPath(new URL('../../src/fetchbox/static/', import.meta.url));
const TYPES: Record<string, string> = {
	'.html': 'text/html',
	'.js': 'text/javascript',
	'.css': 'text/css',
	'.json': 'application/json',
	'.svg': 'image/svg+xml',
	'.png': 'image/png',
	'.ico': 'image/x-icon',
	'.webmanifest': 'application/manifest+json',
	'.woff2': 'font/woff2'
};

export type Api = Record<string, unknown | ((url: URL) => unknown)>;

// what the app asks for on most pages, answered as a fresh install with an admin signed in
const BASE: Api = {
	'auth/me': { type: 'user', id: 'u1', name: 'admin', scopes: ['*'], via: 'session', language: 'en' },
	notices: { unread: 0, items: [] },
	'requests/summary': { requesters: 0, pending: 0, server: '' },
	'media-servers/have': { app: '', tmdb_ids: [], imdb_ids: [] },
	'plugins/kinds': [],
	downloads: [],
	'downloads/unlinked': [],
	'downloads/leftovers': [],
	imports: [],
	titles: [],
	destinations: [],
	'quality-profiles': [],
	'discovery/movies/dates': [],
	'trending/popular': (u: URL) => ({ kind: u.searchParams.get('kind'), name: '', window: 'week', source: '', note: '', items: [] }),
	'system/config': CONFIG,
	'system/status': { version: '0.0.0', started_at: '2026-01-01T00:00:00Z', uptime_seconds: 1, database: 'sqlite', schema_revision: 'x', schema_head: 'x', event_subscribers: 0, host: { name: 'test', os: 'Linux', wsl_distro: null, data_dir: '/data', downloads_root: '/data' } },
	'system/health': { status: 'ok', checked_at: '2026-01-01T00:00:00Z', checks: [] }
};

/** Serve the app on the page; `api` (paths after /api/v1/, no query) adds to or replaces BASE. */
export async function serve(page: Page, api: Api = {}): Promise<void> {
	const answers = { ...BASE, ...api };
	await page.route('**/*', async (route: Route) => {
		const url = new URL(route.request().url());
		if (url.hostname === 'fetchbox.test') {
			if (url.pathname.startsWith('/api/v1/')) {
				const path = url.pathname.slice('/api/v1/'.length);
				const a = answers[path];
				const body = await (typeof a === 'function' ? a(url) : a); // (a promise: answered when it settles)
				return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body ?? {}) });
			}
			if (url.pathname.startsWith('/api/')) return route.fulfill({ status: 404, body: '' }); // (the live events)
			return route.fulfill(await file(url.pathname));
		}
		if (url.hostname === 'www.youtube-nocookie.com' && url.pathname.startsWith('/embed/')) {
			return route.fulfill({ status: 200, contentType: 'text/html', body: PLAYER });
		}
		return route.abort(); // (posters and the rest: not needed)
	});
}

async function file(path: string): Promise<{ status: number; contentType: string; body: Buffer }> {
	const rel = normalize(decodeURIComponent(path)).replace(/^([/\\])+/, '');
	for (const p of [rel, `${rel}.html`, 'index.html']) {
		try {
			const body = await readFile(join(BUILD, p || 'index.html'));
			return { status: 200, contentType: TYPES[extname(p || 'index.html')] ?? 'application/octet-stream', body };
		} catch {
			// next
		}
	}
	return { status: 404, contentType: 'text/plain', body: Buffer.from('') };
}

// YouTube's embedded player, as far as the page can tell: it answers "listening" with
// infoDelivery messages: playing (unless its video is "never-plays"; "embed-blocked" and
// "removed" answer with YouTube's errors 150 and 100 instead), the time from its
// start= (a second every 200 ms, so tests needn't wait long), muted (it starts muted, as
// mute=1 asks), and takes the mute/unMute commands.
const PLAYER = `<!doctype html><script>
const q = new URLSearchParams(location.search);
const id = location.pathname.split('/').pop();
let t = Number(q.get('start') || 0), muted = q.get('mute') === '1', parent_ = null;
window.commands = []; // (what the page asked of it: read by the tests)
const tell = (info) => parent_ && parent.postMessage(JSON.stringify({ event: 'infoDelivery', id: 1, channel: 'widget', info }), '*');
addEventListener('message', (e) => {
	let m; try { m = JSON.parse(e.data); } catch { return; }
	if (m.event === 'listening') {
		parent_ = e.origin;
		const error = { 'embed-blocked': 150, removed: 100 }[id];
		if (error) return parent.postMessage(JSON.stringify({ event: 'onError', id: 1, channel: 'widget', info: error }), '*');
		tell({ duration: 120, muted, playerState: id === 'never-plays' ? -1 : 1, currentTime: t });
		if (id !== 'never-plays') setInterval(() => tell({ currentTime: (t += 1), playerState: 1 }), 200);
	} else if (m.event === 'command') {
		window.commands.push([m.func, ...(m.args || [])]);
	}
	if (m.event === 'command' && (m.func === 'mute' || m.func === 'unMute')) {
		muted = m.func === 'mute';
		tell({ muted });
	}
});
</script>`;

/** Add's (or Explore's) box searches everything: type the words, press Enter, and open one
 *  type's whole search (its "See all" at the end of the groups), as Add's tabs once showed. */
export async function searchType(page: Page, type: string, words: string): Promise<void> {
	await openSearch(page);
	const box = page.getByRole('textbox', { name: 'Search' }).first();
	await box.fill(words);
	await box.press('Enter');
	await toPage(page);
	const link = page.locator('.by-type button', { hasText: new RegExp(`^${type} \\(`) });
	await link.click();
	await page.locator('.see-bar').waitFor();
}

/** The top bar's search box, ready to type in (narrower screens and phones: its 🔍 first). */
export async function openSearch(page: Page): Promise<void> {
	const box = page.getByRole('textbox', { name: 'Search' }).first();
	const open = page.getByRole('button', { name: 'Open search' });
	await box.or(open).first().waitFor(); // (the top bar shown: signed in)
	if (!(await box.isVisible())) await open.click();
	await box.waitFor();
}

/** After Enter: a phone's search screen shows the results itself; "See all results" for
 *  the page's (Add's, Explore's). Elsewhere, nothing to do. */
export async function toPage(page: Page): Promise<void> {
	const sheet = page.locator('.ts.sheet');
	if (!(await sheet.isVisible())) return;
	await sheet.getByRole('button', { name: 'See all results ›' }).click();
	await sheet.waitFor({ state: 'detached' });
}
