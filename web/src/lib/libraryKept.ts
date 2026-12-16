// The Library's last list (its titles, and what's coming), kept while Fetchbox is open:
// going back to the Library shows it at once (refreshed behind it), so the page is as
// tall as it was and the browser puts you back where you were scrolled. A title removed
// (its page's Remove) leaves it straight away.

import type { Download, S, Title } from './api.ts';

export const libraryKept: {
	titles: Title[] | null;
	downloads: Download[];
	coming: S['CalendarEntry'][];
} = { titles: null, downloads: [], coming: [] };

export function forgetKeptTitle(id: string): void {
	if (libraryKept.titles) libraryKept.titles = libraryKept.titles.filter((t) => t.id !== id);
}
