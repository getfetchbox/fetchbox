<script lang="ts">
	// A band's members, or the bands a solo artist is in (MusicBrainz's, by id), as a row of
	// faces like a film's Cast & Crew: still in it first, then those who left (with their
	// years). Each opens their page in Music, else Add's dialog for them (by id: never a
	// namesake). Their photos one by one after (only what MusicBrainz links to them); none
	// known, or MusicBrainz not answering: no row. An artist's page and Add's dialog alike.
	// Then who they've made music with (credited with them: feats, duets), the most often
	// first, linked the same way: a row of its own, asked after (nothing waits).
	import { get, type S } from './api.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import CastList from './CastList.svelte';

	// as: its heading's look (an artist's page's h2, a person's page's row h3, Add's dialog's small)
	let { mbid, as = 'h2', onopen }: { mbid: string; as?: 'h2' | 'h3' | 'small'; onopen?: (href: string) => void } = $props();
	const PHOTOS = 8; // a row's (asked one at a time: MusicBrainz's one a second)
	let got = $state<S['MembersOut'] | null>(null);
	let withThem = $state<S['WorkedWithOut'] | null>(null);
	let photos = $state<Record<string, string>>({});
	let selfPerson = $state<number | null>(null); // (a solo artist on TMDB: their person page)
	// (the id itself, not the page's title it's read from: the page reads its title again,
	// when you come back to the tab or something of it changes, and the same artist's row
	// stays as it is rather than blanking and asking MusicBrainz again)
	const artist = $derived(mbid);
	$effect(() => {
		const id = artist;
		got = null;
		withThem = null;
		photos = {};
		selfPerson = null;
		let gone = false;
		const photosOf = async (ids: string[]) => {
			for (const m of ids.slice(0, PHOTOS)) {
				if (m in photos) continue;
				const ph = await get<S['PhotoOut']>('/music/artist-photo', { artist: m }).catch(() => null);
				if (gone) return;
				if (ph?.photo) photos[m] = ph.photo;
			}
		};
		(async () => {
			const r = await get<S['MembersOut']>('/music/members', { artist: id }).catch(() => null);
			if (gone) return;
			got = r;
			if (r?.people.some((p) => p.self))
				get<S['ArtistPersonOut']>(`/trending/explore/artist/${id}/person`)
					.then((x) => !gone && (selfPerson = x.tmdb_id ?? null))
					.catch(() => {});
			// (not in Add's dialog: reading all they're credited on takes MusicBrainz a few
			// seconds, which Add's own look-ups would wait behind)
			const w = as === 'small' ? null : await get<S['WorkedWithOut']>(`/trending/explore/artist/${id}/worked-with`).catch(() => null);
			if (gone) return;
			withThem = w;
			await photosOf((r?.people ?? []).map((p) => p.mbid));
			await photosOf((w?.people ?? []).map((p) => p.mbid));
		})();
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
	// who they've made music with: not the ones in the row above (a band's member, their band)
	const together = $derived.by(() => {
		const shown = new Set([artist, ...(got?.people ?? []).map((p) => p.mbid)]);
		return (withThem?.people ?? [])
			.filter((p) => !shown.has(p.mbid))
			.map((p) => ({
				name: p.name,
				photo_url: photos[p.mbid] ?? null,
				tmdb_id: null,
				imdb_id: null,
				character: null,
				job: null,
				role: tx.worked_on(p.releases),
				href: p.in_library ? `/title/${p.in_library}` : `/add?artist=${p.mbid}`
			}));
	});
	const heading = $derived(got?.kind === 'members' ? tx.band_members : got?.kind === 'solo' ? (got.people.length > 1 ? tx.band_artist_bands : tx.band_artist) : tx.band_member_of);
</script>

{#snippet rowOf(name: string, list: typeof people)}
	{#if as === 'small'}
		<div class="cast-row">
			<span class="small muted">{name}</span>
			<CastList cast={list} {onopen} />
		</div>
	{:else if as === 'h3'}
		<section class="row" aria-label={name}>
			<h3>{name}</h3>
			<CastList cast={list} {onopen} />
		</section>
	{:else}
		<h2>{name}</h2>
		<CastList cast={list} {onopen} />
	{/if}
{/snippet}

{#if people.length}{@render rowOf(heading, people)}{/if}
{#if together.length}{@render rowOf(tx.worked_with, together)}{/if}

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
