// Searching everything at once (Add's box above its tabs, Explore's): how well a name
// answers the words, and which type's group goes first. The same rules on both pages.

/** A name's words, to compare: any script's letters and digits, no accents, no leading
 *  "The", "A" or "An" ("The Matrix" is "matrix"). */
export function wordsOf(text: string): string {
	return text
		.normalize('NFKD')
		.replace(/[̀-ͯ]/g, '')
		.toLowerCase()
		.replace(/[^\p{L}\p{N}]+/gu, ' ')
		.trim()
		.replace(/^(the|a|an) /, '');
}

/** How well one of the names answers the words: 3 the same, 2 starting with them, 1 every
 *  word in it, 0 not (a loose match: left out of the groups, "See all" still has it). */
export function matchOf(query: string, ...names: (string | null | undefined)[]): number {
	const k = wordsOf(query);
	const words = k.split(' ').filter(Boolean);
	if (!words.length) return 0;
	let best = 0;
	for (const n of names) {
		if (!n) continue;
		const m = wordsOf(n);
		best = Math.max(best, m === k ? 3 : m.startsWith(k) ? 2 : words.every((w) => m.includes(w)) ? 1 : 0);
	}
	return best;
}

/** A group's place: its best match among its first few, the higher in its list the better
 *  (0: nothing in it answers the words). */
export function bestOf(scores: number[]): number {
	return Math.max(0, ...scores.slice(0, 5).map((m, i) => (m ? m * 100 - i : 0)));
}

/** The groups that have something to show, the best answer first (a tie keeps the order
 *  given: Movies, TV shows, Music, then each plugin type). `score` -1: nothing to show. */
export function rankGroups(groups: { key: string; score: number }[]): string[] {
	return groups
		.filter((g) => g.score >= 0)
		.sort((a, b) => b.score - a.score)
		.map((g) => g.key);
}

/** What's on screen never moves: the order is settled once movies, shows and music's songs
 *  have answered (the quick ones: everything in them takes its place by how well it
 *  matches), or after this long at most; a group answering later (music's artists, a
 *  plugin's, episodes, subjects) goes below what's shown, never above it. */
export const SETTLE_MS = 3000;
export function settledOrder(placed: string[] | null, ranked: string[]): string[] {
	if (!placed) return ranked;
	return [...placed.filter((g) => ranked.includes(g)), ...ranked.filter((g) => !placed.includes(g))];
}

/** How many of each type a group shows ("See all" has the rest). */
export const GROUP_SHOWN = 3;

/** (only a list counts: anything else a server says, none) */
export function listOf<T>(got: unknown): T[] {
	return Array.isArray(got) ? (got as T[]) : [];
}

/** Music's answer with its lists always lists (anything else: none). */
export function musicOf<T extends { artists: unknown[]; songs: unknown[]; albums: unknown[]; first: string; photos: boolean; problem: string | null }>(got: unknown, none: T): T {
	if (!got || typeof got !== 'object') return none;
	const g = got as Partial<T>;
	return { ...none, ...g, artists: listOf(g.artists), songs: listOf(g.songs), albums: listOf(g.albums) } as T;
}
