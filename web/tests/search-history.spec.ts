// Add's search box (above its tabs: it searches everything) lists your past searches, one
// list for every type (kept with your account): all of them as it gets the focus, those
// with the words typed so far after; one chosen searches again; ↑ ↓ and Enter pick one, Esc
// closes; ✕ forgets one, Clear all. A search is remembered on Enter (or one chosen), once.
import { expect, test, type Page } from '@playwright/test';
import { openSearch, serve } from './app.ts';

const movie = (tmdb_id: number, name: string) => ({
	kind: 'movie', tmdb_id, name, original_name: null, original_language: null, year: 2021, released: '2021-09-15',
	overview: `${name}: what it's about.`, poster_url: null, rating: null, votes: null, animation: null, backdrop_url: null, genre_ids: [], title_id: null
});
const COMIC = { id: 'comics', levels: ['issue'], name: 'Comic', plugin: 'comics', plural: 'Comics', qualities: ['CBZ'], sized: false, sizes: {} };

async function open(page: Page) {
	const kept: Record<string, string[]> = { all: ['Dune', 'Arrival', 'Blade Runner'] };
	const sent: { method: string; kind: string; q: string | null }[] = [];
	const asked: string[] = [];
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [], genres: [], moods: [] },
		'discovery/people': [],
		'plugins/kinds': [COMIC],
		'plugins/kinds/comics/search': [],
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		'discovery/search': (u: URL) => {
			const q = u.searchParams.get('q') ?? '';
			if (u.searchParams.get('kind') !== 'movie') return [];
			asked.push(q);
			return [movie(q.length, q)];
		}
	});
	await page.route('**/api/v1/auth/me/searches**', (r) => {
		const u = new URL(r.request().url());
		const method = r.request().method();
		const body = method === 'POST' ? r.request().postDataJSON() : null;
		const kind = body?.kind ?? u.searchParams.get('kind') ?? '';
		const q = body?.q ?? u.searchParams.get('q');
		if (method !== 'GET') sent.push({ method, kind, q });
		if (method === 'POST') kept[kind] = [q, ...(kept[kind] ?? []).filter((x) => x.toLowerCase() !== q.toLowerCase())];
		if (method === 'DELETE') kept[kind] = q === null ? [] : (kept[kind] ?? []).filter((x) => x !== q);
		return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(kept[kind] ?? []) });
	});
	await page.goto('/add');
	return { sent, asked, box: page.getByRole('textbox', { name: 'Search' }), list: page.getByRole('listbox', { name: 'Recent searches' }) };
}

test('past searches listed as the box gets the focus; one chosen searches again', async ({ page }) => {
	const { sent, asked, box, list } = await open(page);
	await expect(list).toHaveCount(0);
	await box.focus();
	await expect(list.locator('.again')).toHaveText(['Dune', 'Arrival', 'Blade Runner']);
	await list.getByRole('option', { name: 'Arrival' }).getByRole('button', { name: 'Arrival', exact: true }).click();
	await expect(box).toHaveValue('Arrival');
	await expect.poll(() => asked.includes('Arrival')).toBe(true);
	await expect(list).toHaveCount(0); // (closed once chosen)
	await expect.poll(() => sent).toContainEqual({ method: 'POST', kind: 'all', q: 'Arrival' });
	// typed words: only those with them (not the very words typed)
	await box.fill('');
	await box.pressSequentially('run');
	await expect(list.locator('.again')).toHaveText(['Blade Runner']);
});

test('the keys: ↓ ↑ move, Enter picks, Esc closes; Enter with no pick searches what was typed', async ({ page }) => {
	const { sent, asked, box, list } = await open(page);
	await box.focus();
	await box.press('ArrowDown');
	await box.press('ArrowDown');
	await expect(list.getByRole('option', { selected: true })).toContainText('Arrival');
	await box.press('ArrowUp');
	await expect(list.getByRole('option', { selected: true })).toContainText('Dune');
	await box.press('Escape');
	await expect(list).toHaveCount(0);
	await box.press('ArrowDown');
	await box.press('Enter');
	await expect(box).toHaveValue('Dune');
	await expect.poll(() => asked.includes('Dune')).toBe(true);
	await box.fill('the matrix');
	await box.press('Enter');
	await expect.poll(() => sent).toContainEqual({ method: 'POST', kind: 'all', q: 'the matrix' });
	await box.fill('');
	await box.blur();
	await box.focus();
	await expect(list.locator('.again').first()).toHaveText('the matrix');
});

test('✕ forgets one; Clear forgets them all', async ({ page }) => {
	const { sent, box, list } = await open(page);
	await box.focus();
	await list.getByRole('button', { name: 'Forget “Arrival”' }).click();
	await expect(list.locator('.again')).toHaveText(['Dune', 'Blade Runner']);
	await expect(box).toBeFocused(); // (the list stays open)
	expect(sent).toContainEqual({ method: 'DELETE', kind: 'all', q: 'Arrival' });
	await page.getByRole('button', { name: 'Clear recent searches' }).click();
	await expect(list).toHaveCount(0);
	expect(sent).toContainEqual({ method: 'DELETE', kind: 'all', q: null });
});

test('nothing searched as you type: Enter searches, remembered once', async ({ page }) => {
	const { sent, asked, box } = await open(page);
	await box.pressSequentially('Heat');
	await page.waitForTimeout(600);
	expect(asked).toEqual([]); // (typing alone asks nothing)
	await box.press('Enter');
	await expect.poll(() => asked).toEqual(['Heat']);
	await page.locator('.result', { hasText: 'Heat' }).first().click();
	await expect.poll(() => sent).toContainEqual({ method: 'POST', kind: 'all', q: 'Heat' });
	expect(sent.filter((s) => s.method === 'POST' && s.q !== 'Heat')).toEqual([]); // (not each word on the way)
});

test("one list whatever tab is shown (a plugin's too); at phone width it stays on the screen", async ({ page }) => {
	await page.setViewportSize({ width: 360, height: 800 });
	const { list, box } = await open(page);
	await page.getByRole('tab', { name: 'Comic' }).click();
	await expect(page.locator('input[aria-label="Search"]')).toHaveCount(1); // (one box, the top bar's: the plugin's own not shown)
	await openSearch(page); // (a phone: the search over the page)
	await box.focus();
	await expect(list.locator('.again')).toHaveText(['Dune', 'Arrival', 'Blade Runner']);
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide).toBeLessThanOrEqual(0);
	const b = (await list.boundingBox())!;
	expect(b.x).toBeGreaterThanOrEqual(0);
	expect(b.x + b.width).toBeLessThanOrEqual(360);
	void box;
});
