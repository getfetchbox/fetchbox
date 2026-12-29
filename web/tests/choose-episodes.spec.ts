// A show's episodes, ticked in Add's dialog (Download: Choose episodes): chosen from a show
// searched for, all ticked to start; from an episode searched for, just it. A season's box
// ticks or unticks all of it (– when some); all of them is the whole show (new episodes
// too); none can't be added. What's sent is exactly what's ticked.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const BB = { kind: 'series', tmdb_id: 1396, name: 'Breaking Bad', year: 2008, overview: 'Walter.', poster_url: null };
const ep = (season: number, number: number) => ({ season, number, name: `Ep ${season}.${number}`, air_date: '2010-01-01', overview: '', runtime: 47, still_url: null });
const DETAIL = {
	...BB, tagline: null, rating: null, certification: null, cast: [], trailer_url: null, trailers: [], credits: [], original_name: null, original_language: null,
	released: null, votes: null, animation: null, imdb_id: null, tvdb_id: null, status: null, ended: true, runtime: 47, genres: [], alt_titles: [],
	translated_titles: [], backdrop_urls: [], poster_urls: [],
	seasons: [
		{ number: 1, name: 'Season 1', episodes: [ep(1, 1), ep(1, 2), ep(1, 3)] },
		{ number: 2, name: 'Season 2', episodes: [ep(2, 1), ep(2, 2)] }
	]
};

async function open(page: Page, from: 'show' | 'episode'): Promise<Record<string, unknown>[]> {
	const sent: Record<string, unknown>[] = [];
	await serve(page, {
		'discovery/search': from === 'show' ? [BB] : [],
		'discovery/people': [],
		'discovery/episodes': from === 'episode' ? [{ name: 'Ep 2.1', season: 2, episode: 1, wikidata: 'Q1', show: BB }] : [],
		'discovery/series/1396': DETAIL,
		'discovery/related': { name: '', items: [] },
		'trending/downloadable': { movie: {}, series: {}, music: {} },
		'trending/downloadable/check': null,
		'keep/watching': [],
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'series', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		destinations: [{ id: 'd1', name: 'TV', path: '/tv', kind: 'series', recycle: true }]
	});
	await page.route(/\/api\/v1\/titles\?/, (r) => (r.request().method() === 'POST' ? (sent.push(r.request().postDataJSON()), r.fulfill({ status: 202, json: { job_id: 'j1' } })) : r.fallback()));
	await page.goto('/add');
	await page.getByRole('tab', { name: 'TV' }).click();
	await page.getByRole('textbox', { name: 'Search' }).fill(from === 'show' ? 'breaking bad' : 'Ep 2.1');
	if (from === 'show') await page.getByRole('button', { name: /Breaking Bad/ }).first().click();
	else await page.getByRole('button', { name: 'Add the episode Ep 2.1 of Breaking Bad' }).click();
	await expect(page.getByRole('dialog')).toContainText('Breaking Bad');
	return sent;
}
const list = (page: Page) => page.getByRole('group', { name: /^Episodes of Breaking Bad/ });
const season = (page: Page, n: number) => list(page).getByRole('checkbox', { name: `Season ${n}`, exact: true });
const box = (page: Page, s: number, e: number) => list(page).getByRole('checkbox', { name: `${e}. Ep ${s}.${e}` });
async function choose(page: Page) {
	await page.getByRole('dialog').locator('summary').click();
	await page.getByRole('dialog').getByRole('combobox', { name: 'Download' }).selectOption({ label: 'Choose episodes' });
}

test('from a show: all ticked to start (the whole show); a season unticked, the rest', async ({ page }) => {
	const sent = await open(page, 'show');
	await choose(page);
	await expect(season(page, 1)).toBeChecked();
	await expect(season(page, 2)).toBeChecked();
	await expect(page.getByRole('dialog')).toContainText('the whole show is downloaded, new episodes too');
	await season(page, 2).uncheck();
	// some of everything: Select all says how many; season 2's open to show none ticked
	await expect(list(page).getByRole('checkbox', { name: '3 selected' })).toHaveJSProperty('indeterminate', true);
	await expect(page.getByRole('dialog')).toContainText('Only the episodes ticked are downloaded');
	await page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0].monitor_episodes).toEqual([{ season: 1, episode: 1 }, { season: 1, episode: 2 }, { season: 1, episode: 3 }]);
	expect(sent[0].monitor_mode).toBeUndefined();
});

test('every episode ticked: the whole show, new episodes too', async ({ page }) => {
	const sent = await open(page, 'show');
	await choose(page);
	await page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0]).toMatchObject({ monitor_mode: 'all' });
	expect(sent[0].monitor_episodes).toBeUndefined();
});

test('none ticked: Add waits, and says why', async ({ page }) => {
	await open(page, 'show');
	await choose(page);
	await list(page).getByRole('checkbox', { name: 'Select all' }).uncheck();
	await expect(page.getByRole('dialog')).toContainText('Tick at least one episode to add.');
	await expect(page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true })).toBeDisabled();
});

test('from an episode searched for: just it ticked (its season open, – on it); more from another season', async ({ page }) => {
	const sent = await open(page, 'episode');
	await expect(page.getByRole('dialog')).toContainText('Just S02E01');
	await expect(season(page, 2)).toHaveJSProperty('indeterminate', true);
	await expect(box(page, 2, 1)).toBeChecked();
	await expect(box(page, 2, 2)).not.toBeChecked();
	// season 1: closed (none ticked); opened, one ticked
	await list(page).getByRole('button', { name: /0 of 3/ }).click();
	await box(page, 1, 3).check();
	await expect(page.getByRole('dialog')).toContainText('2 episodes');
	await page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => sent.length).toBe(1);
	expect(sent[0].monitor_episodes).toEqual([{ season: 1, episode: 3 }, { season: 2, episode: 1 }]);
});
