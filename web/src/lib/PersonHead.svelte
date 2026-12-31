<script lang="ts">
	// A person's page, its top: their picture, name, when and where they were born, their
	// biography (a few lines, More for the rest), and their pages on TMDB and IMDb (a
	// musician's page: MusicBrainz).
	import type { S } from './api.ts';
	import { loads } from './loads.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import { localUrl } from '#lib/i18n/links.ts';
	import { dayText } from './days.ts';
	import FollowButton from './FollowButton.svelte';

	// (a musician's page: no TMDB page, their MusicBrainz one)
	let { person, mbid = null }: { person: S['PersonInfo']; mbid?: string | null } = $props();
	let open = $state(false);
	let long = $state(false);
	let bio = $state<HTMLElement | null>(null);
	// (More only when the biography is cut off)
	$effect(() => {
		void person.biography;
		if (bio) long = bio.scrollHeight > bio.clientHeight + 2;
	});
	const facts = $derived(
		[
			person.birthday ? tx.person_born(dayText(person.birthday)) : '',
			person.place_of_birth ?? '',
			person.deathday ? tx.person_died(dayText(person.deathday)) : ''
		].filter(Boolean)
	);
	const initials = $derived(
		person.name
			.split(' ')
			.map((w) => w[0])
			.slice(0, 2)
			.join('')
	);
</script>

<header class="person">
	<!-- their initials until their photo has loaded (or for good: none, or it won't) -->
	<span class="face" aria-hidden="true">{initials}{#if person.photo_url}<img use:loads src={person.photo_url} alt="" />{/if}</span>
	<div class="text">
		<h1>{person.name}</h1>
		{#if facts.length}<p class="muted small facts">{facts.join(' · ')}</p>{/if}
		{#if person.biography}
			<p class="bio" class:open bind:this={bio}>{person.biography}</p>
			{#if long || open}<button type="button" class="link small" onclick={() => (open = !open)}>{open ? tx.person_less : tx.person_more}</button>{/if}
		{/if}
		<p class="follow-row"><FollowButton tmdbId={mbid ? 0 : person.tmdb_id} knownFor={person.known_for ?? null} {mbid} /></p>
		<p class="links small">
			{#if person.tmdb_id}<a href={localUrl(`https://www.themoviedb.org/person/${person.tmdb_id}`)} target="_blank" rel="noreferrer">TMDB ↗</a>{/if}
			{#if mbid}<a href={`https://musicbrainz.org/artist/${mbid}`} target="_blank" rel="noreferrer">MusicBrainz ↗</a>{/if}
			{#if person.imdb_id}<a href={`https://www.imdb.com/name/${person.imdb_id}/`} target="_blank" rel="noreferrer">IMDb ↗</a>{/if}
		</p>
	</div>
</header>

<style>
	.follow-row {
		margin: 0.5rem 0 0;
	}
	.person {
		display: flex;
		gap: 1.25rem;
		align-items: flex-start;
		margin: 0.5rem 0 1.5rem;
	}
	.face {
		position: relative;
		overflow: hidden;
		flex: 0 0 auto;
		width: 140px;
		aspect-ratio: 2 / 3;
		border-radius: 10px;
		background: var(--surface-2);
		border: 1px solid var(--border);
	}
	.face img {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.face {
		display: grid;
		place-items: center;
		font-size: 2rem;
		font-weight: 700;
		color: var(--muted);
	}
	.text {
		min-width: 0;
		flex: 1;
	}
	h1 {
		margin: 0 0 0.25rem;
		font-size: 1.6rem;
		line-height: 1.2;
	}
	.facts {
		margin: 0 0 0.6rem;
	}
	.bio {
		margin: 0;
		max-width: 70ch;
		line-height: 1.5;
		white-space: pre-line;
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 4;
		line-clamp: 4;
		overflow: hidden;
	}
	.bio.open {
		display: block;
		-webkit-line-clamp: unset;
		line-clamp: unset;
	}
	button.link {
		background: none;
		border: 0;
		padding: 0;
		margin-top: 0.25rem;
		color: var(--accent);
		cursor: pointer;
	}
	.links {
		display: flex;
		gap: 1rem;
		margin: 0.6rem 0 0;
	}
	.links a {
		color: var(--muted);
		text-decoration: none;
	}
	.links a:hover {
		color: var(--accent);
	}
	@media (max-width: 560px) {
		.face {
			width: 96px;
		}
		h1 {
			font-size: 1.3rem;
		}
	}
</style>
