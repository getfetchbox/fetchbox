// Back closes a window (the Add dialog, a request's): opening one adds a history entry
// (the address stays), so the phone's or browser's Back closes it instead of leaving the
// page; closing it any other way (×, Cancel, Esc, done) takes that entry back off.
//
//	const mh = modalHistory('add');
//	$effect(() => mh.onBack(close));   // Back pressed while it's open: close it
//	mh.opened();                       // when it opens (again while open: nothing)
//	onclose: mh.closed();              // however it closed
//	mh.leave(url);                     // going elsewhere from it: its entry off, then there
//
// (Its own record of the entry, not page.state's: that may not have caught up yet right
// after opening, and a check then would close it at once.)

import { goto, pushState } from '$app/navigation';
import { page } from '$app/state';

export function modalHistory(key: string) {
	let inEntry = false; // its entry is the current one
	return {
		/** It's open: an entry for it (once). */
		opened() {
			if (inEntry) return;
			inEntry = true;
			pushState('', { ...page.state, modal: key });
		},
		/** Back pressed while it's open (its entry left): ``close`` called. Returns the
		 * cleanup (for $effect). */
		onBack(close: () => void): () => void {
			const on = () => {
				if (!inEntry) return;
				inEntry = false;
				close();
			};
			window.addEventListener('popstate', on);
			return () => window.removeEventListener('popstate', on);
		},
		/** It closed (×, Cancel, Esc, added): its entry off, unless Back already took it.
		 * Resolves once that's done (the router settled: the focus is safe to hand back). */
		closed(): Promise<void> {
			if (!inEntry) return Promise.resolve();
			inEntry = false;
			return new Promise<void>((done) => {
				const settle = () => setTimeout(done, 0);
				window.addEventListener('popstate', settle, { once: true });
				setTimeout(done, 3000); // (no popstate at all: not waited on forever; a slow one is)
				history.back();
			});
		},
		/** Somewhere else from it (a title's page): its entry off first, then that page, so
		 * Back from there comes back here, not to the window. (Not by replacing the entry:
		 * the router then takes Back for a window change only, and the page stays.) */
		async leave(url: string) {
			if (inEntry) {
				inEntry = false;
				await new Promise<void>((done) => {
					window.addEventListener('popstate', () => done(), { once: true });
					history.back();
				});
			}
			return goto(url);
		}
	};
}
