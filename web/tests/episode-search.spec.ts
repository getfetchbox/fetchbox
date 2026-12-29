// Add's search of TV finds episodes by their name too ("Ozymandias": Breaking Bad's S5 E14),
// in a row of their own; one opens its show's dialog for just that episode.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const BB = { kind: 'series', tmdb_id: 1396, name: 'Breaking Bad', year: 2008, overview: 'Walter.', poster_url: null };
const EPISODES = [
	{ name: 'Ozymandias', season: 5, episode: 14, wikidata: 'Q15015260', show: BB },
	{ name: 'Ozymandias', season: 2, episode: 5, wikidata: 'Q7', show: { ...BB, tmdb_id: 638, name: 'Once and Again', year: 1999 } }
];
const DETAIL = {
	...BB, tagline: null, rating: null, certification: null, cast: [], trailer_url: null, trailers: [], credits: [], original_name: null, original_language: null,
	released: null, votes: null, animation: null, imdb_id: null, tvdb_id: null, status: null, ended: false, runtime: null, genres: [], alt_titles: [],
	translated_titles: [], backdrop_urls: [], poster_urls: [], seasons: []
};

test('an episode by its name: its own row, and Add for just it', async ({ page }) => {
	const asked: unknown[] = [];
	await serve(page, {
		'discovery/search': [],
		'discovery/people': [],
		'discovery/episodes': (u: URL) => (u.searchParams.get('q') === 'Ozymandias' ? EPISODES : []),
		'discovery/series/1396': DETAIL,
		'discovery/related': { name: '', items: [] },
		'trending/downloadable': { movie: {}, series: {}, music: {} },
		'trending/downloadable/check': null,
		'keep/watching': [],
		'quality-profiles': [{ id: 'p1', name: '1080p', kind: 'series', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }],
		destinations: [{ id: 'd1', name: 'TV', path: '/tv', kind: 'series', recycle: true }]
	});
	// (added in the background: a job, followed)
	await page.route(/\/api\/v1\/titles\?/, (r) => {
		if (r.request().method() !== 'POST') return r.fallback();
		asked.push(r.request().postDataJSON());
		return r.fulfill({ status: 202, json: { job_id: 'j1' } });
	});
	await page.goto('/add');
	await page.getByRole('tab', { name: 'TV' }).click();
	await page.getByRole('textbox', { name: 'Search' }).fill('Ozymandias');
	await expect(page.getByRole('heading', { name: 'Episodes' })).toBeVisible();
	// (no show called that: the episodes are the answer, not "no shows found")
	await expect(page.getByText(/No .* found for/)).toHaveCount(0);
	const card = page.getByRole('button', { name: 'Add the episode Ozymandias of Breaking Bad' });
	await expect(card).toContainText('Breaking Bad · S5 E14');
	await card.click();
	const dialog = page.getByRole('dialog');
	await expect(dialog).toContainText('Breaking Bad');
	await expect(dialog).toContainText('Just S05E14');
	await expect(dialog).toContainText('(the episode picked)');
	await dialog.getByRole('button', { name: 'Add', exact: true }).click();
	await expect.poll(() => asked.length).toBe(1);
	expect(asked[0]).toMatchObject({ kind: 'series', tmdb_id: 1396, monitor_episodes: [{ season: 5, episode: 14 }] });
});

test('a show searched by its own name: no episodes row from its episodes', async ({ page }) => {
	await serve(page, {
		'discovery/search': [BB],
		'discovery/people': [],
		'discovery/episodes': []
	});
	await page.goto('/add');
	await page.getByRole('tab', { name: 'TV' }).click();
	await page.getByRole('textbox', { name: 'Search' }).fill('breaking bad');
	await expect(page.getByRole('button', { name: /Breaking Bad/ }).first()).toBeVisible();
	await expect(page.getByRole('heading', { name: 'Episodes' })).toHaveCount(0);
});
