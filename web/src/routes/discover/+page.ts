import { redirect } from '@sveltejs/kit';

// Discover is called Explore now: old links and bookmarks go there
export function load() {
	redirect(308, '/explore');
}
