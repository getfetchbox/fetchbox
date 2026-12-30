// A plugin kind's Add dialog: Library folder shows the kind's folder from Settings (even
// when the folder list arrives after the window opened); changed, it stays as you typed.
import { expect, test, type Page } from '@playwright/test';
import { serve } from './app.ts';

const KIND = { id: 'comics', levels: ['issue'], name: 'Comic', plugin: 'comics', plural: 'Comics', qualities: ['CBZ'], sized: false, sizes: {} };
const HIT = { ref: 'saga', name: 'Saga', year: 2012, byline: 'Image', facts: [], overview: 'Space opera.', poster_url: null, title_id: null };

async function open(page: Page, slow: number) {
	await serve(page, {
		'plugins/kinds': [KIND],
		'plugins/kinds/comics/search': [HIT],
		'plugins/kinds/comics/pictures': [],
		'plugins/kinds/comics/related': [],
		'quality-profiles': [{ id: 'p1', name: 'Comics', kind: 'comics', media: 'comics', ladder: [{ name: 'CBZ', qualities: ['CBZ'] }], cutoff: 'CBZ' }]
	});
	await page.route('**/api/v1/destinations', async (r) => {
		await new Promise((done) => setTimeout(done, slow));
		await r.fulfill({ json: [{ id: 'd9', name: 'Comics', path: '/data/Comics', media_kind: 'comics', is_default: true, recycle: true }] });
	});
	await page.goto('/add?plugin=comics');
	await page.getByRole('textbox', { name: 'Search' }).fill('saga');
	await page.getByRole('button', { name: 'Search', exact: true }).click();
	await page.getByRole('button', { name: /Saga/ }).first().click();
	return page.getByRole('dialog').getByRole('combobox', { name: 'Library folder' });
}

test("its folder from Settings, there as it opens", async ({ page }) => {
	await expect(await open(page, 0)).toHaveValue('/data/Comics');
});

test('its folder from Settings arriving after the window opened: filled in then', async ({ page }) => {
	await expect(await open(page, 1500)).toHaveValue('/data/Comics');
});

test('one you type stays', async ({ page }) => {
	const box = await open(page, 0);
	await expect(box).toHaveValue('/data/Comics');
	await box.fill('/data/Graphic novels');
	await page.waitForTimeout(300);
	await expect(box).toHaveValue('/data/Graphic novels');
});
