// A new search (Enter: the box searches everything) clears the last one's groups at once
// ("Searching…" until its own come), so what shows is never another search's; the same
// words again (spaces and capitals aside) keep them while they're asked again. Add, its
// music, and Discover (someone who asks for things).
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

const movie = (tmdb_id: number, name: string) => ({
	kind: 'movie',
	tmdb_id,
	name,
	original_name: null,
	original_language: null,
	year: 2021,
	released: '2021-09-15',
	overview: `${name}: what it's about.`,
	poster_url: null,
	rating: null,
	votes: null,
	animation: null,
	backdrop_url: null,
	genre_ids: [],
	title_id: null
});
const artist = (mbid: string, name: string) => ({ mbid, name, sort_name: name, type: 'Group', country: 'GB', disambiguation: '', begin_year: 1990, in_library: null, picture: null });

// each search held until the test lets it answer (every request for those words)
function held() {
	const waiting = new Map<string, (() => void)[]>();
	return {
		answer: (q: string) => {
			const key = q.trim().toLowerCase();
			for (const done of waiting.get(key) ?? []) done();
			waiting.delete(key);
		},
		wait: (q: string) =>
			new Promise<void>((done) => {
				const key = q.trim().toLowerCase();
				waiting.set(key, [...(waiting.get(key) ?? []), done]);
			})
	};
}
const go = async (page: import('@playwright/test').Page, words: string) => {
	const box = page.getByRole('textbox', { name: 'Search' }).first();
	await box.fill(words);
	await box.press('Enter');
};

const BASE = {
	'trending/kinds': [
		{ id: 'movie', name: 'Movies', popular: '', popular_windows: true },
		{ id: 'music', name: 'Music', popular: '', popular_windows: true }
	],
	'trending/explore': { available: true, source: 'tmdb', region: 'US', hero: [], rows: [], genres: [], moods: [] },
	'discovery/people': []
};

test("Add: other words clear the last results at once; the same words keep them", async ({ page }) => {
	const h = held();
	const asked: string[] = [];
	await serve(page, {
		...BASE,
		'discovery/search': async (u: URL) => {
			const q = u.searchParams.get('q') ?? '';
			if (u.searchParams.get('kind') !== 'movie') return [];
			asked.push(q);
			await h.wait(q);
			return [movie(q.toLowerCase().includes('dune') ? 1 : 2, q.toLowerCase().includes('dune') ? 'Dune' : 'Arrival')];
		}
	});
	await page.goto('/add');
	const result = (name: string) => page.locator('.result', { hasText: name });
	await go(page, 'dune');
	await expect.poll(() => asked.includes('dune')).toBe(true);
	await expect(page.locator('.searching')).toHaveText('Searching…');
	h.answer('dune');
	await expect(result('Dune')).toBeVisible();

	// other words: Dune's gone at once, "Searching…" until Arrival's come (never the
	// Trending rows meanwhile)
	await go(page, 'arrival');
	await expect.poll(() => asked.includes('arrival')).toBe(true);
	await expect(result('Dune')).toHaveCount(0);
	await expect(page.locator('.searching')).toHaveText('Searching…');
	await expect(page.getByRole('tab')).toHaveCount(0); // (the tabs stay away)
	h.answer('arrival');
	await expect(result('Arrival')).toBeVisible();
	await expect(page.locator('.searching')).toHaveCount(0);

	// the same words (capitals and spaces aside): Arrival stays while it's asked again
	await go(page, '  ARRIVAL ');
	await expect.poll(() => asked.filter((q) => q.trim().toLowerCase() === 'arrival').length).toBe(2);
	await page.waitForTimeout(300);
	await expect(result('Arrival')).toBeVisible();
	await expect(page.locator('.searching')).toHaveCount(0);
	h.answer('ARRIVAL');
});

test("Add's music: other words clear; the same words again keep the results", async ({ page }) => {
	const h = held();
	const asked: string[] = [];
	await serve(page, {
		...BASE,
		'music/find': async (u: URL) => {
			const q = u.searchParams.get('q') ?? '';
			asked.push(`${q}:${u.searchParams.get('part')}`);
			await h.wait(q);
			return { artists: [artist(q === 'blur' ? 'a-1' : 'a-2', q === 'blur' ? 'Blur' : 'Oasis')], songs: [], albums: [], first: 'artists', problem: null };
		},
		'music/artist-photos': { photos: {} }
	});
	await page.goto('/add');
	await go(page, 'blur');
	// (its two parts asked side by side: songs and albums, artists)
	await expect.poll(() => asked.sort()).toEqual(['blur:artists', 'blur:songs']);
	h.answer('blur');
	await expect(page.locator('.result', { hasText: 'Blur' })).toBeVisible();
	await go(page, 'blur'); // the same words: Blur stays while asked again
	await expect.poll(() => asked.length).toBe(4);
	await expect(page.locator('.result', { hasText: 'Blur' })).toBeVisible();
	h.answer('blur');
	await go(page, 'oasis');
	await expect.poll(() => asked.some((q) => q.startsWith('oasis'))).toBe(true);
	await expect(page.locator('.result', { hasText: 'Blur' })).toHaveCount(0);
	await expect(page.locator('.searching')).toBeVisible();
	h.answer('oasis');
	await expect(page.locator('.result', { hasText: 'Oasis' })).toBeVisible();
});

test('Discover (someone who asks for things): the same, other words clear at once', async ({ page }) => {
	const h = held();
	const asked: string[] = [];
	await serve(page, {
		...BASE,
		'auth/me': { type: 'user', id: 'u2', name: 'sam', scopes: ['requests:write', 'discovery:read'], via: 'session', language: 'en' },
		'requests/options': { kinds: ['movie', 'series', 'music'], plugin_kinds: [], keep_forever: true, keep_days: [], profiles: [], default_profiles: {}, series_mode: 'all', minimum_availability: 'released', server_app: 'Plex' },
		'requests/mine': [],
		'requests/library': [],
		'requests/have': { app: 'Plex', tmdb_ids: [] },
		'requests/music-find': { artists: [], songs: [], albums: [], first: 'songs', problem: null },
		'discovery/search': async (u: URL) => {
			const q = u.searchParams.get('q') ?? '';
			if (u.searchParams.get('kind') !== 'movie') return [];
			asked.push(q);
			await h.wait(q);
			return [movie(q === 'dune' ? 1 : 2, q === 'dune' ? 'Dune' : 'Arrival')];
		}
	});
	await page.goto('/explore');
	const titled = (name: string) => page.locator('.results', { hasText: name });
	await go(page, 'dune');
	await expect.poll(() => asked.includes('dune')).toBe(true);
	h.answer('dune');
	await expect(titled('Dune')).toBeVisible();
	await go(page, 'arrival');
	await expect.poll(() => asked.includes('arrival')).toBe(true);
	await expect(titled('Dune')).toHaveCount(0);
	await expect(page.locator('.searching')).toBeVisible();
	h.answer('arrival');
	await expect(titled('Arrival')).toBeVisible();
	await expect(page.locator('.searching')).toHaveCount(0);
});
