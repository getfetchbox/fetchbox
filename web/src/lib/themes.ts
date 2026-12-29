import { tx } from './i18n/index.svelte.ts';
import { custom, customId } from './customThemes.svelte.ts';

// Colour themes: the built-in ones' tokens are in app.css ([data-theme='…']), the admin's
// come from the server (customThemes.svelte.ts); the choice is per browser.
export const THEMES = [
	{ id: 'dark', get name() { return tx.theme_dark; }, swatch: ['#0f1216', '#5b8def', '#e6e9ee'] },
	{ id: 'light', get name() { return tx.theme_light; }, swatch: ['#ffffff', '#2563eb', '#1c2129'] },
	{ id: 'nord', name: 'Nord', swatch: ['#2e3440', '#88c0d0', '#e5e9f0'] },
	{ id: 'carnival', name: 'Carnival', swatch: ['#1a1025', '#ffb627', '#ff6ec7'] },
	{ id: 'garbagefire', name: 'Garbagefire', swatch: ['#ffff00', '#ff00ff', '#0000ff'] }
] as const;
export type ThemeId = string; // a built-in's id, or custom-<id> (one the admin made)

const KEY = 'fetchbox-theme';

export function currentTheme(): ThemeId {
	let saved: string | null = null;
	try {
		saved = localStorage.getItem(KEY);
	} catch {
		/* storage blocked */
	}
	if (saved && custom.list.some((t) => customId(t.id) === saved)) return saved;
	return THEMES.find((t) => t.id === saved)?.id ?? 'dark';
}

/** Every theme to pick from: the built-in ones, then the admin's (by name), each with its
 *  swatch (background, accent, text). */
export function allThemes(): { id: ThemeId; name: string; swatch: readonly string[] }[] {
	return [...THEMES, ...custom.list.map((t) => ({ id: customId(t.id), name: t.name, swatch: [t.colors.bg, t.colors.accent, t.colors.text] }))];
}

export function applyTheme(id: ThemeId) {
	document.documentElement.setAttribute('data-theme', id);
	// (the top bar's picker follows: a theme saved or deleted in Settings is the one shown)
	window.dispatchEvent(new CustomEvent('fetchbox-theme', { detail: id }));
	try {
		localStorage.setItem(KEY, id);
	} catch {
		/* storage blocked: this page only */
	}
}
