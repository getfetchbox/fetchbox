// Sideways rows of posters (Add's Explore rows, Complete your collections): the same
// scrolling everywhere. A `.track` holds the row (`.scroller`) and its ‹ › (RowArrows).

const rowOf = (el: Element | null | undefined) => el?.closest('.track')?.querySelector<HTMLElement>('.scroller') ?? null;

/** ‹ › clicked (a mouse; fingers and trackpads scroll the row themselves): most of a row on. */
export function slide(e: MouseEvent, dir: -1 | 1): void {
	const row = rowOf(e.currentTarget as HTMLElement);
	row?.scrollBy({ left: dir * row.clientWidth * 0.85, behavior: 'smooth' });
}

/** A row dragged with a mouse scrolls it (fingers and trackpads scroll it already); a drag
 *  isn't a click on the poster it started on. `moved`: told when a drag starts. */
export function dragScroll(row: HTMLElement, moved0?: () => void) {
	let onMove = moved0;
	let x0 = 0;
	let left0 = 0;
	let down = false;
	let moved = false;
	const start = (e: PointerEvent) => {
		if (e.pointerType !== 'mouse' || e.button !== 0) return;
		down = true;
		moved = false;
		x0 = e.clientX;
		left0 = row.scrollLeft;
	};
	const move = (e: PointerEvent) => {
		if (!down) return;
		const dx = e.clientX - x0;
		if (!moved && Math.abs(dx) > 6) {
			moved = true;
			row.classList.add('dragging');
			onMove?.();
		}
		if (moved) row.scrollLeft = left0 - dx;
	};
	const end = () => {
		down = false;
		row.classList.remove('dragging');
	};
	const click = (e: MouseEvent) => {
		if (moved) {
			e.preventDefault();
			e.stopPropagation();
			moved = false;
		}
	};
	const drag = (e: DragEvent) => e.preventDefault();
	row.addEventListener('pointerdown', start);
	window.addEventListener('pointermove', move);
	window.addEventListener('pointerup', end);
	row.addEventListener('click', click, true);
	row.addEventListener('dragstart', drag);
	return {
		update: (fn?: () => void) => (onMove = fn),
		destroy: () => {
			row.removeEventListener('pointerdown', start);
			window.removeEventListener('pointermove', move);
			window.removeEventListener('pointerup', end);
			row.removeEventListener('click', click, true);
			row.removeEventListener('dragstart', drag);
		}
	};
}

/** A row at its start or end: that way's button hidden (data-start, data-end on the track). */
export function ends(track: HTMLElement) {
	const row = track.querySelector<HTMLElement>('.scroller');
	if (!row) return;
	const mark = () => {
		track.toggleAttribute('data-start', row.scrollLeft <= 4);
		track.toggleAttribute('data-end', row.scrollLeft + row.clientWidth >= row.scrollWidth - 4);
	};
	mark();
	row.addEventListener('scroll', mark, { passive: true });
	const seen = new ResizeObserver(mark);
	seen.observe(row);
	for (const c of row.children) seen.observe(c); // (posters arriving or leaving)
	const kids = new MutationObserver(() => {
		for (const c of row.children) seen.observe(c);
		mark();
	});
	kids.observe(row, { childList: true });
	return { destroy: () => (row.removeEventListener('scroll', mark), seen.disconnect(), kids.disconnect()) };
}
