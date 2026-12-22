// Add's search of movies and shows finds people too (a TMDB key's): a row of faces above the
// titles, each with what they're known for, opening their page; Back comes back to the
// search, people and all. No one found (or no key): no row, the titles as before. Music's
// search is its own (artists): no people asked for.
import { expect, test } from '@playwright/test';
import { serve, type Api } from './app.ts';

const movie = (tmdb_id: number, name: string) => ({
	kind: 'movie',
	tmdb_id,
	name,
	original_name: null,
	original_language: null,
	year: 2026,
	released: '2026-06-01',
	overview: `${name}: what it's about.`,
	poster_url: null,
	rating: null,
	votes: null,
	animation: null,
	backdrop_url: null,
	genre_ids: [],
	title_id: null
});
const DENIS = { tmdb_id: 137427, name: 'Denis Villeneuve', photo_url: null, known_for: 'Directing', known_titles: ['Dune', 'Arrival'] };
const OTHER = { tmdb_id: 4, name: 'Renée Villeneuve', photo_url: null, known_for: 'Sound', known_titles: ['Film'] };

function api(asked: string[], people: unknown[]): Api {
	return {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [], genres: [], moods: [] },
		'discovery/search': [movie(201, 'Villeneuve: A Life')],
		'discovery/people': (u: URL) => {
			asked.push(u.searchParams.get('q') ?? '');
			return people;
		},
		'music/find': { artists: [], songs: [], albums: [], first: 'artists', problem: null },
		'trending/explore/person/137427': {
			available: true,
			source: 'tmdb',
			region: '',
			hero: [],
			genres: [],
			moods: [],
			rows: [],
			person: { tmdb_id: 137427, name: 'Denis Villeneuve', photo_url: null, biography: 'A director.', birthday: null, deathday: null, place_of_birth: null, known_for: 'Directing', imdb_id: null }
		}
	};
}

test('people found above the titles: what each is known for; a face opens their page, Back comes back', async ({ page }) => {
	const asked: string[] = [];
	await serve(page, api(asked, [DENIS, OTHER]));
	await page.goto('/add');
	await page.getByPlaceholder(/Movie title/).fill('Villeneuve');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	await expect(page.getByRole('heading', { name: 'People' })).toBeVisible();
	const faces = page.locator('.cast .person');
	await expect(faces).toHaveCount(2);
	await expect(faces.nth(0)).toContainText('Denis Villeneuve');
	await expect(faces.nth(0)).toContainText('Directing · Dune');
	await expect(faces.nth(1)).toContainText('Film'); // (a line of work not named: their title alone)
	await expect(faces.nth(1)).not.toContainText('Sound');
	// the titles under their own heading
	await expect(page.getByRole('heading', { name: 'Movies' })).toBeVisible();
	await expect(page.locator('.result', { hasText: 'Villeneuve: A Life' })).toBeVisible();
	expect(asked).toContain('Villeneuve');

	await faces.nth(0).click();
	await expect(page).toHaveURL(/\/add\?person=137427$/);
	await expect(page.getByRole('heading', { name: 'Denis Villeneuve' })).toBeVisible();
	await page.goBack();
	await expect(page.locator('.cast .person')).toHaveCount(2);
	await expect(page.locator('.result', { hasText: 'Villeneuve: A Life' })).toBeVisible();
});

test('no one found (or no TMDB key): no row, just the titles; music asks for no people', async ({ page }) => {
	const asked: string[] = [];
	await serve(page, api(asked, []));
	await page.goto('/add');
	await page.getByPlaceholder(/Movie title/).fill('Villeneuve');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	await expect(page.locator('.result', { hasText: 'Villeneuve: A Life' })).toBeVisible();
	await expect(page.getByRole('heading', { name: 'People' })).toHaveCount(0);
	await expect(page.getByRole('heading', { name: 'Movies' })).toHaveCount(0);
	await expect(page.locator('.cast')).toHaveCount(0);

	const before = asked.length;
	await page.getByRole('tab', { name: 'Music' }).click();
	await page.getByRole('textbox', { name: 'Search' }).fill('Villeneuve');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	await expect(page.getByRole('button', { name: 'Search', exact: true })).toBeEnabled();
	await page.waitForTimeout(300);
	expect(asked.length).toBe(before);
});
