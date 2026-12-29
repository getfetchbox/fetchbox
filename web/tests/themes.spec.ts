// Themes of your own (Settings > Appearance): one starts as a copy of any theme; each colour
// set with the colour picker, as hex, or as red, green and blue; the page shows it as it's
// edited (Cancel puts it back); a name taken is said; saved, it's in the top bar's list
// for anyone, kept for the next load (no flash), and gone from it once deleted.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';
import NAMING from './fixtures/naming-options.json' with { type: 'json' };

// (every Settings tab stays loaded: what each asks for, answered empty)
const SETTINGS = {
	...Object.fromEntries(['media-servers', 'watchlist/accounts', 'watchlist/items', 'watchlist/lists', 'notifications/targets', 'notifications/events', 'plugins', 'backups', 'indexers', 'indexer-definitions', 'download-clients', 'watchlist/trakt', 'system/subtitle-languages', 'qualities', 'quality-kinds', 'download-rules/preview', 'quality-profiles'].map((k) => [k, []])),
	'library/naming-options': NAMING,
	'library/check/latest': { files: 0, not_checked: 0, missing: [], duplicates: [], unknown: [], unknown_count: 0 },
	titles: { items: [], total: 0 },
	'release-scoring/movie': { presets: [], groups: [], formats: [] },
	'release-scoring/movie/resolve': { formats: [], unread: [] },
	'release-scoring/series': { presets: [], groups: [], formats: [] },
	'release-scoring/series/resolve': { formats: [], unread: [] }
};

const TOKENS = ['bg', 'surface', 'surface-2', 'border', 'text', 'muted', 'accent', 'accent-text', 'ok', 'warn', 'error', 'ready', 'ok-bg', 'warn-bg', 'error-bg', 'ready-bg', 'info-bg'];

async function open(page: Page) {
	const store: { list: Record<string, unknown>[]; posted: Record<string, unknown>[] } = { list: [], posted: [] };
	await serve(page, { ...SETTINGS, themes: () => store.list });
	await page.route('**/api/v1/themes', async (r) => {
		if (r.request().method() !== 'POST') return r.fallback();
		const body = r.request().postDataJSON() as Record<string, unknown>;
		store.posted.push(body);
		if (String(body.name).toLowerCase().replace(/[^a-z0-9]/g, '') === 'nord') return r.fulfill({ status: 409, contentType: 'application/problem+json', json: { title: 'Conflict', status: 409, detail: 'There\'s already a theme called Nord. "Nord 2" is free.' } });
		const t = { id: 'th1', ...body };
		store.list = [t];
		return r.fulfill({ status: 201, json: t });
	});
	await page.route('**/api/v1/themes/th1', (r) => (r.request().method() === 'DELETE' ? ((store.list = []), r.fulfill({ status: 204, body: '' })) : r.fallback()));
	await page.goto('/settings/appearance');
	return store;
}
const token = (page: Page, t: string) => page.evaluate((t) => getComputedStyle(document.documentElement).getPropertyValue(`--${t}`).trim(), t);

test('a theme from Nord: each colour three ways, the page shows it, saved and picked', async ({ page }) => {
	const store = await open(page);
	await page.getByRole('combobox', { name: 'Start from' }).selectOption({ label: 'Nord' });
	await page.getByRole('button', { name: 'New theme' }).click();
	const form = page.getByRole('form', { name: 'New theme' });
	await expect(form.getByRole('textbox', { name: 'Name', exact: true })).toHaveValue('Nord copy');
	// Nord's own colours to start with, and the page shows them already
	await expect(form.getByRole('textbox', { name: 'Background: hex' })).toHaveValue('#2e3440');
	expect(await page.evaluate(() => document.documentElement.getAttribute('data-theme'))).toBe('custom-preview');
	// hex
	await form.getByRole('textbox', { name: 'Background: hex' }).fill('#102030');
	await form.getByRole('textbox', { name: 'Background: hex' }).press('Enter');
	await expect(form.getByRole('spinbutton', { name: 'Background: red' })).toHaveValue('16');
	expect(await token(page, 'bg')).toBe('#102030');
	// red, green, blue
	await form.getByRole('spinbutton', { name: 'Accent: buttons, links: green' }).fill('255');
	await form.getByRole('spinbutton', { name: 'Accent: buttons, links: green' }).press('Tab');
	const accent = await form.getByRole('textbox', { name: 'Accent: buttons, links: hex' }).inputValue();
	expect(accent).toMatch(/^#[0-9a-f]{2}ff[0-9a-f]{2}$/);
	// the picker
	await form.getByLabel('Text: colour picker', { exact: true }).fill('#fafafa');
	await expect(form.getByRole('textbox', { name: 'Text: hex', exact: true })).toHaveValue('#fafafa');
	// hard to read: said, not refused
	await form.getByRole('textbox', { name: 'Text: hex', exact: true }).fill('#112131');
	await form.getByRole('textbox', { name: 'Text: hex', exact: true }).press('Tab');
	await expect(form).toContainText('Hard to read: Text on Background');
	await form.getByRole('textbox', { name: 'Text: hex', exact: true }).fill('#fafafa');
	await form.getByRole('textbox', { name: 'Text: hex', exact: true }).press('Tab');
	// a name taken: said, with a free one
	await form.getByRole('textbox', { name: 'Name', exact: true }).fill('NORD');
	await form.getByRole('button', { name: 'Save' }).click();
	await expect(form).toContainText('There\'s already a theme called Nord. "Nord 2" is free.');
	await form.getByRole('textbox', { name: 'Name', exact: true }).fill('Midnight');
	await form.getByRole('button', { name: 'Save' }).click();
	await expect(page.getByText('Midnight saved, and in use here.')).toBeVisible();
	const sent = store.posted.at(-1)!;
	expect(sent).toMatchObject({ name: 'Midnight', scheme: 'dark' });
	expect(Object.keys(sent.colors as object)).toEqual(TOKENS);
	expect((sent.colors as Record<string, string>).bg).toBe('#102030');
	// in use: its own block in the page, picked in the top bar's list
	expect(await page.evaluate(() => document.documentElement.getAttribute('data-theme'))).toBe('custom-th1');
	expect(await token(page, 'bg')).toBe('#102030');
	await page.getByRole('button', { name: /^Theme: Midnight/ }).click();
	await page.getByRole('button', { name: /Theme Midnight/ }).click();
	await expect(page.getByRole('listbox').getByRole('option', { name: 'Midnight' })).toHaveAttribute('aria-selected', 'true');
	// the next load: there before the page draws (the boot script's copy)
	await page.reload();
	expect(await page.evaluate(() => document.documentElement.getAttribute('data-theme'))).toBe('custom-th1');
	expect(await token(page, 'bg')).toBe('#102030');
	// deleted: back to Dark
	page.on('dialog', (d) => d.accept());
	await page.getByRole('button', { name: 'Delete' }).click();
	await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
	await expect.poll(() => page.evaluate(() => document.documentElement.getAttribute('data-theme'))).toBe('dark');
});

test('Cancel puts the page back as it was', async ({ page }) => {
	await open(page);
	await page.getByRole('button', { name: 'New theme' }).click();
	const form = page.getByRole('form', { name: 'New theme' });
	await form.getByRole('textbox', { name: 'Background: hex' }).fill('#ff0000');
	await form.getByRole('textbox', { name: 'Background: hex' }).press('Tab');
	expect(await token(page, 'bg')).toBe('#ff0000');
	await form.getByRole('button', { name: 'Cancel' }).click();
	expect(await page.evaluate(() => document.documentElement.getAttribute('data-theme'))).not.toBe('custom-preview');
	expect(await token(page, 'bg')).toBe('#0f1216');
});
