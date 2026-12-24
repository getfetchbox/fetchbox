<script lang="ts" module>
	/** A title's status, the same everywhere: Library, Add, Discover, the Calendar, a title's page. */
	export type StatusTone = 'acquired' | 'inplex' | 'missing' | 'waiting' | 'downloading' | 'upcoming' | 'unmonitored' | 'ready';
</script>

<script lang="ts">
	// One shape per status, centred (not a text character: those sit on their line's
	// baseline): ✓ have it, ▶ on the media server, a magnifier looking for it (out, monitored,
	// searched for by itself), a dashed ring still to get (out, monitored, searched for only
	// when asked), ↓ downloading, a clock not out yet, ‖ not monitored; a plain arrow (no tray), downloadable now (not a title's state:
	// one not in the library, violet). Its colour is its parent's (currentColor).
	let { tone }: { tone: StatusTone } = $props();
</script>

<svg class="status-icon" viewBox="0 0 16 16" aria-hidden="true">
	{#if tone === 'acquired'}<path d="M3.5 8.4l3 3 6-6.6" />
	{:else if tone === 'inplex'}<path class="solid" d="M5.6 3.9v8.2l6.6-4.1z" />
	{:else if tone === 'missing'}<circle cx="7" cy="7" r="3.7" /><path d="M9.8 9.8l3.2 3.2" />
	{:else if tone === 'waiting'}<circle class="dashed" cx="8" cy="8" r="5.2" />
	{:else if tone === 'downloading'}<path d="M8 3.2v7.2M4.9 7.5L8 10.6l3.1-3.1M4.2 13.3h7.6" />
	{:else if tone === 'upcoming'}<circle cx="8" cy="8" r="5.6" /><path d="M8 5.1v3.2l2.1 1.4" />
	{:else if tone === 'ready'}<path d="M8 2.8v9.4M3.9 8.3L8 12.4l4.1-4.1" />
	{:else}<rect class="solid" x="4.9" y="4.4" width="2.1" height="7.2" rx="0.7" /><rect class="solid" x="9" y="4.4" width="2.1" height="7.2" rx="0.7" />{/if}
</svg>

<style>
	.status-icon {
		width: 1em;
		height: 1em;
		flex: none;
		fill: none;
		stroke: currentColor;
		stroke-width: 1.9;
		stroke-linecap: round;
		stroke-linejoin: round;
	}
	.status-icon .dashed {
		stroke-dasharray: 3.3 2.145; /* (six even dashes round its ring) */
	}
	.status-icon .solid {
		fill: currentColor;
		stroke: none;
	}
</style>
