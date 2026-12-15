// When a dialog closes, the browser puts focus back on what opened it (a search result's
// card, a row, a button). Closed with Escape, that focus shows as a highlight that stays
// on the row however the mouse moves. So: once any dialog closes, focus on a row, card or
// button is let go (a text box or list keeps it). Tab still carries on from that place.

const KEEP = 'input, textarea, select, [contenteditable="true"]';

function onClose() {
	// after the browser has put focus back (it does so as the dialog closes)
	setTimeout(() => {
		const el = document.activeElement;
		if (el instanceof HTMLElement && el !== document.body && !el.matches(KEEP) && !el.closest('dialog[open]')) {
			el.blur();
		}
	}, 0);
}

/** Once, at start: every dialog on every page from then on. */
export function letGoAfterDialogs(): () => void {
	// "close" doesn't bubble: listened for on its way down (capture)
	document.addEventListener('close', onClose, true);
	return () => document.removeEventListener('close', onClose, true);
}

/** A dialog's close × (.dialog-x) never keeps focus: a dialog opening focuses its first
 *  focusable element, which would be the × (with a focus ring, on phones too); it's for
 *  pointers and fingers (Escape and Cancel close a dialog from the keyboard). A click on it
 *  still closes the dialog. */
export function closeButtonsTakeNoFocus(): () => void {
	const on = (e: FocusEvent) => {
		const t = e.target;
		if (t instanceof HTMLElement && t.classList.contains('dialog-x')) t.blur();
	};
	document.addEventListener('focusin', on, true);
	return () => document.removeEventListener('focusin', on, true);
}
