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
// the first thing in `c` that can take the focus (not inside something inert: a poster's
// link while the Library's Select ticks it)
function reachable(c: Element): HTMLElement | null {
	if (c.matches(FOCUSABLE) && !c.closest('[inert]')) return c as HTMLElement;
	return [...c.querySelectorAll<HTMLElement>(FOCUSABLE)].find((x) => !x.closest('[inert]')) ?? null;
}

function sideways(n: Element): boolean {
	const x = getComputedStyle(n).overflowX;
	return (x === 'auto' || x === 'scroll') && n.scrollWidth > n.clientWidth + 1;
}
const smooth = (): ScrollBehavior => (matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth');

// Where the mouse rests (a mouse, not a finger): with nothing focused, an arrow key starts
// from the poster under it, which takes the focus (the next key moves on from there); over a
// poster's own card ([data-poster-overlay], Explore's trailer card), from that poster
// ([data-preview-anchor]). Over the card's video the page hears no mouse moves (they're
// the video's), so where it entered the card counts.
let mouse: { x: number; y: number } | null = null;
export function trackPointer(e: PointerEvent): void {
	mouse = e.pointerType === 'mouse' ? { x: e.clientX, y: e.clientY } : null;
}
export function pointerGone(): void {
	mouse = null;
}
function startUnderMouse(e: KeyboardEvent): void {
	if (!mouse || !direction(e)) return;
	const under = document.elementFromPoint(mouse.x, mouse.y);
	if (!under || under.closest('dialog')) return;
	// a poster's own card over it (Explore's trailer card): the poster it's for
	const over = under.closest('[data-poster-overlay]') ? document.querySelector('[data-preview-anchor]') : null;
	if (over) {
		const to = reachable(over);
		if (!to) return;
		e.preventDefault();
		to.focus({ preventScroll: true });
		return;
	}
	let item: Element | null = null;
	for (let n: Element | null = under; n && n !== document.body; n = n.parentElement) {
		const box = n.parentElement;
		if (box && (box.hasAttribute('data-poster-grid') || sideways(box))) {
			item = n;
			break;
		}
	}
	const to = item ? reachable(item) : null;
	if (!to) return;
	e.preventDefault();
	to.focus({ preventScroll: true });
}

export function rowKey(e: KeyboardEvent): void {
	const el = e.target as HTMLElement | null;
	if (!el || el === document.body || el === document.documentElement) return startUnderMouse(e);
	if (!el.closest) return;
	// Space on a poster that's a link (the Library's): opens it, as Enter does (not the page
	// scrolling away from it). Posters that are buttons already take Space themselves.
	if (e.key === ' ' && !(e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented) && el.matches('a[href]')) {
		let n: HTMLElement | null = el.parentElement;
		while (n && n !== document.body && !n.hasAttribute('data-poster-grid') && !sideways(n)) n = n.parentElement;
		if (n && n !== document.body) {
			e.preventDefault();
			el.click();
		}
		return;
	}
	const d = direction(e);
	if (!d) return;
	const grid = el.closest<HTMLElement>('[data-poster-grid]');
	if (grid) return gridKey(e, el, grid, d);
	if (d !== 'left' && d !== 'right') return;
	const step = d === 'left' ? -1 : 1;
	let row: HTMLElement | null = el.parentElement;
	while (row && row !== document.body && !sideways(row)) row = row.parentElement;
	if (row === document.body) row = null;
	if (row && !el.closest('[data-own-keys]')) {
		const own = [...row.children].find((c) => c.contains(el));
		if (!own) return;
		for (let c = step < 0 ? own.previousElementSibling : own.nextElementSibling; c; c = step < 0 ? c.previousElementSibling : c.nextElementSibling) {
			const to = reachable(c);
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

// A grid of posters ([data-poster-grid]: the Library's, search results, a genre's page): a
// poster with the focus moves by where they are on the screen, whatever the column count:
// ← → along its line (not round to the next), ↑ ↓ to the line above or below, the poster
// nearest across. At an edge the key does what it always did.
function gridKey(e: KeyboardEvent, el: HTMLElement, grid: HTMLElement, d: Direction): void {
	const own = [...grid.children].find((c) => c.contains(el));
	if (!own) return;
	const box = own.getBoundingClientRect();
	const mid = (r: DOMRect) => ({ x: r.left + r.width / 2, y: r.top + r.height / 2 });
	const at = mid(box);
	let best: { c: Element; score: number } | null = null;
	for (const c of grid.children) {
		if (c === own || !reachable(c)) continue;
		const r = c.getBoundingClientRect();
		if (!r.width) continue;
		const m = mid(r);
		const sameLine = Math.abs(m.y - at.y) < box.height / 2;
		let score: number | null = null;
		if (d === 'left' && sameLine && m.x < at.x) score = at.x - m.x;
		else if (d === 'right' && sameLine && m.x > at.x) score = m.x - at.x;
		else if (d === 'up' && m.y < at.y - box.height / 2) score = (at.y - m.y) * 1000 + Math.abs(m.x - at.x);
		else if (d === 'down' && m.y > at.y + box.height / 2) score = (m.y - at.y) * 1000 + Math.abs(m.x - at.x);
		if (score !== null && (!best || score < best.score)) best = { c, score };
	}
	if (!best) return;
	e.preventDefault();
	const to = reachable(best.c) as HTMLElement;
	to.focus({ preventScroll: true });
	if (grid.closest('dialog')) return best.c.scrollIntoView({ block: 'nearest', behavior: smooth() }); // (its own scroll)
	const r = best.c.getBoundingClientRect();
	const top = (document.querySelector('header')?.getBoundingClientRect().bottom ?? 0) + 16;
	const dy = r.top < top ? r.top - top : r.bottom > window.innerHeight - 16 ? r.bottom - window.innerHeight + 16 : 0;
	if (dy) window.scrollBy({ top: dy, behavior: smooth() });
}
