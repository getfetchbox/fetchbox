// Live updates. One connection per tab to the server's event stream (/events/stream): a page
// reloads what it shows when something it shows changes (a download finished, a title
// removed in another tab), instead of asking every few seconds whether anything did.
//
// Missed events (a laptop asleep, the connection dropped) are caught up: the stream resumes
// from the last one this tab had, and when it can't (stream.gap), or after an outage, every
// page reloads once. A slow check stays underneath (once a minute) in case one slips by.
// Without the stream (a reverse proxy that blocks it, a key without events:read), pages ask
// on their old timer, as before.
import { session } from './session.svelte.ts';

export type LiveEvent = {
	id: string;
	type: string;
	subject: { type: string; id: string } | null;
	data: Record<string, unknown>;
};
type Sub = { patterns: string[]; on: (e: LiveEvent) => void; resync: () => void };

export const live = $state({ connected: false });

const RETRY_MS = 30_000; // (the stream refused or closed for good: try again after this)
const LINGER_MS = 5_000; // (no page listening: closed after this, not between two pages)
const subs = new Set<Sub>();
let source: EventSource | null = null;
let retry: ReturnType<typeof setTimeout> | undefined;
let linger: ReturnType<typeof setTimeout> | undefined;
let dropped = false; // (it was connected and dropped: catch up once it's back)

/** `download.*` matches `download.started`; `*` matches every one. */
export const matches = (type: string, pattern: string): boolean =>
	pattern === '*' || (pattern.endsWith('.*') ? type.startsWith(pattern.slice(0, -1)) : type === pattern);

const allowed = (): boolean => {
	const s = session.me?.scopes ?? [];
	return s.includes('*') || s.includes('events:read');
};

function resyncAll() {
	for (const s of subs) s.resync();
}

function connect() {
	clearTimeout(linger);
	if (source || retry || typeof EventSource === 'undefined' || !allowed()) return;
	const es = new EventSource('/api/v1/events/stream?messages=true');
	source = es;
	es.onopen = () => {
		live.connected = true;
		if (dropped) {
			dropped = false;
			resyncAll();
		}
	};
	es.onmessage = (m: MessageEvent<string>) => {
		let e: LiveEvent;
		try {
			e = JSON.parse(m.data) as LiveEvent;
		} catch {
			return;
		}
		if (e.type === 'stream.gap') return resyncAll();
		if (e.type === 'stream.revoked') return close(true);
		for (const s of subs) if (s.patterns.some((p) => matches(e.type, p))) s.on(e);
	};
	es.onerror = () => {
		if (live.connected) dropped = true;
		live.connected = false;
		// (the browser reconnects by itself, resuming from the last event; once it gives up,
		// a refusal or a page that isn't a stream: again later)
		if (es.readyState === EventSource.CLOSED) close(true);
	};
}

function close(later: boolean) {
	source?.close();
	source = null;
	if (live.connected) dropped = true;
	live.connected = false;
	if (later && !retry) {
		retry = setTimeout(() => {
			retry = undefined;
			if (subs.size) connect();
		}, RETRY_MS);
	}
}

type Options = {
	/** Without the stream: how often to ask (the page's old timer). */
	fallbackMs: number;
	/** With it: a check underneath anyway (default once a minute); a function is asked each
	 *  time (the Queue: sooner while something downloads, for its speeds). */
	backupMs?: number | (() => number);
	/** Which of the matching events are this page's (its title's, say). */
	when?: (e: LiveEvent) => boolean;
	/** A burst of events reloads once, this long after the first. */
	settleMs?: number;
};

/** Keep what a page shows current: `reload` runs when a matching event arrives, when the
 *  stream is back after missing some, when the tab is shown again, and on the backup check
 *  (on the old timer, without the stream). Returns the way to stop. */
export function liveReload(patterns: string[], reload: () => unknown, opts: Options): () => void {
	let pending: ReturnType<typeof setTimeout> | undefined;
	let last = Date.now();
	const run = () => {
		last = Date.now();
		reload();
	};
	const soon = () => {
		if (pending) return;
		pending = setTimeout(() => {
			pending = undefined;
			run();
		}, opts.settleMs ?? 300);
	};
	const sub: Sub = { patterns, on: (e) => (!opts.when || opts.when(e)) && soon(), resync: soon };
	subs.add(sub);
	connect();
	const tick = setInterval(() => {
		const backup = typeof opts.backupMs === 'function' ? opts.backupMs() : (opts.backupMs ?? 60_000);
		if (Date.now() - last >= (live.connected ? backup : opts.fallbackMs) - 50) run();
	}, Math.min(opts.fallbackMs, 1000));
	const back = () => {
		if (document.visibilityState === 'visible') soon();
	};
	document.addEventListener('visibilitychange', back);
	return () => {
		subs.delete(sub);
		clearInterval(tick);
		clearTimeout(pending);
		document.removeEventListener('visibilitychange', back);
		if (!subs.size) {
			clearTimeout(linger);
			linger = setTimeout(() => !subs.size && close(false), LINGER_MS);
		}
	};
}
