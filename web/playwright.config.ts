import { defineConfig, devices } from '@playwright/test';

// Browser tests of the built web app (`npm run build` first): each test answers the API
// and anything outside itself (tests/app.ts), so nothing else runs and nothing reaches
// the internet.
export default defineConfig({
	testDir: 'tests',
	fullyParallel: true,
	forbidOnly: !!process.env.CI,
	retries: 0,
	reporter: process.env.CI ? 'github' : 'list',
	use: { ...devices['Desktop Chrome'], baseURL: 'http://fetchbox.test' }
});
