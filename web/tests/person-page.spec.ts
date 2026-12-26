// A person's page (Add, ?person=<TMDB id>), opened from a title's cast: who they are, their
// movies and shows together in rows; a show's card opens Add's dialog for the show, and a
// face in that dialog's cast opens that person's page (the dialog closed). Without a TMDB
// key now: said so, not a page left loading.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const item = (kind: 'movie' | 'series', tmdb_id: number, name: string, extra: Record<string, unknown> = {}) => ({
	kind,
	tmdb_id,
	name,
	original_name: null,
	original_language: null,
	year: 2024,
	released: '2024-06-01',
	overview: `${name}: what it's about.`,
	poster_url: null,
	rating: null,
	votes: null,
	animation: null,
	backdrop_url: null,
	genre_ids: [],
	title_id: null,
	has_trailer: false,
	part: null,
	...extra
});
const person = (tmdb_id: number, name: string, rows: unknown[]) => ({
	available: true,
	source: 'tmdb',
	region: '',
	hero: [],
	genres: [],
	moods: [],
	rows,
	person: { tmdb_id, name, photo_url: null, biography: `${name} was born.`, birthday: '1970-01-02', deathday: null, place_of_birth: 'Paris', known_for: 'Acting', imdb_id: 'nm0000001' }
});
const detail = (kind: 'movie' | 'series', id: number, name: string) => ({
	...item(kind, id, name),
	genres: [],
	alt_titles: [],
	translated_titles: [],
	backdrop_urls: [],
	poster_urls: [],
	credits: [],
	trailers: [],
	trailer_url: null,
	seasons: [],
	cast: [
		{ name: 'Dee Rector', character: null, photo_url: null, tmdb_id: 9, imdb_id: null, job: 'creator' },
		{ name: 'Ann Actor', character: 'Mark', photo_url: null, tmdb_id: 7, imdb_id: null, job: null },
		{ name: 'No Tmdb', character: 'Helly', photo_url: null, tmdb_id: null, imdb_id: 'nm0000002', job: null }
	]
});
let asked: string[] = [];

test.beforeEach(async ({ page }) => {
	asked = [];
	await serve(page, {
		'quality-profiles': [
			{ id: 'p1', name: '1080p', kind: 'movie', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' },
			{ id: 'p2', name: '1080p', kind: 'series', media: 'video', ladder: [{ name: 'WEB 1080p', qualities: ['WEBDL-1080p'] }], cutoff: 'WEB 1080p' }
		],
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore/person/7': () => (
			asked.push('7'),
			person(7, 'Ann Actor', [
				{ key: 'person_library', service: '', service_logo: null, because: '', watched: false, items: [item('movie', 3, 'Mine Already', { title_id: 't3' })] },
				{ key: 'person_acting', service: '', service_logo: null, because: '', watched: false, items: [item('series', 2, 'A Show', { part: 'Mark' }), item('movie', 2, 'A Film Too', { part: 'Joe' })] }
			])
		),
		'trending/explore/person/9': () => (asked.push('9'), person(9, 'Dee Rector', [{ key: 'person_creator', service: '', service_logo: null, because: '', watched: false, items: [item('series', 2, 'A Show')] }])),
		'trending/explore/person/5': { available: false, source: '', region: '', hero: [], genres: [], moods: [], rows: [], person: null },
		'discovery/series/2': () => (asked.push('series/2'), detail('series', 2, 'A Show')),
		'discovery/movies/2': () => (asked.push('movies/2'), detail('movie', 2, 'A Film Too')),
		'discovery/related': { name: '', items: [] }
	});
});

const poster = (page: import('@playwright/test').Page, name: string) => page.locator('.track .card', { hasText: name }).locator('.pic');

test("someone's page: who they are, and their movies and shows together", async ({ page }) => {
	await page.goto('/add?person=7');
	await expect(page.getByRole('heading', { level: 1, name: 'Ann Actor' })).toBeVisible();
	await expect(page.getByText('Born Jan 2, 1970 · Paris')).toBeVisible();
	await expect(page.getByText('Ann Actor was born.')).toBeVisible();
	await expect(page.getByRole('link', { name: 'IMDb ↗' })).toHaveAttribute('href', 'https://www.imdb.com/name/nm0000001/');
	await expect(page.getByRole('heading', { name: 'In your library' })).toBeVisible();
	await expect(page.getByRole('heading', { name: 'Acting' })).toBeVisible();
	// a show and a movie with the same number: both shown (each its own card)
	await expect(poster(page, 'A Show')).toBeVisible();
	await expect(poster(page, 'A Film Too')).toBeVisible();
	// Add's search and tabs aren't this page's
	await expect(page.getByRole('tablist')).toHaveCount(0);
	// the card: who they played
	await poster(page, 'A Film Too').hover();
	await expect(page.locator('.preview')).toContainText('as Joe');
});

test("a show's card opens Add's dialog for the show; a face there opens their page", async ({ page }) => {
	await page.goto('/add?person=7');
	await poster(page, 'A Show').click();
	const dialog = page.locator('dialog[open]');
	await expect(dialog).toContainText('A Show');
	expect(asked).toContain('series/2');
	expect(asked).not.toContain('movies/2');
	// its cast first, then its creator, labelled; their face opens their page in Fetchbox
	const faces = dialog.locator('.cast .person');
	await expect(faces.nth(0)).toContainText('Ann Actor');
	await expect(faces.nth(2)).toContainText('Dee Rector');
	await expect(faces.nth(2)).toContainText('Creator');
	await expect(faces.nth(2)).toHaveAttribute('href', '/add?person=9');
	await expect(faces.nth(2)).not.toHaveAttribute('target', '_blank');
	// someone without a TMDB id: their IMDb page, as before
	await expect(faces.nth(1)).toHaveAttribute('href', 'https://www.imdb.com/name/nm0000002/');
	await expect(faces.nth(1)).toHaveAttribute('target', '_blank');
	await faces.nth(2).click();
	await expect(page).toHaveURL(/\/add\?person=9$/);
	await expect(page.getByRole('heading', { level: 1, name: 'Dee Rector' })).toBeVisible();
	await expect(page.locator('dialog[open]')).toHaveCount(0);
	await expect(page.getByRole('heading', { name: 'Created' })).toBeVisible();
	// Back: the first person's page again
	await page.goBack();
	await expect(page.getByRole('heading', { level: 1, name: 'Ann Actor' })).toBeVisible();
});

test('without a TMDB key now: said so', async ({ page }) => {
	await page.goto('/add?person=5');
	await expect(page.getByText("A person's movies and shows are listed with a TMDB key")).toBeVisible();
});
