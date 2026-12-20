// Moving with the keyboard (Add's banner and rows): the arrow keys, and W A S D as well
// unless that's turned off (the theme menu; per browser, like the theme). Letters go by the
// key's place, not what it types (Z Q S D on a French keyboard, Cyrillic on a Russian one:
// the same four keys); never with Ctrl, ⌘, Alt or Shift (the browser's own), nor while
// typing or composing text.
const KEY = 'fetchbox-letter-keys';

function saved(): boolean {
	try {
		return localStorage.getItem(KEY) !== 'off';
	} catch {
		return true; // (storage blocked)
	}
}

export const keys = $state({ letters: saved() });

export function setLetters(on: boolean) {
	keys.letters = on;
	try {
		localStorage.setItem(KEY, on ? 'on' : 'off');
	} catch {
		/* storage blocked: this page only */
	}
}

export type Direction = 'left' | 'right' | 'up' | 'down';
const ARROWS: Record<string, Direction> = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down' };
const LETTERS: Record<string, Direction> = { KeyA: 'left', KeyD: 'right', KeyW: 'up', KeyS: 'down' };

/** Where somebody's typing (a text box, a list, an editable field): keys are theirs. */
export function typing(t: EventTarget | null): boolean {
	const el = t as HTMLElement | null;
	if (!el?.closest) return false;
	return !!el.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"], [role="listbox"], [role="menu"], [role="combobox"]');
}

/** The way a key press points, or null: not one, or not for us (see above). */
export function direction(e: KeyboardEvent): Direction | null {
	if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.isComposing || e.defaultPrevented) return null;
	if (typing(e.target)) return null;
	return ARROWS[e.key] ?? (keys.letters ? (LETTERS[e.code] ?? null) : null);
}
