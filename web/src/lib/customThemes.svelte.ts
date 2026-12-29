// Colour themes the admin makes (Settings > Appearance), beside the built-in ones: each a
// [data-theme='custom-<id>'] block of every colour token, put in the page as a <style>. A
// copy is kept in this browser (its CSS too), so static/theme.js can put it in before the
// page draws: no flash of the default theme.
import { get, type S } from './api.ts';

export type Theme = S['ThemeOut'];
export const TOKENS = [
	'bg', 'surface', 'surface-2', 'border', 'text', 'muted', 'accent', 'accent-text',
	'ok', 'warn', 'error', 'ready', 'ok-bg', 'warn-bg', 'error-bg', 'ready-bg', 'info-bg'
] as const;
export type Token = (typeof TOKENS)[number];

const LIST_KEY = 'fetchbox-themes';
export const CSS_KEY = 'fetchbox-themes-css'; // (read by static/theme.js)
const STYLE_ID = 'fetchbox-custom-themes';
const LIGHT_SHADOW = '0 1px 2px rgb(0 0 0 / 0.06), 0 1px 1px rgb(0 0 0 / 0.04)';

export const customId = (id: string) => `custom-${id}`;

function cached(): Theme[] {
	try {
		const v = JSON.parse(localStorage.getItem(LIST_KEY) ?? '[]');
		return Array.isArray(v) ? v.filter((t) => t && typeof t.id === 'string' && t.colors && typeof t.colors === 'object') : [];
	} catch {
		return [];
	}
}

export const custom = $state<{ list: Theme[] }>({ list: typeof localStorage === 'undefined' ? [] : cached() });

/** A theme's block: every token, light or dark (form controls, scrollbars, shadows). */
export function themeBlock(selector: string, scheme: 'dark' | 'light', colors: Record<string, string>): string {
	const lines = TOKENS.filter((t) => /^#[0-9a-f]{6}$/i.test(colors[t] ?? '')).map((t) => `--${t}: ${colors[t]};`);
	return `${selector} { ${lines.join(' ')} --shadow: ${scheme === 'light' ? LIGHT_SHADOW : 'none'}; color-scheme: ${scheme}; }`;
}

function css(list: Theme[]): string {
	// (:root[…]: ahead of app.css's :root defaults wherever it sits; static/theme.js puts it
	// in before the stylesheet loads)
	return list.map((t) => themeBlock(`:root[data-theme='${customId(t.id)}']`, t.scheme, t.colors)).join('\n');
}

/** Put these themes in the page (and keep them in this browser for its next load). */
export function useThemes(list: Theme[]) {
	custom.list = list;
	let el = document.getElementById(STYLE_ID);
	if (!el) {
		el = document.createElement('style');
		el.id = STYLE_ID;
		document.head.append(el);
	}
	el.textContent = css(list);
	try {
		localStorage.setItem(LIST_KEY, JSON.stringify(list));
		localStorage.setItem(CSS_KEY, css(list));
	} catch {
		/* storage blocked: this page only */
	}
}

/** The admin's themes, from the server; returns them (none: [], also when it can't be reached). */
export async function loadThemes(): Promise<Theme[]> {
	try {
		const got = await get<Theme[]>('/themes');
		// (only a list of themes, each with its colours: anything else, none)
		const list = Array.isArray(got) ? got.filter((t) => t && typeof t.id === 'string' && t.colors && typeof t.colors === 'object') : [];
		useThemes(list);
		return list;
	} catch {
		return custom.list;
	}
}

/** A colour as #rrggbb (a built-in's token, read from the page), else null. */
export function hexOf(v: string): string | null {
	const s = v.trim();
	if (/^#[0-9a-f]{6}$/i.test(s)) return s.toLowerCase();
	if (/^#[0-9a-f]{3}$/i.test(s)) return `#${[...s.slice(1)].map((c) => c + c).join('')}`.toLowerCase();
	const m = /^rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)/i.exec(s);
	if (m) return `#${[m[1], m[2], m[3]].map((n) => Math.min(255, Number(n)).toString(16).padStart(2, '0')).join('')}`;
	return null;
}

/** A theme's colours as the page has them (a built-in's, or one of the admin's): each token,
 *  and whether it's light or dark. */
export function colorsOf(dataTheme: string): { colors: Record<Token, string>; scheme: 'dark' | 'light' } {
	const el = document.createElement('div');
	el.setAttribute('data-theme', dataTheme);
	el.hidden = true;
	document.body.append(el);
	const st = getComputedStyle(el);
	const out = {} as Record<Token, string>;
	for (const t of TOKENS) out[t] = hexOf(st.getPropertyValue(`--${t}`)) ?? '#000000';
	const scheme = st.getPropertyValue('color-scheme').trim() === 'light' ? 'light' : 'dark';
	el.remove();
	return { colors: out, scheme };
}

/** How readable one colour is on another (WCAG's contrast ratio, 1 to 21). */
export function contrast(a: string, b: string): number {
	const lum = (hex: string) => {
		const [r, g, bl] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
		return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
	};
	const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
	return (x + 0.05) / (y + 0.05);
}
