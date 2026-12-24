// The footer's "Fetchbox" opens its home on GitHub (in a new tab); the rest of the line
// as it was
import { expect, test } from '@playwright/test';
import { serve } from './app.ts';

test('the footer: "Fetchbox" links to GitHub, then its version and computer', async ({ page }) => {
	await serve(page, {});
	await page.goto('/');
	const footer = page.locator('footer').last();
	await expect(footer).toContainText('Fetchbox 0.0.0 is running on test (Linux).');
	const link = footer.getByRole('link', { name: 'Fetchbox', exact: true });
	await expect(link).toHaveAttribute('href', 'https://github.com/getfetchbox/fetchbox');
	await expect(link).toHaveAttribute('target', '_blank');
});
