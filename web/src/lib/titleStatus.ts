// A title's status as the server gives it (requests, a friend's Explore: GET /requests,
// /requests/library), in the words (and the icon) used everywhere, in the app's language:
// the server words it in English (Looking for episodes, Not out yet…), only its tone and
// noun are read.
import { tx } from '#lib/i18n/index.svelte.ts';
import type { S } from './api.ts';

const NOUNS: Record<string, () => string> = { episodes: () => tx.noun_episodes, albums: () => tx.noun_albums, items: () => tx.noun_items };

export function titleStatus(t: S['TitleState']): { label: string; tone: string } {
	const said = t.label.split(' ').find((w) => w in NOUNS);
	const noun = (t.tone === 'missing' || t.tone === 'waiting') && said ? NOUNS[said]() : undefined;
	const label =
		t.tone === 'acquired'
			? tx.chip_in_library
			: t.tone === 'downloading'
				? tx.chip_downloading
				: t.tone === 'unmonitored'
					? tx.chip_not_monitored
					: t.tone === 'upcoming'
						? tx.chip_not_out_yet
						: t.tone === 'waiting'
							? noun
								? tx.chip_waiting_some(noun)
								: tx.chip_waiting
							: noun
								? tx.chip_missing_some(noun)
								: tx.chip_missing;
	return { label, tone: t.tone };
}
