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
	// A trailer played over the page in the same viewer as the pictures (Shoji): × or Esc
	// closes it (and stops it); one that can't play here opens on YouTube in a new tab.
	import { tx } from '#lib/i18n/index.svelte.ts';
	import Slides from './Slides.svelte';

	let { url = $bindable(null) }: { url: string | null } = $props();
</script>

<Slides
	slides={url ? [{ url, alt: tx.trailer, video: url }] : []}
	bind:at={
		() => (url ? 0 : null),
		(v) => {
			if (v === null) url = null;
		}
	}
/>
