<script lang="ts">
	import { tx } from '#lib/i18n/index.svelte.ts';
	// A title's cast, then who made it (director or creators first, then writers, composer,
	// cinematographer, editor): a row of faces that scrolls sideways. One who also acts keeps
	// their place in the cast, labelled with their job too.
	// Each opens that person's page in Fetchbox (what else they acted in, directed or made),
	// with TMDB's data; without it (a cast from Wikidata or TVmaze: no TMDB key) their IMDb
	// page. The title page and Add's dialog alike. A band's members (BandPeople): each with
	// its own link (their page in Music, or Add's dialog for them) and words under it.
	import type { S } from './api.ts';
	import { loads } from './loads.ts';

	// (in a window, like Add's: it goes to a person's page its own way: its Back entry off)
	type Member = S['CastMember'] & { href?: string | null; role?: string };
	let { cast, onopen }: { cast: Member[]; onopen?: (href: string) => void } = $props();
	function open(e: MouseEvent, href: string) {
		if (!onopen || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
		e.preventDefault();
		onopen(href);
	}
	const JOBS = ['director', 'creator', 'writer', 'composer', 'cinematography', 'editor'];
	const jobName = (m: S['CastMember']) =>
		({ director: tx.cast_director, creator: tx.cast_creator, writer: tx.cast_writer, composer: tx.cast_composer, cinematography: tx.cast_cinematography, editor: tx.cast_editor })[m.job ?? ''] ?? '';
	// actors first, in billing order; then the crew by job (a list saved before this order too)
	function crewRank(m: S['CastMember']) {
		if (!m.job || m.character) return 0;
		const r = JOBS.indexOf(m.job);
		return 1 + (r < 0 ? JOBS.length : r);
	}
	const people = $derived(cast.map((m, i) => ({ m, i })).sort((a, b) => crewRank(a.m) - crewRank(b.m) || a.i - b.i).map((x) => x.m));
	const roleOf = (m: Member) => m.role ?? [jobName(m), m.character].filter(Boolean).join(' · ');
	const hrefOf = (m: Member) => m.href ?? (m.tmdb_id ? `/add?person=${m.tmdb_id}` : m.imdb_id ? `https://www.imdb.com/name/${m.imdb_id}/` : null);
</script>

<div class="cast">
	{#each people as m, i (i)}
		{@const href = hrefOf(m)}
		{@const inside = !!href && href.startsWith('/')}
		<svelte:element this={href ? 'a' : 'div'} role={href ? 'link' : undefined} class="person" {href} target={href && !inside ? '_blank' : null} rel={href && !inside ? 'noreferrer' : null} title={!href ? null : m.href ? m.name : inside ? tx.person_works(m.name) : `${m.name} on IMDb`} onclick={inside && href ? (e: MouseEvent) => open(e, href) : null}>
			<!-- their initials until their photo has loaded (or for good: none, or it won't) -->
			<span class="face">{m.name.split(' ').map((w) => w[0]).slice(0, 2).join('')}{#if m.photo_url}<img use:loads src={m.photo_url} alt="" loading="lazy" />{/if}</span>
			<span class="who">{m.name}</span>
			{#if roleOf(m)}<span class="muted small role" class:job={!!m.job}>{roleOf(m)}</span>{/if}
		</svelte:element>
	{/each}
</div>

<style>
	/* cast */
	.cast {
		display: flex;
		gap: 1rem;
		overflow-x: auto;
		/* room for a hovered photo's outline (see the Library's shelves) */
		padding: 5px 5px 0.6rem;
		margin: -5px -5px 0;
	}
	.cast::-webkit-scrollbar {
		height: 6px;
	}
	.cast::-webkit-scrollbar-track {
		background: transparent;
	}
	.cast::-webkit-scrollbar-thumb {
		background: var(--border);
		border-radius: 3px;
	}
	/* a slim scrollbar in the theme's colours: Chrome, Edge and Safari style it below
	   (no arrow buttons); Firefox, which can't, gets the standard properties */
	@supports not selector(::-webkit-scrollbar) {
		.cast {
			scrollbar-width: thin;
			scrollbar-color: var(--border) transparent;
		}
		.cast:hover {
			scrollbar-color: var(--muted) transparent;
		}
	}
	.cast::-webkit-scrollbar-button {
		display: none;
	}
	.cast::-webkit-scrollbar-thumb:hover {
		background: var(--muted);
	}
	a.person {
		color: var(--text);
		text-decoration: none;
	}
	a.person:hover .who {
		color: var(--accent);
	}
	a.person:hover .face,
	a.person:focus-visible .face {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	.person {
		flex: 0 0 92px;
		display: grid;
		justify-items: center;
		text-align: center;
		gap: 0.15rem;
	}
	.person .face {
		position: relative;
		overflow: hidden;
		width: 76px;
		height: 76px;
		border-radius: 50%;
		background: var(--surface-2);
		border: 1px solid var(--border);
	}
	.person .face img {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.person .face {
		display: grid;
		place-items: center;
		font-weight: 700;
		color: var(--muted);
	}
	.who {
		font-size: 0.85rem;
		font-weight: 600;
		line-height: 1.2;
	}
	.role {
		line-height: 1.2;
	}
	.role.job {
		color: var(--text);
	}
</style>
