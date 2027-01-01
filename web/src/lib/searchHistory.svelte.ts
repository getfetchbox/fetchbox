// What you searched for on Add, by type (kept with your account: the same on your phone and
// computer), newest first. Read once a type's box is used; a search, remembered at once
// here and on the server after (a server that can't: still shown until the page reloads).
import { del, get, post } from './api.ts';

export const searches: Record<string, string[]> = $state({});
const reading = new Set<string>();

/** A type's searches, read from the server (once). */
export function loadSearches(kind: string): void {
	if (kind in searches || reading.has(kind)) return;
	reading.add(kind);
	get<string[]>('/auth/me/searches', { kind })
		.then((got) => (searches[kind] = words(got)))
		.catch(() => (searches[kind] = []))
		.finally(() => reading.delete(kind));
}

/** (only a list of words counts: anything else the server says, none) */
const words = (got: unknown): string[] => (Array.isArray(got) ? got.filter((x): x is string => typeof x === 'string') : []);

/** A search made (Enter, or one of its results chosen): first, once. */
export function rememberSearch(kind: string, q: string): void {
	const text = q.trim();
	if (!text) return;
	const low = text.toLowerCase();
	searches[kind] = [text, ...(searches[kind] ?? []).filter((x) => x.toLowerCase() !== low)].slice(0, 10);
	post<string[]>('/auth/me/searches', { kind, q: text })
		.then((got) => Array.isArray(got) && (searches[kind] = words(got)))
		.catch(() => {});
}

/** One forgotten, or (no words) all of a type's. */
export function forgetSearch(kind: string, q?: string): void {
	searches[kind] = q === undefined ? [] : (searches[kind] ?? []).filter((x) => x.toLowerCase() !== q.toLowerCase());
	del('/auth/me/searches', q === undefined ? { kind } : { kind, q }).catch(() => {});
}
