// The Library page's order (its Sort: newest added, name, year, leaving soonest), one place
// for every list that shows the library as the Library page does (Add's "In your library"
// row): the same titles in the same order. The choice is remembered on this device.
import { get, type S, type Title } from './api.ts';

export type LibrarySort = 'added' | 'name' | 'year' | 'left';
const KEY = 'fb-library-sort';
const SORTS: LibrarySort[] = ['added', 'name', 'year', 'left'];

export function storedSort(): LibrarySort {
	try {
		const s = localStorage.getItem(KEY) as LibrarySort | null;
		return s && SORTS.includes(s) ? s : 'added';
	} catch {
		return 'added';
	}
}

export function storeSort(sort: LibrarySort) {
	try {
		localStorage.setItem(KEY, sort);
	} catch {
		// no storage: it just isn't remembered
	}
}

export const byName = (a: Title, b: Title) => (a.sort_name || a.name || '').localeCompare(b.sort_name || b.name || '');

// ``timeLeft``: how long each is kept (leaving soonest first), for Sort: leaving soonest
export function sortTitles(list: Title[], sort: LibrarySort, timeLeft: (t: Title) => number): Title[] {
	return [...list].sort((a, b) =>
		sort === 'left'
			? timeLeft(a) - timeLeft(b) || byName(a, b)
			: sort === 'name'
				? byName(a, b)
				: sort === 'year'
					? (b.year ?? 0) - (a.year ?? 0) || byName(a, b)
					: (b.added_at ?? '').localeCompare(a.added_at ?? '')
	);
}

// What friends and family asked for (approved): whose, and how long it's kept. A title is
// kept until the last of its requests ends (or for good).
export type Asked = { who: string[]; until: number | null; forever: boolean; watched: boolean };

export async function loadAsked(): Promise<Map<string, Asked>> {
	const rows = await get<S['RequestOut'][]>('/requests', { state: 'approved' }).catch(() => [] as S['RequestOut'][]);
	const out = new Map<string, Asked>();
	for (const r of rows) {
		if (!r.title_id || r.owned_before) continue;
		const a = out.get(r.title_id) ?? { who: [], until: null, forever: false, watched: false };
		if (!a.who.includes(r.user)) a.who.push(r.user);
		if (r.keep === 'forever') a.forever = true;
		else if (r.expires_at) a.until = Math.max(a.until ?? 0, Date.parse(r.expires_at));
		else if (r.keep === 'watched') a.watched = true;
		out.set(r.title_id, a);
	}
	return out;
}

// Titles you keep only for a while (until watched, some days): when the first of each is
// deleted
export async function loadLeaving(): Promise<Map<string, number>> {
	const rows = await get<S['LeavingOut'][]>('/keep/leaving').catch(() => [] as S['LeavingOut'][]);
	return new Map(rows.map((r) => [r.title_id, Date.parse(r.expires_at)]));
}

// soonest to leave first; then until watched; kept and not requested last
export function timeLeftOf(asked: Map<string, Asked>, mine: Map<string, number>) {
	return (t: Title) => {
		const a = asked.get(t.id);
		const own = mine.get(t.id) ?? Number.MAX_SAFE_INTEGER;
		if (!a || a.forever) return own;
		return Math.min(own, a.until !== null && !a.watched ? a.until : Number.MAX_SAFE_INTEGER - 1);
	};
}
