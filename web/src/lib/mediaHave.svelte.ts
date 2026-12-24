// What the media server (Plex, Jellyfin, Emby) has, by "movie:438631": read once per visit
// (GET /media-servers/have; the server keeps it 10 minutes). A held title (added while the
// media server had it) shows "In Plex" while it still has it; with no media server, or one
// that no longer has it, it's Still to get. Only movies and shows (the media server's list).
import { get, type S } from './api.ts';

export const mediaHave = $state<{ app: string; ids: Set<string> }>({ app: '', ids: new Set() });
let asked = false;

function load(): void {
	if (asked) return;
	asked = true;
	Promise.all(
		(['movie', 'series'] as const).map((k) =>
			get<S['HaveOut']>('/media-servers/have', { kind: k }).then((h) => ({ k, h })).catch(() => null)
		)
	).then((all) => {
		const ids = new Set<string>();
		let app = '';
		for (const got of all) {
			if (!got) continue;
			app ||= got.h.app;
			for (const id of got.h.tmdb_ids) ids.add(`${got.k}:${id}`);
		}
		mediaHave.app = app;
		mediaHave.ids = ids;
	});
}

/** The media server has this movie or show now (read on first use: false until it's read). */
export function onServer(kind: string, tmdbId: number | null | undefined): boolean {
	if (!asked) queueMicrotask(load); // (not while the page is drawn)
	return tmdbId != null && (kind === 'movie' || kind === 'series') && mediaHave.ids.has(`${kind}:${tmdbId}`);
}
