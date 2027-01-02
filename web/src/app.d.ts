// See https://svelte.dev/docs/kit/types#app.d.ts
declare global {
	namespace App {
		// Shallow history entries (Back undoes them, the address stays): a window open, an
		// Explore genre or mood page open, where the Add page was (its tab, its search)
		interface PageState {
			modal?: string; // the open window's (lib/modalHistory)
			tile?: { kind: string; key: string }; // ExploreRows' genre or mood page
			place?: string; // ExploreRows' rows on this history entry (where they were left)
			add?: { kind: string; plugin: string | null; q: string; all?: boolean; tabKind?: string; tabPlugin?: string | null }; // the Add page (all: its search of everything; the tab to go back to)
			seeAll?: string; // Add's search of everything: one type's group opened in place
		}
	}
}

export {};
