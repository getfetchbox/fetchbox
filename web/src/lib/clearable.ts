// Every text field can be emptied with one click: an × at its right end (a multi-line
// box's top-right corner) while it has text. Nothing is added to the page: the × is drawn
// in room every field keeps for it (app.css, [data-clear]), so text never runs under it and
// selecting text works as it always did; a press on that spot empties the field, keeps
// you in it, and can be undone (Ctrl+Z / ⌘Z), as deleting it by hand would. Escape is left
// as it was. Text, search, address, email, phone, password and number fields, and
// multi-line boxes; not dropdowns, checkboxes, sliders or read-only fields. A field (or
// anything around it) with data-noclear keeps none.

const FIELDS =
	'input:is(:not([type]), [type="text"], [type="search"], [type="url"], [type="email"], [type="tel"], [type="password"], [type="number"]), textarea';
const MARK = 'data-clear';
const OPT_OUT = '[data-noclear]';
const ZONE = 30; // px: the × and the room around it, from the field's inner right edge
const POINTER = 'data-clear-pointer'; // (a pointer cursor set here, over the ×)

type Field = HTMLInputElement | HTMLTextAreaElement;

const isField = (el: unknown): el is Field =>
	(el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) && el.matches(FIELDS) && !el.closest(OPT_OUT);

/** Marked to keep room for the × and show it while it has text (:placeholder-shown: one
 *  without a placeholder of its own gets a blank one, which looks the same). */
function mark(el: Field): void {
	if (!el.hasAttribute(MARK)) el.setAttribute(MARK, '');
	if (!el.hasAttribute('placeholder')) el.setAttribute('placeholder', ' ');
}

function scan(root: ParentNode): void {
	if (isField(root)) mark(root);
	root.querySelectorAll?.(FIELDS).forEach((el) => isField(el) && mark(el));
}

const filled = (el: Field) => el.value !== '' && !el.disabled && !el.readOnly;

/** The pointer's on the field's ×. */
function onX(el: Field, x: number, y: number): boolean {
	const r = el.getBoundingClientRect();
	const cs = getComputedStyle(el);
	const left = parseFloat(cs.borderLeftWidth) || 0;
	const right = parseFloat(cs.borderRightWidth) || 0;
	// (a multi-line box's scrollbar: the × sits left of it. A one-line field's clientWidth
	// isn't its inner width in every browser, so it's measured from its edge and border)
	const bar = el instanceof HTMLTextAreaElement ? Math.max(0, el.offsetWidth - el.clientWidth - left - right) : 0;
	const edge = r.right - right - bar;
	if (x < edge - ZONE || x > edge) return false;
	if (el instanceof HTMLTextAreaElement) return y >= r.top && y <= r.top + (parseFloat(cs.borderTopWidth) || 0) + ZONE;
	return y >= r.top && y <= r.bottom;
}

/** Empty it as deleting would: undoable, and everything listening hears it. */
function clear(el: Field): void {
	el.focus();
	let done = false;
	try {
		if (el instanceof HTMLInputElement && el.type === 'number') document.execCommand('selectAll');
		else el.select();
		done = document.execCommand('delete');
	} catch {
		done = false;
	}
	if (!done || el.value !== '') {
		el.value = '';
		el.dispatchEvent(new Event('input', { bubbles: true }));
	}
}

export function clearableFields(): () => void {
	scan(document.body);
	// fields that come later (dialogs, pages, rows), and a placeholder taken away
	const seen = new MutationObserver((changes) => {
		for (const c of changes) {
			if (c.type === 'attributes') {
				if (isField(c.target)) mark(c.target);
			} else c.addedNodes.forEach((n) => n instanceof Element && scan(n));
		}
	});
	seen.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['placeholder', 'type'] });

	const down = (e: PointerEvent) => {
		const el = e.target;
		if (!isField(el) || !filled(el) || !onX(el, e.clientX, e.clientY)) return;
		if (e.pointerType === 'mouse' && e.button !== 0) return;
		e.preventDefault(); // (no caret placed, no selection started there)
		clear(el);
	};
	const move = (e: PointerEvent) => {
		const el = e.target;
		if (!isField(el)) return;
		const over = filled(el) && onX(el, e.clientX, e.clientY);
		if (over && !el.hasAttribute(POINTER)) {
			el.setAttribute(POINTER, '');
			el.style.cursor = 'pointer';
		} else if (!over && el.hasAttribute(POINTER)) {
			el.removeAttribute(POINTER);
			el.style.cursor = '';
		}
	};
	document.addEventListener('pointerdown', down, true);
	document.addEventListener('pointermove', move, true);
	return () => {
		seen.disconnect();
		document.removeEventListener('pointerdown', down, true);
		document.removeEventListener('pointermove', move, true);
	};
}
