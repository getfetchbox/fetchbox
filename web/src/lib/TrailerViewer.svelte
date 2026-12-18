<script lang="ts" module>
	/** The YouTube video's id in a trailer's address (watch?v=…, youtu.be/…), or null. */
	export function youtubeId(url: string | null | undefined): string | null {
		if (!url) return null;
		try {
			const u = new URL(url);
			if (u.hostname === 'youtu.be') return u.pathname.slice(1) || null;
			if (/(^|\.)youtube\.com$/.test(u.hostname)) return u.searchParams.get('v');
		} catch {
			// not an address
		}
		return null;
	}
</script>

<script lang="ts">
	// Trailers played over the page in the same viewer as the pictures (Shoji): the count
	// and arrows only when there's more than one (YouTube's player shows each one's name);
	// × or Esc closes it (and stops it); one that can't play here opens on YouTube in a
	// new tab.
	import type { S } from '#lib/api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import Slides from './Slides.svelte';

	// (start: the second to begin from, as a card's preview got to)
	type Video = S['Video'] & { start?: number };
	// the ones playing (a title's, or one season's); null: closed
	let { trailers = $bindable(null) }: { trailers: Video[] | null } = $props();
</script>

<Slides
	slides={(trailers ?? []).map((v) => ({ url: v.url, alt: v.name ?? tx.trailer, video: v.url, start: v.start }))}
	bind:at={
		() => (trailers?.length ? 0 : null),
		(v) => {
			if (v === null) trailers = null;
		}
	}
/>
