<script lang="ts">
	import StatusIcon, { type StatusTone } from './StatusIcon.svelte';

	// A title's status as a pill: its icon and its words. On a phone, the icon alone (in a
	// small circle, its colour), the words still there for screen readers and as its hover
	// text, with the detail where it's known ("Not out yet · 2027-03-16"). `full`: the words
	// on a phone too (a title's own page has the room); `icon`: the icon alone everywhere (Add's
	// results and dialog: to save space).
	let { tone, label, detail = '', full = false, icon = false }: { tone: StatusTone; label: string; detail?: string; full?: boolean; icon?: boolean } = $props();
	const words = $derived(label.replace(/^✓\s*/, ''));
	const hover = $derived(detail ? `${words} · ${detail}` : words);
</script>

<span class="smark {tone}" class:full class:icon title={hover}><StatusIcon {tone} /><span class="words">{words}</span></span>

<style>
	.smark {
		display: inline-flex;
		align-items: center;
		gap: 0.3em;
		padding: 0.1rem 0.5rem;
		border-radius: 999px;
		border: 1px solid currentColor;
		color: var(--muted);
		white-space: nowrap;
		line-height: 1.3;
	}
	.acquired,
	.inplex {
		color: var(--ok);
	}
	/* one meaning per colour: green you have it, blue Fetchbox is on it (looking for it,
	   downloading), orange your move (still to get), grey nothing to do yet */
	.waiting {
		color: var(--warn);
	}
	.missing,
	.downloading {
		color: var(--accent);
	}
	.ready {
		color: var(--ready, #a78bfa); /* (downloadable now: violet, no title state uses it) */
	}
	/* the icon alone, in a circle (the words kept for screen readers and as hover text):
	   `icon` everywhere, the rest on a phone */
	.smark.icon {
		width: 1.75em;
		height: 1.75em;
		padding: 0;
		justify-content: center;
		border-radius: 50%;
	}
	.smark.icon .words {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip-path: inset(50%);
		white-space: nowrap;
	}
	@media (max-width: 600px) {
		.smark:not(.full) {
			width: 1.75em;
			height: 1.75em;
			padding: 0;
			justify-content: center;
			border-radius: 50%;
		}
		.smark:not(.full) .words {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
	}
</style>
