<script lang="ts">
	import { tx } from '#lib/i18n/index.svelte.ts';
	// Settings > Users (admins): who signs in. Add someone (invite-only: there's no sign-up),
	// say who they are on your media server, and send them their invite: a message to copy
	// or share, or to email when email is set up. Switch them on or off; how their requests
	// are handled; a new link (a forgotten password); delete them.
	import { ago, ApiError, del, get, patch, post, type S } from './api.ts';
	import { ask as confirm, askText } from './dialogs.svelte.ts';
	import { session } from './session.svelte.ts';
	import { goto } from '$app/navigation';

	type U = S['UserOut'];
	type M = S['MediaUser'];
	let users = $state<U[] | null>(null);
	let opts = $state<S['InviteOptions'] | null>(null);
	let people = $state<M[]>([]);
	let error = $state('');
	let busy = $state<string | null>(null);
	let name = $state('');
	let email = $state('');
	let role = $state<'requester' | 'admin'>('requester');
	let pick = $state('new'); // "plex:7", "new": not on the server yet (invited onto it), "none"
	let canSave = $state(true); // Can save files: on for someone new
	let saving = $state<S['SavingNow'][]>([]); // who's saving what right now
	let adding = $state(false);
	let adding_mode = $state<'plex' | 'invite' | null>(null);
	let openPlex = $state(false);

	async function load() {
		try {
			[users, opts] = await Promise.all([get<U[]>('/users'), get<S['InviteOptions']>('/users/invite-options')]);
			people = await get<M[]>('/users/media-users').catch(() => []);
			saving = await get<S['SavingNow'][]>('/users/saving').catch(() => []);
		} catch (e) {
			error = e instanceof ApiError ? e.message : String(e);
		}
	}
	$effect(() => {
		load();
	});
	const key = (m: M | null | undefined) => (m ? `${m.kind}:${m.id}` : '');
	const byKey = (k: string) => people.find((m) => key(m) === k) ?? null;
	const label = (m: M) =>
		m.where === 'home' ? tx.person_home(m.name, !!m.managed) : m.where === 'friend' ? tx.person_friend(m.name) : m.name;
	// a protected Plex Home user: their Home PIN, to read their watchlist (asked once)
	async function withPin(m: M | null): Promise<M | null | undefined> {
		if (!m || !m.protected) return m;
		const pin = await askText(tx.home_pin_prompt(m.name), { ok: tx.link, password: true });
		return pin === null ? undefined : { ...m, pin };
	}
	// how requesters may sign in besides their password (Settings: requests.sign_in)
	let ways = $state<string[]>(['password']);
	async function loadWays() {
		const cfg = await get<{ config: { requests?: { sign_in?: string[] } } }>('/system/config').catch(() => null);
		ways = cfg?.config.requests?.sign_in ?? ['password'];
		openPlex = !!(cfg?.config.requests as { plex_open?: boolean } | undefined)?.plex_open;
	}
	$effect(() => {
		loadWays();
	});
	async function setWay(w: string, on: boolean) {
		const next = ['password', ...['plex', 'jellyfin', 'emby'].filter((x) => (x === w ? on : ways.includes(x)))];
		try {
			await patch('/system/config', { requests: { sign_in: next } });
			ways = next;
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		}
	}
	const hasPlex = $derived(people.some((m) => m.kind === 'plex') || opts?.server === 'Plex');
	// Plex people without a Fetchbox account yet
	const notAdded = $derived(
		people.filter((m) => m.kind === 'plex' && m.where !== 'server' && !(users ?? []).some((u) => u.media_user && key(u.media_user) === key(m)))
	);
	async function setOpen(on: boolean) {
		try {
			await patch('/system/config', { requests: { plex_open: on, sign_in: on ? ['password', 'plex'] : ways } });
			openPlex = on;
			await loadWays();
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		}
	}
	async function addFromPlex(m: M) {
		adding = true;
		error = '';
		try {
			const who = await withPin(m);
			if (who === undefined) return;
			const managed = m.managed; // no Plex sign-in of their own: a password instead
			if (!managed && !ways.includes('plex')) await setWay('plex', true);
			const u = await post<S['UserCreated']>('/users', { name: m.name, media_user: who, invite: managed });
			if (managed) openInvite(u, u.invite, u.invite_url);
			else openPlexNote(u);
			await load();
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			adding = false;
		}
	}
	// what to tell someone added from Plex (no link: they sign in with Plex)
	function openPlexNote(u: U | S['UserCreated']) {
		const base = opts?.public_url ?? location.origin;
		invite = {
			user: u,
			link: base,
			to: u.email ?? '',
			message: tx.plex_note_message(u.name, base)
		};
		copied = false;
		sent = '';
	}
	const serverKind = $derived(people.find((m) => m.kind !== 'plex')?.kind ?? (people.length ? 'plex' : ''));
	function watchlistLine(u: U): string {
		const w = u.watchlist;
		if (!w) return '';
		if (w.error) return tx.watchlist_error(w.error);
		if (!w.last_read) return tx.watchlist_not_read;
		const bits = [tx.wl_on_it(w.titles ?? 0), tx.wl_requested(w.requested)];
		if (w.already_there) bits.push(tx.wl_already_in(w.already_there, opts?.server || tx.the_library));
		return tx.watchlist_summary(bits.join(' · '), ago(w.last_read));
	}
	// a name, or an email, that matches someone on the server: suggested
	$effect(() => {
		const n = name.trim().toLowerCase();
		if (pick !== 'new' || !n) return;
		const hit = people.find((m) => m.name.toLowerCase() === n || m.name.toLowerCase().startsWith(n + ' '));
		if (hit) pick = key(hit);
	});
	const noServer = $derived(!!opts && !opts.server);
	const isPlex = $derived(opts?.server === 'Plex');
	const inviting = $derived(role === 'requester' && !noServer && pick === 'new'); // onto the server
	// a requester needs a way to get what they ask for: the server, or saving files
	const noWay = $derived(role === 'requester' && noServer && !canSave);
	const saveOnly = $derived(role === 'requester' && !noServer && pick === 'none'); // (saving is how they get things)
	const emailNeeded = $derived(inviting && isPlex); // (Plex emails its invite)
	const askEmail = $derived(emailNeeded || !!opts?.email); // (else nothing would use it)

	async function add(e: SubmitEvent) {
		e.preventDefault();
		if (!name.trim()) return;
		adding = true;
		error = '';
		try {
			const who = role === 'requester' && !inviting && !noServer && pick !== 'none' ? await withPin(byKey(pick)) : null;
			if (who === undefined) return; // (the PIN was cancelled)
			const u = await post<S['UserCreated']>('/users', {
				name: name.trim(),
				role,
				email: (askEmail && email.trim()) || null,
				media_user: who,
				new_account: inviting,
				can_save: role === 'admin' || saveOnly || canSave
			});
			openInvite(u, u.invite, u.invite_url);
			name = email = '';
			pick = 'new';
			canSave = true;
			await load();
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			adding = false;
		}
	}
	async function change(u: U, body: Record<string, unknown>) {
		busy = u.id;
		error = '';
		try {
			await patch(`/users/${u.id}`, body);
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			busy = null;
			await load();
		}
	}
	async function newLink(u: U) {
		const got = await post<S['InviteOut']>(`/users/${u.id}/invite`, {});
		openInvite(u, got.invite, got.invite_url);
	}
	// Someone else: their sessions end. You: every one of yours, this one too (asked first),
	// then the sign-in page.
	async function signOutEverywhere(u: U) {
		const self = u.id === me;
		if (self && !(await confirm(tx.sign_out_everywhere_confirm, tx.sign_out_everywhere, true))) return;
		try {
			await post(`/users/${u.id}/sign-out`, {});
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
			return;
		}
		if (self) {
			session.me = null;
			await goto('/login');
		}
	}

	async function remove(u: U) {
		const msg = tx.delete_user_confirm(u.name);
		if (!(await confirm(msg, tx.delete, true))) return;
		busy = u.id;
		try {
			await del(`/users/${u.id}`);
			await load();
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			busy = null;
		}
	}

	// ---- the invite: a message to copy, share or email ------------------------------------
	const TEMPLATE_KEY = 'fetchbox-invite-message';
	const DEFAULT = $derived(tx.invite_default);
	function template(): string {
		try {
			return localStorage.getItem(TEMPLATE_KEY) || DEFAULT;
		} catch {
			return DEFAULT;
		}
	}
	type Invite = { user: U | S['UserCreated']; link: string; message: string; to: string };
	let invite = $state<Invite | null>(null);
	let copied = $state(false);
	let sending = $state(false);
	let sent = $state('');
	function openInvite(user: U | S['UserCreated'], path: string, full: string | null) {
		const link = full ?? location.origin + path;
		if (user.new_on === 'plex') {
			// invited onto Plex: accept Plex's invite, then Sign in with Plex at this link
			invite = { user, link, message: tx.plex_invite_message(user.name, link), to: user.email ?? '' };
			copied = false;
			sent = '';
			return;
		}
		const server = !opts?.server ? '' : user.new_on ? tx.invite_server_new(opts.server) : tx.invite_server(opts.server);
		const message = template().replaceAll('{name}', user.name).replaceAll('{link}', link).replaceAll('{server}', server);
		invite = { user, link, message, to: user.email ?? '' };
		copied = false;
		sent = '';
	}
	// the wording kept for next time (the name and the link put back as placeholders)
	function keepWording() {
		if (!invite) return;
		const server = opts?.server ? tx.invite_server(opts.server) : '';
		let t = invite.message.replaceAll(invite.link, '{link}').replaceAll(invite.user.name, '{name}');
		if (server) t = t.replaceAll(server, '{server}');
		try {
			if (t.includes('{link}')) localStorage.setItem(TEMPLATE_KEY, t);
		} catch {
			/* not kept: the default next time */
		}
	}
	async function copy() {
		if (!invite) return;
		keepWording();
		try {
			await navigator.clipboard.writeText(invite.message);
			copied = true;
		} catch {
			copied = false;
		}
	}
	const canShare = typeof navigator !== 'undefined' && 'share' in navigator;
	async function share() {
		if (!invite) return;
		keepWording();
		try {
			await navigator.share({ title: 'Fetchbox', text: invite.message });
		} catch {
			/* closed, or not allowed: the message is still there to copy */
		}
	}
	async function sendEmail() {
		if (!invite || !invite.to.trim()) return;
		keepWording();
		sending = true;
		error = '';
		try {
			await post(`/users/${invite.user.id}/invite/email`, {
				to: invite.to.trim(),
				subject: tx.invited_you(opts?.from_name ?? 'Fetchbox'),
				message: invite.message
			});
			sent = invite.to.trim();
			await load();
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			sending = false;
		}
	}
	// the link only works at home: no public address, and this page is on a home address
	const homeOnly = $derived.by(() => {
		if (opts?.public_url || typeof location === 'undefined') return false;
		const h = location.hostname;
		return h === 'localhost' || h.endsWith('.local') || /^(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(h) || !h.includes('.');
	});

	// plugins' media kinds (Comics, Books) too: what someone may request
	let pluginKinds = $state<S['MediaKindOut'][]>([]);
	$effect(() => {
		get<S['MediaKindOut'][]>('/plugins/kinds')
			.then((k) => (pluginKinds = k))
			.catch(() => {});
	});
	const KINDS: [string, string][] = $derived([
		['movie', tx.tab_movies],
		['series', tx.tab_tv],
		['music', tx.tab_music],
		...pluginKinds.map((k): [string, string] => [k.id, k.name])
	]);
	const allows = (u: U, k: string) => !u.kinds || u.kinds.includes(k);
	// the extra versions each may ask for: movie and TV profiles (none ticked: the main only)
	let videoProfiles = $state<S['ProfileOut'][]>([]);
	$effect(() => {
		get<S['ProfileOut'][]>('/quality-profiles')
			.then((ps) => (videoProfiles = ps.filter((p) => p.kind === 'movie' || p.kind === 'series')))
			.catch(() => {});
	});
	function toggleVersion(u: U, id: string, on: boolean) {
		const now = videoProfiles.map((p) => p.id).filter((x) => (x === id ? on : (u.version_profiles ?? []).includes(x)));
		change(u, { version_profiles: now });
	}
	function toggleKind(u: U, k: string, on: boolean) {
		const now = KINDS.map(([x]) => x).filter((x) => (x === k ? on : allows(u, x)));
		change(u, now.length === KINDS.length ? { every_kind: true } : { kinds: now });
	}
	const WAYS: Record<string, string> = $derived({ password: tx.way_password, plex: 'Plex', jellyfin: 'Jellyfin', emby: 'Emby' });
	const me = $derived(session.me?.id);
	let expanded = $state<string | null>(null);
	let checking = $state<string | null>(null);
	// a requester on the media server: linked, invited onto it, or neither (can't request)
	const server = $derived(opts?.server || tx.media_server);
	const linkedHere = (u: U) => !!u.media_user && (!opts?.server || u.media_user.kind === opts.server.toLowerCase());
	function onServer(u: U): string {
		if (u.new_on === 'plex') return tx.invited_to_plex_waiting;
		if (u.new_on) return tx.account_made_on_password(server);
		return linkedHere(u) ? tx.linked_to(server, u.media_user!.name) : tx.no_account_linked(server);
	}
	const cantRequest = (u: U) => u.role === 'requester' && !linkedHere(u) && !u.new_on && !u.can_save;
	const savingOf = (u: U) => saving.find((x) => x.user_id === u.id);
	// one line under their name: where they are, and their requests
	function summary(u: U): string {
		if (u.role === 'admin') return u.invite_pending ? tx.admin_no_password : tx.manages_fetchbox;
		const parts = [
			...(u.can_save && !linkedHere(u) && !u.new_on
				? [noServer ? tx.saves_files_tag : tx.saves_files_no_account(server)]
				: [onServer(u), ...(u.can_save ? [tx.saves_files_tag] : [])]),
			u.auto_approve ? tx.approved_automatically : tx.you_approve,
			tx.n_requests(u.requests)
		];
		if (u.watchlist && !u.watchlist.error) parts.push(tx.watchlist_followed);
		return parts.join(' · ');
	}
	// a person's watchlist titles, and what became of each (shown on asking)
	let titles = $state<Record<string, S['WatchlistTitle'][]>>({});
	async function loadTitles(u: U) {
		titles = { ...titles, [u.id]: await get<S['WatchlistTitle'][]>(`/users/${u.id}/watchlist`).catch(() => []) };
	}
	function fate(t: S['WatchlistTitle']): string {
		if (t.state === 'requested') return tx.fate_requested;
		if (t.state === 'in_library') return t.reason?.includes('already in') ? t.reason.slice(t.reason.indexOf('already in')) : tx.fate_already_here;
		return t.reason ? tx.fate_skipped_why(t.reason) : tx.fate_skipped;
	}
	let tested = $state<Record<string, string>>({});
	async function testNotify(u: U) {
		tested = { ...tested, [u.id]: tx.sending_ellipsis };
		try {
			const r = await post<S['TestSent']>(`/users/${u.id}/notify-test`, {});
			const bits = [r.email && tx.email_to(r.email), r.push && tx.push_to(r.push)].filter(Boolean);
			tested = { ...tested, [u.id]: bits.join(' · ') || tx.nothing_to_send_to };
		} catch (err) {
			tested = { ...tested, [u.id]: err instanceof ApiError ? err.message : String(err) };
		}
	}
	async function checkNow(u: U) {
		checking = u.id;
		error = '';
		try {
			await post(`/users/${u.id}/watchlist/check`, {});
			if (titles[u.id]) await loadTitles(u);
			await load();
		} catch (err) {
			error = err instanceof ApiError ? err.message : String(err);
		} finally {
			checking = null;
		}
	}
	const serverName = $derived(opts?.server || 'the media server');
</script>

<div class="card stack">
	<p class="muted small">
		{noServer ? tx.friends_and_family_save : tx.friends_and_family_can_ask_for(opts?.server || tx.your_media_server)}
		<a href="https://github.com/getfetchbox/fetchbox/blob/main/docs/requests.md" target="_blank" rel="noreferrer">{tx.how_it_works}</a>
	</p>
	{#if noServer}
		<p class="notice info small">
			{tx.no_server_they_save} <a href="/settings/media-servers">{tx.connect_plex_jellyfin_or_emby}</a>{tx.jellyfin_is_free}
		</p>
	{/if}
	<div class="adders">
		{#if hasPlex}<button class:primary={adding_mode !== 'plex'} class:on={adding_mode === 'plex'} onclick={() => (adding_mode = adding_mode === 'plex' ? null : 'plex')}>{tx.add_from_plex}</button>{/if}
		<button class:on={adding_mode === 'invite'} onclick={() => (adding_mode = adding_mode === 'invite' ? null : 'invite')}>{tx.invite_someone}</button>
		{#if hasPlex}<span class="muted small">{tx.add_or_invite_hint}</span>{/if}
	</div>

	{#if adding_mode === 'plex'}
		<!-- the people you share Plex with, not in Fetchbox yet: one click each -->
		<div class="panel">
			<p class="small muted">{tx.people_you_share_plex_with_they}</p>
			{#if notAdded.length}
				<ul class="plexlist">
					{#each notAdded as m (key(m))}
						<li>
							<span>{m.name} <span class="muted small">{m.where === 'home' ? (m.managed ? tx.plex_home_managed : tx.plex_home) : tx.friend}</span></span>
							<button class="small" disabled={adding} onclick={() => addFromPlex(m)}>{tx.add_4}</button>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="small">{tx.everyone_you_share_plex_with_is}</p>
			{/if}
		</div>
	{:else if adding_mode === 'invite'}
		<!-- anyone else: a link to choose a password -->
		<form class="panel add" onsubmit={add}>
			<label class="grow">{tx.name} <input bind:value={name} placeholder={tx.sam} maxlength="100" /></label>
			<label>{tx.role}
				<select bind:value={role}>
					<option value="requester">{tx.requester}</option>
					<option value="admin">{tx.admin}</option>
				</select>
			</label>
			{#if role === 'requester' && !noServer}
				<label class="grow wide">{tx.their_account(server)}
					<select bind:value={pick}>
						<option value="new">{tx.not_on_yet_invite(server)}</option>
						<option value="none">{tx.none_they_save_files}</option>
						{#each people.filter((m) => !(users ?? []).some((x) => x.media_user && key(x.media_user) === key(m))) as m (key(m))}
							<option value={key(m)}>{label(m)}</option>
						{/each}
					</select>
				</label>
			{/if}
			{#if askEmail}
				<label class="grow">{tx.email}
					<input type="email" bind:value={email} required={emailNeeded} placeholder={emailNeeded ? tx.plex_sends_invite_here : tx.optional_to_email_the_link} maxlength="320" />
				</label>
			{/if}
			{#if role === 'requester'}
				<div class="full save-choice">
					{#if !saveOnly}<label class="switch"><input type="checkbox" bind:checked={canSave} /> {tx.can_save_files}</label>{/if}
					<p class="hint small">{tx.can_save_files_hint}{#if canSave || saveOnly}<br /><span class="muted">{tx.files_from_your_connection}</span>{/if}</p>
					{#if noWay}<p class="hint small warn-text">{tx.no_server_needs_save}</p>{/if}
				</div>
			{/if}
			{#if inviting}
				<p class="hint small full">
					{isPlex ? tx.invite_onto_plex_hint : tx.invite_onto_server_hint(server)}
					{#if isPlex && opts?.plex_pass === false}<br /><span class="warn-text">{tx.plex_pass_away_from_home}</span>{/if}
				</p>
			{/if}
			<div class="full submit">
				<button class="primary" disabled={adding || !name.trim() || (emailNeeded && !email.trim()) || noWay}>{adding ? tx.adding_ellipsis : tx.create_invite}</button>
			</div>
		</form>
	{/if}

	{#if invite}
		<div class="notice info invite stack">
			<strong>{tx.send_their_invite(invite.user.name)}</strong>
			<textarea bind:value={invite.message} rows="4" aria-label={tx.invite_message}></textarea>
			{#if homeOnly}
				<p class="small warn-text">{tx.this_link_only_works_on_your} <a href="/settings/network">{tx.settings_network}</a>.</p>
			{/if}
			<div class="row wrap">
				<button class="small" onclick={copy}>{copied ? tx.copied_check : tx.copy_message}</button>
				{#if canShare}<button class="small" onclick={share}>{tx.share}</button>{/if}
				{#if opts?.email}
					<span class="mail">
						<input type="email" bind:value={invite.to} placeholder={tx.their_email} aria-label={tx.their_email} />
						<button class="small" onclick={sendEmail} disabled={sending || !invite.to.trim()}>{sending ? tx.sending_ellipsis : tx.send_by_email}</button>
					</span>
				{/if}
				<button class="small" onclick={() => (invite = null)}>{tx.done}</button>
			</div>
			{#if sent}<p class="small ok-text">{tx.emailed_to(sent)}</p>{/if}
			{#if !opts?.email}<p class="small muted">{tx.to_email_invites_set_up_email} <a href="/settings/notifications">{tx.notifications}</a>.</p>{/if}
		</div>
	{/if}
	{#if error}<p class="notice error">{error}</p>{/if}


	{#if users === null}
		<p class="muted">{tx.loading}</p>
	{:else}
		<ul class="users">
			{#each users as u (u.id)}
				{@const isOpen = expanded === u.id}
				<li class:off={!u.enabled} class:open={isOpen}>
					<!-- the row: who, and a line of what matters; click to change anything -->
					<button class="row-head" aria-expanded={isOpen} onclick={() => (expanded = isOpen ? null : u.id)}>
						<span class="avatar" aria-hidden="true">{u.name.slice(0, 1).toUpperCase()}</span>
						<span class="names">
							<span class="line1">
								<strong>{u.name}{u.id === me ? tx.you_suffix : ''}</strong>
								<span class="tag">{u.role === 'admin' ? tx.role_admin : tx.role_requester}</span>
								{#if !u.enabled}<span class="tag warn">{tx.off}</span>{/if}
								{#if u.invite_pending}<span class="tag warn">{tx.invite_not_used}</span>{/if}
								{#if cantRequest(u)}<span class="tag warn">{tx.cant_request}</span>{/if}
								{#if savingOf(u)}<span class="tag accent">{tx.saving_now(savingOf(u)!.name)}</span>{/if}
								{#if u.watchlist?.error}<span class="tag warn">{tx.watchlist_problem}</span>{/if}
								{#if u.waiting}<span class="tag accent">{tx.waiting(u.waiting)}</span>{/if}
							</span>
							<span class="muted small">{summary(u)}</span>
						</span>
						<span class="chev" aria-hidden="true">{isOpen ? '▾' : '▸'}</span>
					</button>

					{#if isOpen}
						<div class="details">
							{#if u.role === 'requester'}
								{#if !noServer}<section>
									<h4>{opts?.server || tx.media_server}</h4>
									<label class="field">{tx.their_account(server)}
										<select
											value={key(u.media_user)}
											disabled={busy === u.id}
											onchange={async (e) => {
												const target = e.currentTarget;
												const who = await withPin(byKey(target.value));
												if (who === undefined) target.value = key(u.media_user);
												else change(u, { media_user: who });
											}}
										>
											<option value="">{u.new_on === 'plex' ? tx.invited_to_plex_waiting : tx.not_linked}</option>
											{#if u.media_user && !byKey(key(u.media_user))}<option value={key(u.media_user)}>{u.media_user.name}</option>{/if}
											{#each people as m (key(m))}<option value={key(m)}>{label(m)}</option>{/each}
										</select>
									</label>
									<p class="hint small">
										{linkedHere(u) ? tx.linked_keep_until_watched : u.new_on ? onServer(u) : u.can_save ? tx.optional_to_watch(server) : tx.needed_to_request(server)}
									</p>
									{#if u.watchlist}
										<div class="wl" class:bad={!!u.watchlist.error}>
											<span class="small">{watchlistLine(u)}</span>
											<span class="wl-buttons">
												{#if u.watchlist.titles}
													<button class="small" onclick={() => (titles[u.id] ? (titles = { ...titles, [u.id]: undefined as never }) : loadTitles(u))}>
														{titles[u.id] ? tx.hide_titles : tx.show_titles}
													</button>
												{/if}
												<button class="small" disabled={checking === u.id} onclick={() => checkNow(u)}>{checking === u.id ? tx.checking_ellipsis : tx.check_now}</button>
											</span>
											{#if titles[u.id]}
												<ul class="wl-titles">
													{#each titles[u.id] as t (t.name + t.seen_at)}
														<li class="small">
															<span>{t.name}{t.year ? ` (${t.year})` : ''} <span class="muted">· {t.kind === 'series' ? tx.kind_show : tx.kind_movie}</span></span>
															<span class="fate {t.state}">{fate(t)}</span>
														</li>
													{:else}
														<li class="small muted">{tx.nothing_read_from_it_yet}</li>
													{/each}
												</ul>
											{/if}
										</div>
									{/if}
								</section>{/if}

								<section>
									<h4>{tx.requests}</h4>
									<label class="field">{tx.when_they_request_something}
										<select value={u.auto_approve ? 'auto' : 'ask'} disabled={busy === u.id} onchange={(e) => change(u, { auto_approve: e.currentTarget.value === 'auto' })}>
											<option value="ask">{tx.ask_me_first}</option>
											<option value="auto">{tx.approve_it_automatically}</option>
										</select>
									</label>
									<div class="field">
										<span>{tx.they_can_request}</span>
										<span class="checks" role="group" aria-label={tx.what_they_can_request}>
											{#each KINDS as [k, label] (k)}
												<label class="switch"><input type="checkbox" checked={allows(u, k)} disabled={busy === u.id} onchange={(e) => toggleKind(u, k, e.currentTarget.checked)} /> {label}</label>
											{/each}
										</span>
									</div>
									<label class="switch">
										<input type="checkbox" checked={u.keep_forever} disabled={busy === u.id} onchange={(e) => change(u, { keep_forever: e.currentTarget.checked })} />
										{tx.they_can_choose_to_keep_things}
									</label>
									<div class="field">
										<label class="switch">
											<input type="checkbox" checked={u.can_save} disabled={busy === u.id} onchange={(e) => change(u, { can_save: e.currentTarget.checked })} />
											{tx.can_save_files}
										</label>
										<p class="hint small">{tx.can_save_files_hint}</p>
									</div>
									{#if videoProfiles.length}
										<div class="field">
											<span>{tx.versions_they_can_ask_for}</span>
											<span class="checks" role="group" aria-label={tx.versions_they_can_ask_for}>
												{#each videoProfiles as p (p.id)}
													<label class="switch"><input type="checkbox" checked={(u.version_profiles ?? []).includes(p.id)} disabled={busy === u.id} onchange={(e) => toggleVersion(u, p.id, e.currentTarget.checked)} /> {p.name} · {p.kind === 'movie' ? tx.tab_movies : tx.tab_tv}</label>
												{/each}
											</span>
											{#if !(u.version_profiles ?? []).length}<span class="muted small">{tx.versions_main_only}</span>{/if}
										</div>
									{/if}
								</section>
							{/if}

							<section>
								<h4>{tx.notify_them}</h4>
								<p class="hint small">{tx.besides_the_bell_in_fetchbox}</p>
								<div class="notify">
									<label class="switch">
										<input type="checkbox" checked={u.notify_email} disabled={busy === u.id || !opts?.email} onchange={(e) => change(u, { notify_email: e.currentTarget.checked })} />
										{tx.by_email}
									</label>
									<input
										type="email"
										placeholder={tx.their_email}
										value={u.email ?? ''}
										aria-label={tx.their_email}
										onchange={(e) => change(u, { email: e.currentTarget.value })}
									/>
								</div>
								{#if !opts?.email}<p class="hint small">{tx.to_email_set_up_email_under} <a href="/settings/notifications">{tx.notifications}</a>.</p>{/if}
								<label class="field">{tx.push_to_their_phone_ntfy}
									<input
										placeholder={tx.https_ntfy_sh_a_topic_only}
										value={u.ntfy_url ?? ''}
										spellcheck="false"
										onchange={(e) => change(u, { ntfy_url: e.currentTarget.value })}
									/>
								</label>
								{#if u.notify_email || u.ntfy_url}
									<div class="actions">
										<button class="small" onclick={() => testNotify(u)}>{tx.send_a_test}</button>
										{#if tested[u.id]}<span class="small muted">{tested[u.id]}</span>{/if}
									</div>
								{/if}
							</section>

							<section>
								<h4>{tx.account}</h4>
								<label class="switch" title={u.id === me ? tx.cant_switch_yourself_off : ''}>
									<input type="checkbox" checked={u.enabled} disabled={busy === u.id || u.id === me} onchange={(e) => change(u, { enabled: e.currentTarget.checked })} />
									{tx.allowed_to_sign_in}
								</label>
								<p class="hint small">
									{tx.signs_in_with(u.invite_pending ? tx.nothing_yet_invite_unused : u.signs_in_with.map((w) => WAYS[w] ?? w).join(tx.or_word) || '—', u.email ? ` · ${u.email}` : '')}
								</p>
								<div class="actions">
									<button class="small" onclick={() => newLink(u)}>{u.invite_pending ? tx.send_new_invite : tx.send_new_password_link}</button>
									<button class="small" onclick={() => signOutEverywhere(u)}>{tx.sign_out_everywhere}</button>
									{#if u.id !== me}
										<button class="small" onclick={() => change(u, { role: u.role === 'admin' ? 'requester' : 'admin' })}>{u.role === 'admin' ? tx.make_requester : tx.make_admin}</button>
										<button class="small danger" onclick={() => remove(u)}>{tx.delete}</button>
									{/if}
								</div>
							</section>
						</div>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
	{#if !noServer && hasPlex}
		<div class="ways small">
			<label class="switch"><input type="checkbox" checked={openPlex} onchange={(e) => setOpen(e.currentTarget.checked)} /> {tx.anyone_i_share_plex_with_can}</label>
			<span class="muted">{tx.off_only_people_added_here}</span>
		</div>
	{/if}
</div>

<style>
	.add {
		display: flex;
		flex-wrap: wrap;
		gap: 0.6rem;
		align-items: flex-end;
	}
	.add .grow {
		flex: 1 1 11rem;
		min-width: 0;
	}
	.add select {
		width: auto;
		max-width: 100%;
	}
	.add .wide {
		flex-basis: 16rem;
	}
	.add .grow select {
		width: 100%;
	}
	.add .full {
		flex-basis: 100%;
		margin: 0;
	}
	.invite textarea {
		width: 100%;
		box-sizing: border-box;
		resize: vertical;
		font: inherit;
	}
	.wrap {
		flex-wrap: wrap;
		gap: 0.4rem;
	}
	.mail {
		display: inline-flex;
		gap: 0.4rem;
		flex: 1 1 16rem;
		min-width: 0;
	}
	.mail input {
		flex: 1;
		min-width: 0;
	}
	.warn-text {
		color: var(--warn);
		margin: 0;
	}
	.ok-text {
		color: var(--ok);
		margin: 0;
	}
	.invite p {
		margin: 0;
	}
	.adders {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
	}
	.adders button.on {
		border-color: var(--accent);
		color: var(--accent);
	}
	.panel {
		padding: 0.75rem;
		border: 1px solid var(--border);
		border-radius: var(--radius);
		background: var(--surface-2);
	}
	.panel p {
		margin: 0 0 0.5rem;
	}
	.plexlist {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.35rem;
	}
	.plexlist li {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 0.5rem;
		overflow-wrap: anywhere;
	}
	.ways {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.4rem 1rem;
	}
	.users {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.5rem;
	}
	.users li {
		border: 1px solid var(--border);
		border-radius: var(--radius);
		background: var(--surface);
	}
	.users li.open {
		border-color: color-mix(in srgb, var(--accent) 45%, var(--border));
	}
	.row-head {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		width: 100%;
		padding: 0.65rem 0.8rem;
		border: 0;
		background: transparent;
		color: inherit;
		text-align: left;
		cursor: pointer;
		font: inherit;
	}
	.row-head:hover {
		background: var(--surface-2);
	}
	.users li.off .avatar,
	.users li.off strong {
		opacity: 0.55;
	}
	.avatar {
		flex: none;
		width: 2.2rem;
		height: 2.2rem;
		border-radius: 50%;
		display: grid;
		place-items: center;
		background: var(--surface-2);
		font-weight: 700;
	}
	.names {
		flex: 1;
		display: grid;
		gap: 0.15rem;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.line1 {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.3rem 0.5rem;
	}
	.tag {
		font-size: 0.72rem;
		padding: 0.05rem 0.5rem;
		border-radius: 999px;
		border: 1px solid var(--border);
		color: var(--muted);
		white-space: nowrap;
	}
	.tag.warn {
		color: var(--warn);
		border-color: currentColor;
	}
	.tag.accent {
		color: var(--accent);
		border-color: currentColor;
	}
	.chev {
		flex: none;
		color: var(--muted);
	}
	.details {
		display: grid;
		gap: 1rem;
		padding: 0.3rem 0.9rem 0.9rem;
		border-top: 1px solid var(--border);
	}
	section {
		display: grid;
		gap: 0.5rem;
		padding-top: 0.6rem;
	}
	h4 {
		margin: 0;
		font-size: 0.8rem;
		text-transform: uppercase;
		letter-spacing: 0.04em;
		color: var(--muted);
	}
	.field {
		display: grid;
		gap: 0.25rem;
		max-width: 26rem;
	}
	.notify {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.4rem 0.8rem;
		max-width: 26rem;
	}
	.notify input[type='email'] {
		flex: 1 1 12rem;
		min-width: 0;
	}
	.field > span:first-child {
		font-size: 0.9rem;
	}
	.adders > span {
		align-self: center;
	}
	.submit {
		display: flex;
		justify-content: flex-end;
	}
	.checks {
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem 1rem;
	}
	.hint {
		margin: 0;
		color: var(--muted);
	}
	.wl {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem;
		padding: 0.5rem 0.7rem;
		border-radius: calc(var(--radius) - 2px);
		background: var(--surface-2);
	}
	.wl.bad {
		color: var(--warn);
	}
	.wl-buttons {
		display: inline-flex;
		gap: 0.4rem;
	}
	.wl-titles {
		flex-basis: 100%;
		list-style: none;
		margin: 0.2rem 0 0;
		padding: 0;
		display: grid;
		gap: 0.3rem;
	}
	.wl-titles li {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: 0.2rem 0.75rem;
		padding-top: 0.3rem;
		border-top: 1px solid var(--border);
		overflow-wrap: anywhere;
	}
	.fate {
		color: var(--muted);
	}
	.fate.requested {
		color: var(--accent);
	}
	.switch {
		display: inline-flex;
		align-items: center;
		gap: 0.45rem;
	}
	.switch input {
		width: auto;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem;
	}
	.danger {
		color: var(--error);
	}
</style>
