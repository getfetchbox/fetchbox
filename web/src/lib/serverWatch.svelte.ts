// Every open page checks the server every few seconds (/system/state): its version and
// this start of it, and an update or restart on its way. So when somebody updates
// Fetchbox (from Settings or the tray menu) everyone with a page open is told ("updating
// to 0.21.26: back in a moment"), and the page reloads by itself once it's back. A page
// that missed it (a laptop asleep) reloads fully on its next click instead, so it never
// runs an old version against a new server. The checks also say who has Fetchbox open
// (Settings asks before an update interrupts them).
import { tx } from '#lib/i18n/index.svelte.ts';

export const server = $state<{ updatingTo: string | null; restarting: boolean; away: boolean; automaticSearch: boolean; upgrades: 'off' | 'ask' | 'auto' }>({
	updatingTo: null,
	restarting: false,
	away: false,
	automaticSearch: true, // (Search automatically: off, what's missing is looked for only when asked)
	upgrades: 'off' // (Look for upgrades: off, a file you have stays as it is; ask, auto)
});

/** Whether Fetchbox is looking for something missing by itself: Search automatically is on
 *  and the item isn't one searched for only when asked (locked, or added while a media server
 *  had it). Looking for it when it is, Still to get when it isn't. */
export const looksFor = (askedOnly = false): boolean => server.automaticSearch && !askedOnly;

const EVERY_MS = 10_000;
const AWAY_EVERY_MS = 3_000; // (while it's away or on its way: back sooner)
let boot: string | null = null;
let stale = false; // the server restarted while this page wasn't looking: next click reloads
let misses = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let watching = false;
let backTo: string | null = null; // where the page goes once the restart it asked for is done

/** This page asked for a restart (a restore, an import, a settings reset): checked often
 * until the server is back, then the page reloads by itself. */
export function expectRestart(to: string | null = null) {
	backTo = to;
	server.restarting = true;
	if (watching) schedule();
}

/** The server restarted since this page loaded (an update, a restore): reload on the next click. */
export const isStale = () => stale;

/** What the banner says, or '' (nothing to say). */
export function bannerText(): string {
	if (server.updatingTo) return tx.server_updating(server.updatingTo);
	if (server.restarting || server.away) return tx.server_away;
	return '';
}

type State = { version: string; boot: string; updating_to: string | null; restarting: boolean; automatic_search?: boolean; upgrades?: 'off' | 'ask' | 'auto' };

async function check(): Promise<void> {
	timer = undefined;
	if (!watching) return;
	if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return; // (back: at once)
	const waiting = server.away || !!server.updatingTo || server.restarting;
	try {
		const r = await fetch('/api/v1/system/state', { credentials: 'same-origin', headers: { Accept: 'application/json' } });
		if (r.status === 401 || r.status === 403) return stop(); // signed out: the page handles it
		if (!r.ok) throw new Error(`HTTP ${r.status}`); // (a reverse proxy's 502 while it's down)
		const s = (await r.json()) as State;
		if (boot === null) boot = s.boot;
		else if (s.boot !== boot) {
			if (waiting) {
				if (backTo) location.href = backTo;
				else location.reload(); // back after an update or restart this page saw coming
				return;
			}
			stale = true;
		}
		misses = 0;
		server.away = false;
		server.updatingTo = s.updating_to;
		server.restarting = s.restarting;
		server.automaticSearch = s.automatic_search ?? true;
		server.upgrades = s.upgrades ?? 'off';
	} catch {
		// (twice in a row: one missed check is just a hiccup)
		if (++misses >= 2) server.away = true;
	}
	schedule();
}

function schedule() {
	clearTimeout(timer);
	const waiting = server.away || !!server.updatingTo || server.restarting;
	timer = setTimeout(() => void check(), waiting ? AWAY_EVERY_MS : EVERY_MS);
}

function visible() {
	if (document.visibilityState === 'visible' && watching) {
		clearTimeout(timer);
		void check();
	}
}

/** Start checking (signed in); returns how to stop. */
export function watchServer(): () => void {
	if (watching) return stop;
	watching = true;
	document.addEventListener('visibilitychange', visible);
	void check();
	return stop;
}

function stop() {
	watching = false;
	clearTimeout(timer);
	document.removeEventListener('visibilitychange', visible);
	server.away = false;
	server.updatingTo = null;
	server.restarting = false;
}
