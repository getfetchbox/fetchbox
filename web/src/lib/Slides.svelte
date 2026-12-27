<script lang="ts" module>
	// One picture of a set, and what it is ("Scene 2", "#61"); or a video (a YouTube
	// address: a trailer), played in the same viewer
	export type Slide = { url: string; alt: string; video?: string; start?: number };
</script>

<script lang="ts">
	// Pictures (or a trailer) opened large over everything, in Shoji (its own look: arrows,
	// ×, the count, swipes, zoom, fullscreen). `at` is the one shown, null: closed. Opened
	// from inside a dialog (an Add dialog), it's placed inside that dialog: a dialog is
	// above everything else and the rest of the page can't be used while it's open.
	// Pictures at a size to fit the screen, their small versions as stand-ins while they
	// load; the next two are fetched ahead. A trailer that can't play here says so in its
	// slide, with a link to it on YouTube (the slides stay open; no tab opened by itself).
	import { Gallery } from '@michaelyagi/shoji/core';
	import { Fullscreen } from '@michaelyagi/shoji/plugins/fullscreen';
	import { Video } from '@michaelyagi/shoji/plugins/video';
	import { Zoom } from '@michaelyagi/shoji/plugins/zoom';
	import '@michaelyagi/shoji/style.css';
	import { i18n, tx } from '#lib/i18n/index.svelte.ts';
	import { localUrl } from '#lib/i18n/links.ts';
	import { fitting, small } from './imageSizes.ts';

	let { slides, at = $bindable(null) }: { slides: Slide[]; at: number | null } = $props();

	/** The YouTube video's id in an address (watch?v=…, youtu.be/…), or null. */
	function youtubeId(url: string): string | null {
		try {
			const u = new URL(url);
			if (u.hostname === 'youtu.be') return u.pathname.slice(1) || null;
			if (/(^|\.)youtube\.com$/.test(u.hostname)) return u.searchParams.get('v');
		} catch {
			// not an address
		}
		return null;
	}

	const items = $derived(
		slides.map((s) => {
			const id = s.video ? youtubeId(s.video) : null;
			return id
				? { id: s.video!, src: s.video!, alt: s.alt, video: { provider: 'youtube' as const, id, url: localUrl(s.video!), ...(s.start ? { start: s.start } : {}) } }
				: { id: s.url, src: fitting(s.url), thumb: small(s.url), alt: s.alt };
		})
	);

	// the dialog open on top (an Add dialog), if any: the viewer goes inside it
	const topDialog = (): HTMLElement | null => {
		const open = [...document.querySelectorAll<HTMLDialogElement>('dialog[open]')].filter((d) => d.matches(':modal'));
		return open.at(-1) ?? null;
	};

	let gallery = $state.raw<Gallery | null>(null);
	// the counter ("2 / 9") only when there's more than one to step through
	const options = (counter: boolean) => ({
			items: [],
			counter,
			preload: 2,
			container: topDialog,
			plugins: [Zoom, Fullscreen, Video],
			locale: { close: tx.close, previous: tx.previous_picture, next: tx.next_picture },
			video: {
				onEmbedError: 'link',
				noCookie: true,
				// YouTube's own settings: no captions (it shows them by itself when muted, or as
				// the viewer's account asks), its text in Fetchbox's language
				captions: 'off',
				language: i18n.lang,
				locale: { videoUnavailable: tx.trailer_cant_play_here, watchVideo: tx.watch_on_youtube.replace('YouTube', '{provider}') }
			}
		});
	// A trailer plays as its slide is shown (opening the viewer, or an arrow, is the click a
	// browser wants before sound); one left is paused by Shoji, and carries on where it was
	// when it's shown again. Its player is ready a moment after the slide: tried till then.
	type Playable = HTMLElement & { play?: () => unknown; paused?: boolean };
	let playing = 0;
	function playShown(g: Gallery) {
		const mine = ++playing;
		const until = Date.now() + 15000;
		const attempt = () => {
			if (mine !== playing || !g.isOpen) return;
			const player = g.getActiveMedia()?.querySelector<Playable>('.shoji-slide-provider-video');
			if (!player) return; // (a picture)
			if (typeof player.play === 'function') {
				if (player.paused !== false) Promise.resolve(player.play()).catch(() => {});
				return;
			}
			if (Date.now() < until) setTimeout(attempt, 200);
		};
		attempt();
	}
	// (a reinit() clears listeners: attached again after one)
	const wire = (g: Gallery) => {
		g.on('afterSlide', ({ to }) => {
			if (at !== null) at = to;
			playShown(g);
		});
		g.on('afterOpen', () => playShown(g));
		g.on('close', () => {
			playing++;
			at = null;
		});
	};
	let counterShown = true;
	$effect(() => {
		const g = new Gallery(document.createElement('div'), options(true));
		counterShown = true;
		wire(g);
		gallery = g;
		return () => {
			g.destroy();
			gallery = null;
		};
	});
	// open at `at` (the set as it is then), close when it's null
	$effect(() => {
		const g = gallery;
		const want = at;
		if (!g) return;
		if (want !== null && !g.isOpen && items.length) {
			const counter = items.length > 1;
			if (counter !== counterShown) {
				g.reinit(options(counter));
				wire(g);
				counterShown = counter;
			}
			g.updateSlides(items, want);
			g.open(want);
		} else if (want === null && g.isOpen) g.close();
	});
</script>
