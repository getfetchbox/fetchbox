// Moving with the keyboard (Add's banner and rows): the arrow keys, and W A S D as well
// (always). Letters go by the key's place, not what it types (Z Q S D on a French keyboard, Cyrillic on a Russian one:
// the same four keys); never with Ctrl, ⌘, Alt or Shift (the browser's own), nor while
// typing or composing text.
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
	return ARROWS[e.key] ?? LETTERS[e.code] ?? null;
}

// Every row that scrolls sideways (posters, cast, seasons, a shelf, More like this): with
// something in it focused (Tab, or clicked), ← → (A D) go to the next one along and bring
// it into view, clear of the row's ends (its ‹ ›); a row's own ‹ › (class "nav") with the
// focus scrolls its row a page, as clicking it does. Set once, for every page (the layout).
// Rows inside [data-own-keys] (Explore's: its card follows, ↑ ↓ too) move by their own.
const FOCUSABLE = 'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])';
const CLEAR = 56; // px kept free at a row's ends

function sideways(n: Element): boolean {
	const x = getComputedStyle(n).overflowX;
	return (x === 'auto' || x === 'scroll') && n.scrollWidth > n.clientWidth + 1;
}
const smooth = (): ScrollBehavior => (matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth');

export function rowKey(e: KeyboardEvent): void {
	const d = direction(e);
	if (d !== 'left' && d !== 'right') return;
	const el = e.target as HTMLElement | null;
	if (!el?.closest || el === document.body) return;
	const step = d === 'left' ? -1 : 1;
	let row: HTMLElement | null = el.parentElement;
	while (row && row !== document.body && !sideways(row)) row = row.parentElement;
	if (row === document.body) row = null;
	if (row && !el.closest('[data-own-keys]')) {
		const own = [...row.children].find((c) => c.contains(el));
		if (!own) return;
		for (let c = step < 0 ? own.previousElementSibling : own.nextElementSibling; c; c = step < 0 ? c.previousElementSibling : c.nextElementSibling) {
			const to = (c.matches(FOCUSABLE) ? c : c.querySelector(FOCUSABLE)) as HTMLElement | null;
			if (!to) continue;
			e.preventDefault(); // (only when it moves: at a row's end the key does what it always did)
			to.focus({ preventScroll: true });
			const r = c.getBoundingClientRect();
			const b = row.getBoundingClientRect();
			const dx = r.left < b.left + CLEAR ? r.left - b.left - CLEAR : r.right > b.right - CLEAR ? r.right - b.right + CLEAR : 0;
			if (dx) row.scrollBy({ left: dx, behavior: smooth() });
			return;
		}
		return;
	}
	if (el.matches('button.nav')) {
		const box = el.parentElement;
		const target = box ? [...box.querySelectorAll<HTMLElement>('*')].find(sideways) : undefined;
		if (!target) return;
		e.preventDefault();
		target.scrollBy({ left: step * target.clientWidth * 0.85, behavior: smooth() });
	}
}
