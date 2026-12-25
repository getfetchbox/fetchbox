// Text cut short shows its whole text on hover, and only it: never the page itself (held
// still behind a dialog), and a tooltip goes once its text fits again.
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

test.beforeEach(async ({ page }) => {
	await serve(page, {
		'trending/kinds': [{ id: 'movie', name: 'Movies', popular: '', popular_windows: true }],
		'trending/explore': { available: true, source: 'open', region: 'US', hero: [], rows: [{ key: 'new_releases', service: '', service_logo: null, because: '', items: [] }], genres: [], moods: [] },
		titles: { items: [], next_cursor: null },
		requests: []
	});
	await page.setViewportSize({ width: 1200, height: 300 }); // (the page taller than the window)
	await page.goto('/add');
	await expect(page.locator('header')).toBeVisible();
});

test('behind a dialog, the page never gets a tooltip of all its words', async ({ page }) => {
	await page.evaluate(() => {
		const d = document.createElement('dialog');
		d.textContent = 'A dialog';
		document.body.appendChild(d);
		d.showModal();
	});
	await page.evaluate(() => document.documentElement.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })));
	await expect(page.locator('html')).not.toHaveAttribute('title');
});

test('a tooltip on text cut short goes once it fits', async ({ page }) => {
	await page.evaluate(() => {
		const t = document.createElement('div');
		t.id = 'cut';
		t.textContent = 'A long name that does not fit in its box';
		Object.assign(t.style, { width: '60px', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' });
		document.querySelector('main')!.prepend(t);
	});
	const cut = page.locator('#cut');
	await cut.hover();
	await expect(cut).toHaveAttribute('title', 'A long name that does not fit in its box');
	await page.mouse.move(0, 0);
	await cut.evaluate((t) => (t.style.width = '600px'));
	await cut.hover();
	await expect(cut).not.toHaveAttribute('title');
});
