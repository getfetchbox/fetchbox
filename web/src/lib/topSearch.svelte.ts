// The one search box, in the top bar (every page): its words, shared with the pages that
// show a search's results in full (Add; Explore for someone who asks for things).
//
// - `go` counts searches made (Enter, a past search chosen, "See all results"): the page
//   showing results searches each one once (`done` is the last it searched).
// - `pick`: one of the dropdown's results clicked on another page: that page opens its
//   Add (or Request) dialog for it, the search's results behind.
import type { S } from './api.ts';

export type Pick =
	| { what: 'title'; r: S['TitleSummary'] }
	| { what: 'episode'; e: S['EpisodeHitOut'] }
	| { what: 'artist'; a: S['ArtistFound'] }
	| { what: 'song'; s: S['SongHit'] }
	| { what: 'album'; a: S['RecordHit'] }
	| { what: 'plugin'; kind: string; hit: S['HitOut'] };

export const topSearch = $state({
	q: '',
	go: 0,
	done: 0,
	pick: null as Pick | null,
	focus: 0 // (asked to be focused: "/", Ctrl+K)
});

/** A search made: the page showing results searches it. */
export function searchNow(q: string): void {
	topSearch.q = q;
	topSearch.go++;
}
