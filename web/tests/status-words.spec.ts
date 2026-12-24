// Statuses say what's true, the same words and icons everywhere: Have it, Downloading,
// Looking for it (out, monitored, Fetchbox searches for it by itself), Still to get (the
// same, but searched for only when asked: Search automatically off, or locked/held), Not
// out yet, Not monitored. The Library's posters and filter, and the calendar and its key.
// One meaning per colour: green you have it, blue Fetchbox is on it, orange your move, grey
// nothing to do yet.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const wanted = (state: string, extra: object = {}) => ({ state, monitored: true, asked_only: false, ...extra });
const movie = (id: string, name: string, w: object) => ({
	id, kind: 'movie', tmdb_id: null, name, year: 2020, wanted: [w], episodes: null, albums: null, items: null,
	available_from: null, added_at: '2026-01-01T00:00:00Z', poster_url: null
});
const show = (id: string, name: string, episodes: object) => ({
	id, kind: 'series', tmdb_id: null, name, year: 2020, wanted: [], episodes, albums: null, items: null,
	available_from: null, added_at: '2026-01-01T00:00:00Z', poster_url: null
});
const TITLES = [
	movie('t-have', 'Have Film', wanted('acquired')),
	movie('t-look', 'Look Film', wanted('missing')),
	movie('t-held', 'Held Film', wanted('missing', { asked_only: true })),
	show('t-some', 'Some Show', { episodes: 10, monitored: 10, acquired: 4, missing: 6, asked_only: 0 }),
	show('t-locked', 'Locked Show', { episodes: 10, monitored: 10, acquired: 4, missing: 6, asked_only: 6 })
];
const IDS: Record<string, string> = { 'Have Film': 't-have', 'Look Film': 't-look', 'Held Film': 't-held', 'Some Show': 't-some', 'Locked Show': 't-locked' };
const card = (page: Page, name: string) => page.locator(`a.card-poster[href="/title/${IDS[name]}"]`).first();
const chip = (page: Page, name: string) => card(page, name).locator('.chip');

async function library(page: Page, automatic = true) {
	await serve(page, {
		titles: { items: TITLES, next_cursor: null },
		requests: [],
		'keep/leaving': [],
		calendar: [],
		'system/state': { version: '0.0.0', boot: 'b', updating_to: null, restarting: false, automatic_search: automatic }
	});
	await page.goto('/');
}

test('the Library\'s posters: Looking for it while Fetchbox searches, Still to get when only asked', async ({ page }) => {
	await library(page);
	await expect(chip(page, 'Have Film')).toHaveAttribute('aria-label', /Have it/);
	await expect(chip(page, 'Look Film')).toHaveAttribute('aria-label', /^Looking for it/);
	await expect(chip(page, 'Look Film')).toHaveClass(/\bmissing\b/);
	await expect(chip(page, 'Held Film')).toHaveAttribute('aria-label', /^Still to get/);
	await expect(chip(page, 'Held Film')).toHaveClass(/\bwaiting\b/);
	await expect(chip(page, 'Some Show')).toHaveAttribute('aria-label', /^Looking for episodes/);
	await expect(chip(page, 'Locked Show')).toHaveAttribute('aria-label', /^Some episodes still to get/);
	// the magnifier and the empty circle (an unticked box): told apart by their icons, and
	// their colours: blue Fetchbox is on it, orange your move
	await expect(chip(page, 'Look Film').locator('svg.status-icon path')).toHaveCount(1);
	await expect(chip(page, 'Held Film').locator('svg.status-icon circle')).toHaveCount(1);
	await expect(chip(page, 'Held Film').locator('svg.status-icon path')).toHaveCount(0);
	const colour = (name: string) => chip(page, name).evaluate((el) => getComputedStyle(el).color);
	expect(await colour('Look Film')).not.toBe(await colour('Held Film'));
	// the filter: the same words, in the statuses' order; Still to get as there's one
	const options = await page.getByRole('combobox', { name: 'Show' }).locator('option').allTextContents();
	expect(options.slice(0, 7)).toEqual(['Any status', 'Have it', 'Downloading', 'Looking for it', 'Still to get', 'Not out yet', 'Not monitored']);
	await page.getByRole('combobox', { name: 'Show' }).selectOption({ label: 'Still to get' });
	await expect(page.locator('a.card-poster[href="/title/t-held"]')).not.toHaveCount(0);
	await expect(page.locator('a.card-poster[href="/title/t-locked"]')).not.toHaveCount(0);
	await expect(page.locator('a.card-poster[href="/title/t-look"]')).toHaveCount(0);
});

test('with Search automatically off, nothing says Looking for it', async ({ page }) => {
	await library(page, false);
	await expect(chip(page, 'Look Film')).toHaveAttribute('aria-label', /^Still to get/);
	await expect(chip(page, 'Some Show')).toHaveAttribute('aria-label', /^Some episodes still to get/);
	await expect(chip(page, 'Have Film')).toHaveAttribute('aria-label', /Have it/);
});

const entry = (title_id: string, name: string, extra: object = {}) => ({
	kind: 'movie', title_id, name, date: '2030-03-04', state: 'missing', monitored: true, asked_only: false, season: null,
	episode: null, episode_name: null, release: 'digital', album: null, available_from: null, poster_url: null, ...extra
});

async function calendar(page: Page, entries: object[], automatic = true) {
	await page.clock.setFixedTime(new Date('2030-03-10T12:00:00'));
	await serve(page, {
		calendar: entries,
		'system/state': { version: '0.0.0', boot: 'b', updating_to: null, restarting: false, automatic_search: automatic }
	});
	await page.goto('/calendar?month=2030-03');
}

test('the calendar: Still to get for what\'s searched for only when asked, and its key then', async ({ page }) => {
	await calendar(page, [entry('t-look', 'Look Film'), entry('t-held', 'Held Film', { asked_only: true }), entry('t-off', 'Off Film', { monitored: false })]);
	const item = (name: string) => page.locator('a.entry', { hasText: name });
	await expect(item('Look Film')).toHaveClass(/\bmissing\b/);
	await expect(item('Look Film').locator('.mark .sr')).toHaveText('Looking for it');
	await expect(item('Held Film')).toHaveClass(/\bwaiting\b/);
	await expect(item('Held Film').locator('.mark .sr')).toHaveText('Still to get');
	await expect(page.locator('.legend .key')).toHaveText(['Have it', 'Downloading', 'Looking for it', 'Still to get', 'Not out yet', 'Not monitored']);
	// not monitored: a dash (left out), not a pause sign
	await expect(item('Off Film').locator('.mark svg path')).toHaveCount(1);
	await expect(item('Off Film').locator('.mark svg rect')).toHaveCount(0);
	// blue looking for it (Fetchbox is on it), orange still to get (your move)
	const colour = (name: string) => item(name).locator('.mark').evaluate((el) => getComputedStyle(el).color);
	const key = (tone: string) => page.locator(`.legend .key.${tone}`).evaluate((el) => getComputedStyle(el).color);
	expect(await colour('Look Film')).toBe(await key('busy'));
	expect(await colour('Held Film')).not.toBe(await colour('Look Film'));
	expect(await colour('Held Film')).toBe(await key('waiting'));
});

test('the calendar\'s key leaves out Still to get when nothing this month is', async ({ page }) => {
	await calendar(page, [entry('t-look', 'Look Film')]);
	await expect(page.locator('.legend .key')).toHaveText(['Have it', 'Downloading', 'Looking for it', 'Not out yet', 'Not monitored']);
});

test('the calendar with Search automatically off: Still to get', async ({ page }) => {
	await calendar(page, [entry('t-look', 'Look Film')], false);
	await expect(page.locator('a.entry', { hasText: 'Look Film' }).locator('.mark .sr')).toHaveText('Still to get');
});
