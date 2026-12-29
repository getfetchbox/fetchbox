// An album under Yours (an artist's page): Remove… asks as removing the title does, keep its
// files or delete them too, and takes just that album off.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const BAND = 'a74b1b7f-71a5-4011-9441-d0b5e4122711';
const artist = {
	id: 't-band', kind: 'music', tmdb_id: null, imdb_id: null, tvdb_id: null, mbid: BAND, name: 'Radiohead', sort_name: 'radiohead', year: null, status: null,
	profile_id: 'p1', destination_id: null, monitor_mode: 'none', alt_titles: [], added_at: '2026-12-20T00:00:00Z', refreshed_at: null, wanted: [],
	about: {}, any_size: false, byline: '', facts: [], genres: [], overview: '', episodes: null, albums: { albums: 2, monitored: 1, acquired: 1, missing: 0 },
	items: null, available_from: null, meta: {}, etag: '"1"'
};
const album = (id: string, name: string, state: string, monitored: boolean) => ({
	id, name, mbid: `mb-${id}`, kind: 'album', release_date: '1997-05-21', cover_url: null, edition_mbid: null, editions: [], secondary_types: [],
	songs: null, tracks: [], about: null, wanted: { id: `w-${id}`, title_id: 't-band', state, monitored, next_search_at: null, last_search_at: null, etag: '"1"' }
});
const file = (id: string, w: string) => ({
	id, relative_path: `Radiohead/OK Computer/${id}.flac`, size: 30_000_000, quality: { name: 'FLAC' }, wanted_item_ids: [w], destination_id: 'd1',
	custom_format_score: 0, imported_at: '2026-12-20T00:00:00Z', link_mode: null, mediainfo: null, original_name: null, release_group: null
});

async function open(page: Page): Promise<{ url: string }[]> {
	const asked: { url: string }[] = [];
	await serve(page, {
		'titles/t-band': artist,
		'titles/t-band/albums': [album('ok', 'OK Computer', 'acquired', true), album('kid', 'Kid A', 'missing', false)],
		'titles/t-band/files': [file('f1', 'w-ok'), file('f2', 'w-ok')],
		'titles/t-band/history': { items: [], next_cursor: null },
		'titles/t-band/versions': { items: [], versions: [] },
		'titles/t-band/pictures': { automatic: null, chosen: false, current: null, options: [] },
		'titles/t-band/folder': { library_folder_id: 'd1', library_folder_name: 'Music', library_folder_path: '/m', own: false, path: '/m/Radiohead', remembered: false },
		destinations: [{ id: 'd1', name: 'Music', path: '/m', recycle: true }],
		calendar: [],
		'plugins/panels': [],
		'plugins/actions': [],
		'discovery/related-artists': [],
		'quality-profiles': [{ id: 'p1', name: 'Lossless', kind: 'music', media: 'music', ladder: [{ name: 'FLAC', qualities: ['FLAC'] }], cutoff: 'FLAC' }]
	});
	await page.route(/\/api\/v1\/titles\/t-band\/albums\/[^/?]+(\?.*)?$/, (r) => {
		asked.push({ url: r.request().method() + ' ' + new URL(r.request().url()).pathname + new URL(r.request().url()).search });
		return r.fulfill({ status: 204, body: '' });
	});
	await page.goto('/title/t-band');
	return asked;
}

// an album row's ⋯ (beside its Monitored switch)
const menuOf = (page: Page, name: string) =>
	page.getByRole('checkbox', { name: `${name} monitored` }).locator('xpath=ancestor::*[.//button[@aria-label="More actions"]][1]').getByRole('button', { name: 'More actions' });

test('Remove… on an album: keep its files, or delete them too', async ({ page }) => {
	const asked = await open(page);
	await expect(page.getByRole('button', { name: /Yours/ })).toBeVisible();
	await menuOf(page, 'OK Computer').click();
	await page.getByRole('menuitem', { name: 'Remove…' }).click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Remove OK Computer?');
	await expect(dialog).toContainText('Its 2 files stay where they are');
	await dialog.getByText('Delete its files too').click();
	await dialog.getByRole('button', { name: 'Remove and delete files' }).click();
	await expect.poll(() => asked).toEqual([{ url: 'DELETE /api/v1/titles/t-band/albums/ok?delete_files=true' }]);
	await expect(page.getByText('Removed OK Computer.')).toBeVisible();
});

test("an album that isn't yours (not wanted, nothing here): no Remove…", async ({ page }) => {
	await open(page);
	await page.getByRole('button', { name: /Albums/ }).click();
	await menuOf(page, 'Kid A').click();
	await expect(page.getByRole('menuitem', { name: 'Choose a release' })).toBeVisible();
	await expect(page.getByRole('menuitem', { name: 'Remove…' })).toHaveCount(0);
});
