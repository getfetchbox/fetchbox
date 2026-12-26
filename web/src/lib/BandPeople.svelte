<script lang="ts">
	// A band's members, or the bands a solo artist is in (MusicBrainz's, by id), as a row of
	// faces like a film's Cast & Crew: still in it first, then those who left (with their
	// years). Each opens their page in Music, else Add's dialog for them (by id: never a
	// namesake). Their photos one by one after (only what MusicBrainz links to them); none
	// known, or MusicBrainz not answering: no row. An artist's page and Add's dialog alike.
	import { get, type S } from './api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import CastList from './CastList.svelte';

	// as: its heading's look (an artist's page's h2, a person's page's row h3, Add's dialog's small)
	let { mbid, as = 'h2', onopen }: { mbid: string; as?: 'h2' | 'h3' | 'small'; onopen?: (href: string) => void } = $props();
	const PHOTOS = 12; // (asked one at a time: MusicBrainz's one a second)
	let got = $state<S['MembersOut'] | null>(null);
	let photos = $state<Record<string, string>>({});
	let selfPerson = $state<number | null>(null); // (a solo artist on TMDB: their person page)
	$effect(() => {
		const id = mbid;
		got = null;
		photos = {};
		selfPerson = null;
		let gone = false;
		get<S['MembersOut']>('/music/members', { artist: id })
			.then(async (r) => {
				if (gone) return;
				got = r;
				if (r.people.some((p) => p.self))
					get<S['ArtistPersonOut']>(`/trending/explore/artist/${id}/person`)
						.then((x) => !gone && (selfPerson = x.tmdb_id ?? null))
						.catch(() => {});
				for (const p of r.people.slice(0, PHOTOS)) {
					const ph = await get<S['PhotoOut']>('/music/artist-photo', { artist: p.mbid }).catch(() => null);
					if (gone) return;
					if (ph?.photo) photos[p.mbid] = ph.photo;
				}
			})
			.catch(() => {});
		return () => (gone = true);
	});
	// (joined and left the same year: that year)
	const span = (p: S['BandPersonOut']) => (!p.begin_year && !p.end_year ? '' : p.begin_year === p.end_year ? `${p.begin_year}` : `${p.begin_year ?? ''}–${p.end_year ?? ''}`);
	const years = (p: S['BandPersonOut']) =>
		p.current ? (p.begin_year ? tx.member_since(p.begin_year) : '') : [tx.member_former, span(p)].filter(Boolean).join(' · ');
	const people = $derived(
		(got?.people ?? []).map((p) => ({
			name: p.name,
			photo_url: photos[p.mbid] ?? null,
			tmdb_id: null,
			imdb_id: null,
			character: null,
			job: null,
			role: p.self ? tx.band_solo_artist : years(p),
			href: hrefOf(p)
		}))
	);
	// a member: their page in Music, else their own page (their music; on TMDB too, their
	// person page); the solo artist themselves: their person page when they're on TMDB (on
	// their own page otherwise: no link, or their page when it's Add's dialog for them)
	function hrefOf(p: S['BandPersonOut']): string | null {
		if (p.self) return selfPerson ? `/add?person=${selfPerson}` : p.in_library ? null : `/add?artist=${p.mbid}`;
		return p.in_library ? `/title/${p.in_library}` : `/add?artist=${p.mbid}`;
	}
	const heading = $derived(got?.kind === 'members' ? tx.band_members : got?.kind === 'solo' ? (got.people.length > 1 ? tx.band_artist_bands : tx.band_artist) : tx.band_member_of);
</script>

{#if people.length}
	{#if as === 'small'}
		<div class="cast-row">
			<span class="small muted">{heading}</span>
			<CastList cast={people} {onopen} />
		</div>
	{:else if as === 'h3'}
		<section class="row" aria-label={heading}>
			<h3>{heading}</h3>
			<CastList cast={people} {onopen} />
		</section>
	{:else}
		<h2>{heading}</h2>
		<CastList cast={people} {onopen} />
	{/if}
{/if}

<style>
	.cast-row {
		display: grid;
		gap: 0.3rem;
		min-width: 0;
	}
	/* (a person's page: like its rows' headings) */
	.row {
		min-width: 0;
		margin-bottom: 1.75rem;
	}
	.row h3 {
		margin: 0 0 0.85rem;
		font-size: 1.1rem;
		line-height: 1.3;
	}
</style>
