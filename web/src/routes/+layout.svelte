<script lang="ts">
	import { srv } from '#lib/i18n/serverText.ts';
	import { tx } from '#lib/i18n/index.svelte.ts';
	import '#lib/app.css';
	import { liveReload } from '#lib/live.svelte.ts';
	import { afterNavigate, beforeNavigate, goto } from '$app/navigation';
	import { tick } from 'svelte';
	import { modalHistory } from '#lib/modalHistory.svelte.ts';
	import { page } from '$app/state';
	import { get, post, rate, SignedOut, type Download, type S } from '#lib/api.ts';
	import { session } from '#lib/session.svelte.ts';
	import ThemePicker from '#lib/ThemePicker.svelte';
	import Dialogs from '#lib/Dialogs.svelte';
	import Chooser from '#lib/Chooser.svelte';
	import Bell from '#lib/Bell.svelte';
	import TopSearch from '#lib/TopSearch.svelte';
	import { isAdmin } from '#lib/signIn.ts';
	import { showFullTextOnHover } from '#lib/fullText.ts';
	import { closeButtonsTakeNoFocus, letGoAfterDialogs } from '#lib/dialogFocus.ts';
	import { clearableFields } from '#lib/clearable.ts';
	import { i18n } from '#lib/i18n/index.svelte.ts';
	import { loadPluginWords } from '#lib/i18n/pluginWords.ts';
	import { loadTitleNames } from '#lib/i18n/titles.svelte.ts';
	import { bannerText, isStale, watchServer } from '#lib/serverWatch.svelte.ts';
	import { untrack } from 'svelte';
	import { systemWords } from '#lib/hostWords.ts';
	import { pointerGone, rowKey, trackPointer } from '#lib/keys.svelte.ts';
	// signed out (sign-in, an invite): this browser's last language; signed in, the account's
	i18n.fromBrowser();
	// text cut short anywhere shows in full on hover
	$effect(() => showFullTextOnHover());
	// a dialog closed with Escape leaves no highlight on the row that opened it
	$effect(() => letGoAfterDialogs());
	$effect(() => closeButtonsTakeNoFocus());
	$effect(() => clearableFields()); // (every text field: an × to empty it)

	let { children } = $props();

	// the server's version and start, checked every few seconds while signed in: an update or
	// restart is said to everyone with a page open, and the page reloads once it's back; a
	// page that missed one (asleep) loads fully on its next click (never old pages against a
	// new server)
	$effect(() => {
		if (!session.me) return;
		return untrack(() => watchServer()); // (its own state isn't this effect's)
	});
	beforeNavigate(({ to, cancel, willUnload }) => {
		if (!isStale() || willUnload || !to?.url) return;
		cancel();
		location.href = to.url.href;
	});
	const serverSays = $derived(bannerText());

	// An admin sees everything (and Requests once someone can request); a requester (a
	// friend or family member) only Explore and their own requests.
	const admin = $derived(isAdmin(session.me));
	let asks = $state<S['Summary'] | null>(null);
	const nav = $derived(
		admin
			? [
					{ href: '/', label: tx.nav_library },
					{ href: '/add', label: tx.nav_add },
					...(asks?.requesters ? [{ href: '/requests', label: tx.nav_requests }] : []),
					{ href: '/calendar', label: tx.nav_calendar },
					{ href: '/queue', label: tx.nav_queue },
					{ href: '/activity', label: tx.nav_activity },
					{ href: '/settings', label: tx.nav_settings }
				]
			: [
					{ href: '/explore', label: tx.nav_discover },
					{ href: '/requests', label: tx.nav_my_requests }
				]
	);
	async function loadAsks() {
		if (!admin) return;
		try {
			asks = await get<S['Summary']>('/requests/summary');
		} catch {
			asks = null;
		}
	}
	$effect(() => {
		void page.url.pathname;
		if (!admin) return;
		loadAsks();
		const t = setInterval(loadAsks, 60_000);
		return () => clearInterval(t);
	});
	// a requester's pages: Explore and My requests (anything else: Explore; /discover is
	// its old address)
	const REQUESTER_PAGES = ['/explore', '/discover', '/requests'];
	$effect(() => {
		const p = page.url.pathname;
		if (session.me && !admin && !isOpen(p) && !REQUESTER_PAGES.some((r) => p.startsWith(r))) {
			goto('/explore', { replaceState: true });
		}
	});
	const isOpen = (p: string) => p === '/login' || p.startsWith('/invite/');
	const open = { includes: isOpen };

	async function check() {
		try {
			const me = await get<S['Me']>('/auth/me');
			await i18n.use(me.language); // before the page shows: no flash of another language
			void loadPluginWords(me.language);
			void loadTitleNames(me.language);
			session.me = me;
		} catch (e) {
			session.me = null;
			if (e instanceof SignedOut && !open.includes(page.url.pathname)) {
				await goto(`/login?next=${encodeURIComponent(page.url.pathname)}`);
			}
		} finally {
			session.checked = true;
		}
	}

	async function loadHost() {
		if (!admin) return;
		try {
			const status = await get<S['StatusInfo']>('/system/status');
			session.host = status.host ?? null;
			session.version = status.version;
		} catch {
			session.host = null;
		}
	}

	async function loadHealth() {
		if (!session.me || !admin) return;
		try {
			session.health = await get<S['HealthReport']>('/system/health');
		} catch {
			session.health = null;
		}
	}

	// Downloads at a glance: running / queued counts, overall progress, speed.
	let downloads = $state<Download[]>([]);
	let attention = $state(0);
	async function loadDownloads() {
		if (!session.me || !admin) return;
		try {
			const [d, imports] = await Promise.all([
				get<Download[]>('/downloads'),
				get<S['ImportOut'][]>('/imports')
			]);
			downloads = d;
			attention = imports.filter((i) => i.status === 'needs_attention').length;
		} catch {
			/* the queue page shows errors; the bar just keeps its last state */
		}
	}
	// reloaded when a download or import changes (live: see live.svelte.ts); while one is
	// downloading, every few seconds anyway for its speed, which changes all the time
	$effect(() => {
		if (!session.me || !admin) return;
		loadDownloads();
		const stop = liveReload(['download.*', 'import.*', 'release.grabbed'], loadDownloads, {
			fallbackMs: 3000,
			settleMs: 1000,
			backupMs: () => (downloads.some((d) => d.status === 'downloading') ? 5000 : 60_000)
		});
		// back to this tab: Health fresh at once too
		const back = () => {
			if (document.visibilityState === 'visible') loadHealth();
		};
		document.addEventListener('visibilitychange', back);
		return () => (stop(), document.removeEventListener('visibilitychange', back));
	});
	const inFlight = $derived(downloads.filter((d) => ['queued', 'downloading', 'paused'].includes(d.status)));
	const running = $derived(inFlight.filter((d) => d.status === 'downloading'));
	const speed = $derived(inFlight.reduce((n, d) => n + (d.live?.download_rate ?? 0), 0));
	const overall = $derived.by(() => {
		const sized = inFlight.filter((d) => d.size);
		const total = sized.reduce((n, d) => n + (d.size ?? 0), 0);
		return total ? sized.reduce((n, d) => n + (d.size ?? 0) * d.progress, 0) / total : 0;
	});
	const summary = $derived(
		inFlight.length === 0
			? tx.no_downloads
			: [
					running.length ? tx.n_downloading(running.length) : null,
					inFlight.length - running.length ? tx.n_waiting(inFlight.length - running.length) : null
				]
					.filter(Boolean)
					.join(', ')
	);

	async function signOut() {
		await post('/auth/logout');
		session.me = null;
		await goto('/login');
	}

	$effect(() => {
		void page.url.pathname;
		if (!session.me) check();
	});

	// A fresh install: the setup opens by itself, from the library, once a visit (skipping it
	// or finishing it stops that for good)
	let setupOffered = false;
	$effect(() => {
		if (!session.me || !admin || page.url.pathname !== '/' || setupOffered) return;
		setupOffered = true;
		try {
			if (sessionStorage.getItem('fb-setup-offered')) return;
			sessionStorage.setItem('fb-setup-offered', '1');
		} catch {
			// no storage: still once per page load
		}
		get<S['SetupStatus']>('/system/setup')
			.then((s) => (s.show ? goto('/setup') : undefined))
			.catch(() => {});
	});

	$effect(() => {
		void page.url.pathname; // fresh on every page change, and once a minute
		if (!session.me) return;
		if (!session.host) loadHost();
		loadHealth();
		// at once when a check changes; once a minute underneath
		return liveReload(['system.health_changed'], loadHealth, { fallbackMs: 60_000, settleMs: 100 });
	});

	const active = (href: string) =>
		href === '/' ? page.url.pathname === '/' || page.url.pathname.startsWith('/title') : page.url.pathname.startsWith(href);
	const health = $derived(session.health);
	const problems = $derived(health?.checks.filter((c) => c.status !== 'ok') ?? []);
	// phones: the menu is one line, scrolled sideways when it doesn't fit; its edges fade
	// where there's more (so a cut-off "Settings" reads as more to scroll, not missing)
	let navEl = $state<HTMLElement | null>(null);
	let navMore = $state({ left: false, right: false });
	function navEdges() {
		const n = navEl;
		if (!n) return;
		navMore = { left: n.scrollLeft > 1, right: n.scrollLeft + n.clientWidth < n.scrollWidth - 1 };
	}
	$effect(() => {
		const n = navEl;
		if (!n) return;
		navEdges();
		const ro = new ResizeObserver(navEdges);
		ro.observe(n);
		return () => ro.disconnect();
	});

	// The bar is always one line: when the menu doesn't fit beside the search and the icons
	// (a narrower window, a phone, one more link such as Requests, a longer language), the
	// menu goes into a drawer from the side, opened with ☰. Measured, not guessed: the menu
	// shown, and if the bar then takes a second line, the drawer instead.
	let barEl = $state<HTMLElement | null>(null);
	let brandEl = $state<HTMLElement | null>(null);
	let rightEl = $state<HTMLElement | null>(null);
	let drawerMode = $state(false);
	const SEARCH_LEAST = 7.5; // (the search box's width beside the menu, in rem)
	// measured without changing anything: the logo, the whole menu (laid out even while it's
	// in the drawer, just not shown), the icons and the search box at its least, beside
	// each other; more than the bar holds: the drawer
	function fit() {
		const b = barEl;
		if (!b || !navEl || !brandEl || !rightEl) return;
		if (window.matchMedia('(max-width: 640px)').matches) return void (drawerMode = true);
		const css = getComputedStyle(b);
		const room = b.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight);
		const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
		const gap = rem * 1.25; // (the bar's gap beside the menu)
		const search = rightEl.querySelector<HTMLElement>('.ts');
		const icons = rightEl.getBoundingClientRect().width - (search?.getBoundingClientRect().width ?? 0) + SEARCH_LEAST * rem;
		// (the menu's own width: its links side by side, however it's laid out just now)
		const links = [...navEl.children] as HTMLElement[];
		const navGap = parseFloat(getComputedStyle(navEl).columnGap) || 0;
		const menu = links.reduce((w, a) => w + a.getBoundingClientRect().width, 0) + navGap * Math.max(0, links.length - 1);
		const need = brandEl.getBoundingClientRect().width + gap + menu + gap + icons;
		const drawerNow = need > room + 0.5;
		if (drawerNow !== drawerMode) drawerMode = drawerNow;
	}
	$effect(() => {
		const b = barEl;
		if (!b) return;
		void nav.length; // (one more link, or one less: measured again)
		void i18n.lang;
		void tick().then(() => untrack(fit));
		let last = b.clientWidth;
		const ro = new ResizeObserver(() => {
			if (b.clientWidth !== last) {
				last = b.clientWidth;
				fit();
			}
		});
		ro.observe(b);
		// (the menu's or the icons' own width changing: a badge, downloads starting)
		const inner = new ResizeObserver(() => fit());
		if (navEl) inner.observe(navEl);
		if (rightEl) inner.observe(rightEl);
		return () => (ro.disconnect(), inner.disconnect());
	});
	// the drawer: the menu from the side (Back, Esc, a link or a click beside it closes it)
	let drawer = $state(false);
	let burger = $state<HTMLButtonElement | null>(null);
	let drawerEl = $state<HTMLElement | null>(null);
	const dh = modalHistory('menu');
	$effect(() => dh.onBack(() => (drawer = false)));
	let closing: Promise<void> = Promise.resolve();
	async function openDrawer() {
		await closing; // (its last closing's history step done first)
		drawer = true;
		dh.opened();
		await tick();
		drawerEl?.querySelector<HTMLElement>('a.active, a')?.focus();
	}
	async function closeDrawer() {
		if (!drawer) return;
		drawer = false;
		closing = dh.closed();
		await closing;
		burger?.focus(); // (after its history step: the focus back on ☰ stays there)
	}
	// a link in it: the drawer's history entry off first, then there (Back from there comes
	// back to this page, not to the drawer)
	function go(e: MouseEvent, href: string) {
		if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
		e.preventDefault();
		drawer = false;
		void dh.leave(href);
	}
	afterNavigate(() => {
		drawer = false;
	});
	$effect(() => {
		if (!drawerMode) drawer = false;
	});
</script>

<!-- ← → (A D) along any row that scrolls sideways (keys.svelte.ts) -->
<svelte:window onkeydown={rowKey} onpointermove={trackPointer} onblur={pointerGone} />
<svelte:document onpointerleave={pointerGone} />

{#if session.me && !open.includes(page.url.pathname)}
	<header class:drawer-mode={drawerMode}>
		<div class="bar" bind:this={barEl}>
			{#if drawerMode}
				<button type="button" class="burger" bind:this={burger} aria-label={tx.menu} aria-expanded={drawer} aria-controls="nav-drawer" onclick={() => (drawer ? closeDrawer() : openDrawer())}>
					<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16" /></svg>
					{#if admin && asks?.pending}<span class="burger-dot" aria-hidden="true"></span>{/if}
				</button>
			{/if}
			<a class="brand" bind:this={brandEl} href={admin ? '/' : '/explore'} aria-label={tx.fetchbox}>
				<img src="/favicon.svg" alt="" width="24" height="24" />
				<span class="brand-name">{tx.fetchbox}</span>
			</a>
			<nav bind:this={navEl} class:more-left={navMore.left} class:more-right={navMore.right} onscroll={navEdges}>
				{#each nav as n (n.href)}
					<a href={n.href} class:active={active(n.href)}>
						{n.label}{#if n.href === '/requests' && admin && asks?.pending}<span class="waiting" title={tx.waiting_for_you_2(asks.pending)}>{asks.pending}</span>{/if}
					</a>
				{/each}
			</nav>
			<div class="row right" bind:this={rightEl}>
				<!-- the one search box: everything, from every page -->
				<TopSearch requester={!admin} />
				{#if admin}
				<a
					class="dl"
					class:idle={inFlight.length === 0}
					href="/queue"
					title={inFlight.length ? [summary, ...inFlight.map((d) => `${d.name}: ${Math.floor(d.progress * 100)}%`)].join('\n') : tx.nothing_downloading}
				>
					<span class="arrow" aria-hidden="true">↓</span>
					<span class="label">{summary}</span>
					{#if inFlight.length}<span class="count">{inFlight.length}</span>{/if}
					{#if inFlight.length}
						<span class="dlbar" aria-label={tx.overall_progress}><span style="width: {Math.round(overall * 100)}%"></span></span>
						<span class="muted">{Math.floor(overall * 100)}%{speed ? ` · ${rate(speed)}` : ''}</span>
					{/if}
					{#if attention}<span class="badge warn">{tx.to_import(attention)}</span>{/if}
				</a>
				{#if health}
					<!-- the words; phones: a dot in its colour (and how many, when there are) -->
					{@const said = health.status === 'ok' ? tx.healthy : tx.n_issues(problems.length)}
					<a
						class="badge health {health.status === 'ok' ? 'ok' : health.status === 'warning' ? 'warn' : 'error'}"
						href="/settings/system#health"
						aria-label={said}
						title={problems.map((p) => `${p.name}: ${srv(p.message)}`).join('\n') || tx.all_checks_pass}
					>
						<span class="dot" aria-hidden="true"></span>
						<span class="health-word">{said}</span>
						{#if health.status !== 'ok'}<span class="health-n" aria-hidden="true">{problems.length}</span>{/if}
					</a>
				{/if}
				{/if}
				<Bell {admin} />
				<ThemePicker />
				<!-- phones: a door with an arrow out of it (the words its label) -->
				<button class="small signout" onclick={signOut} aria-label={tx.sign_out} title={tx.sign_out}>
					<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 4H5v16h5M14 8l4 4-4 4M18 12H9" /></svg>
					<span class="signout-word">{tx.sign_out}</span>
				</button>
			</div>
		</div>
	</header>
	{#if drawer}
		<!-- the menu from the side (the bar's, when it didn't fit on one line) -->
		<div class="drawer-back" role="presentation" onclick={closeDrawer}></div>
		<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
		<div class="drawer" id="nav-drawer" role="navigation" aria-label={tx.menu} bind:this={drawerEl} onkeydown={(e) => e.key === 'Escape' && (e.preventDefault(), closeDrawer())}>
			<div class="drawer-head">
				<span class="brand"><img src="/favicon.svg" alt="" width="24" height="24" /> {tx.fetchbox}</span>
				<button type="button" class="drawer-x" aria-label={tx.close} onclick={closeDrawer}>✕</button>
			</div>
			{#each nav as n (n.href)}
				<a href={n.href} class:active={active(n.href)} aria-current={active(n.href) ? 'page' : undefined} onclick={(e) => go(e, n.href)}>
					{n.label}{#if n.href === '/requests' && admin && asks?.pending}<span class="waiting" title={tx.waiting_for_you_2(asks.pending)}>{asks.pending}</span>{/if}
				</a>
			{/each}
		</div>
	{/if}
	{#if serverSays}
		<!-- an update or restart under way (for everyone with a page open): back by itself -->
		<div class="server-says" role="status">{serverSays}</div>
	{/if}
	{@render children()}
	{#if session.host && admin}
		<footer>
			<!-- "Fetchbox": its home on GitHub -->
			<a href="https://github.com/getfetchbox/fetchbox" target="_blank" rel="noopener noreferrer">Fetchbox</a>{tx.is_running_on(session.version ? ` ${session.version}` : '')} <strong>{session.host.name}</strong>
			({systemWords(session.host)}).
			<a href="/settings/system#computer">{tx.details}</a>
		</footer>
	{/if}
{:else if open.includes(page.url.pathname)}
	{@render children()}
{:else if session.checked}
	<main><p class="muted">{tx.signing_in}</p></main>
{/if}
<Dialogs />
<Chooser />

<style>
	.server-says {
		position: fixed;
		left: 50%;
		bottom: calc(1rem + env(safe-area-inset-bottom, 0px));
		transform: translateX(-50%);
		z-index: 60;
		width: max-content;
		max-width: calc(100vw - 2rem);
		padding: 0.6rem 1rem;
		border-radius: 10px;
		border: 1px solid var(--border);
		background: var(--surface-2);
		color: var(--text);
		box-shadow: 0 8px 24px rgb(0 0 0 / 0.35);
		font-size: 0.9rem;
		text-align: center;
	}
	.waiting {
		margin-left: 0.35rem;
		min-width: 1.1rem;
		padding: 0 0.3rem;
		border-radius: 999px;
		background: var(--warn);
		color: var(--bg);
		font-size: 0.7rem;
		font-weight: 700;
		line-height: 1.1rem;
		display: inline-block;
		text-align: center;
	}
	header {
		background: var(--surface);
		border-bottom: 1px solid var(--border);
		position: sticky;
		top: 0;
		z-index: 10;
	}
	.bar {
		max-width: 1200px;
		margin: 0 auto;
		padding: 0.6rem 1rem;
		display: flex;
		align-items: center;
		gap: 1.25rem; /* (the search box beside the menu: all of it on one line) */
		flex-wrap: wrap;
	}
	.brand {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		font-weight: 700;
		color: var(--text);
		font-size: 1.05rem;
	}
	.brand:hover {
		text-decoration: none;
	}
	nav {
		display: flex;
		gap: 0.25rem;
		flex-wrap: wrap;
	}
	nav a {
		color: var(--muted);
		padding: 0.35rem 0.7rem;
		border-radius: 8px;
	}
	nav a:hover {
		background: var(--surface-2);
		text-decoration: none;
	}
	nav a.active {
		color: var(--text);
		background: var(--surface-2);
		font-weight: 600;
	}
	footer {
		max-width: 1200px;
		margin: 0 auto;
		padding: 1rem 1rem 2rem;
		font-size: 0.8rem;
		color: var(--muted);
		border-top: 1px solid var(--border);
	}
	.dl {
		display: inline-flex;
		align-items: center;
		gap: 0.45rem;
		font-size: 0.85rem;
		color: var(--text);
		padding: 0.25rem 0.6rem;
		border: 1px solid var(--border);
		border-radius: 999px;
		white-space: nowrap;
	}
	.dl:hover {
		text-decoration: none;
		border-color: var(--accent);
	}
	.dl.idle {
		color: var(--muted);
	}
	.arrow {
		color: var(--accent);
		font-weight: 700;
	}
	.dl.idle .arrow {
		color: var(--muted);
	}
	.dlbar {
		width: 56px;
		height: 5px;
		border-radius: 999px;
		background: var(--surface-2);
		overflow: hidden;
		display: inline-block;
	}
	.dlbar > span {
		display: block;
		height: 100%;
		background: var(--accent);
		transition: width 0.4s;
	}
	@media (max-width: 640px) {
		.dlbar,
		.dl .muted {
			display: none;
		}
	}
	.right {
		margin-left: auto;
	}
	.dl .count {
		display: none;
	}
	/* While downloads run: the arrow and how many (the words, "3 downloading, 8 waiting",
	   in its tooltip), so the bar stays one line beside the menu */
	.dl:not(.idle) .label {
		display: none;
	}
	.dl:not(.idle) .count {
		display: inline;
	}
	/* narrower screens: the bar without its figures (the tooltip has each download's) */
	@media (max-width: 1279px) {
		.dl .muted {
			display: none;
		}
	}
	/* Phones: the status beside "Fetchbox" on the first line, the menu under them; the
	   downloads link is just its arrow (and how many, while any are going) */
	@media (max-width: 640px) {
		.bar {
			gap: 0.5rem 1rem;
		}
		.brand {
			order: 0;
		}
		.right {
			order: 1;
			gap: 0.4rem;
		}
		nav {
			order: 2;
			flex-basis: 100%;
			flex-wrap: nowrap; /* one line, scrolled sideways if it doesn't fit */
			overflow-x: auto;
			scrollbar-width: none;
			gap: 0;
		}
		nav a {
			padding: 0.35rem 0.45rem;
			font-size: 0.95rem;
			white-space: nowrap;
		}
		.dl .label {
			display: none;
		}
		.dl .count {
			display: inline;
		}
	}
	/* Health: its words; on phones a dot in its colour, and how many when there are */
	.health .dot,
	.health .health-n,
	.signout svg {
		display: none;
	}
	.signout svg {
		width: 1.15rem;
		height: 1.15rem;
		fill: none;
		stroke: currentColor;
		stroke-width: 2;
		stroke-linecap: round;
		stroke-linejoin: round;
	}
	/* Phones: the icon without the name, the status a dot, sign out an icon: one line
	   above the menu */
	@media (max-width: 640px) {
		.brand-name,
		.health .health-word,
		.signout-word {
			display: none;
		}
		.health {
			display: inline-flex;
			align-items: center;
			gap: 0.3rem;
			background: none;
			padding: 0.25rem;
		}
		.health .dot {
			display: inline-block;
			width: 0.7rem;
			height: 0.7rem;
			border-radius: 50%;
			background: currentColor;
		}
		.health .health-n {
			display: inline;
			font-weight: 700;
		}
		.signout {
			display: inline-flex;
			align-items: center;
			justify-content: center;
			padding: 0.4rem 0.5rem;
		}
		.signout svg {
			display: block;
		}
	}
	/* the narrowest phones: the logo and the icons (the search's too) on one line */
	@media (max-width: 360px) {
		.bar {
			column-gap: 0.5rem;
		}
		.right {
			gap: 0.2rem;
		}
	}
	/* Narrow phones: a tighter menu, so the usual six fit on one line */
	@media (max-width: 400px) {
		nav {
			gap: 0;
			justify-content: space-between;
		}
		nav a {
			padding: 0.35rem 0.22rem;
			font-size: 0.85rem;
		}
	}
	/* ---- the drawer: the menu from the side when the bar can't hold it on one line ---- */
	/* (the menu still laid out, not shown: measured for when it fits again) */
	header.drawer-mode nav {
		position: absolute;
		left: 0;
		top: 0;
		visibility: hidden;
		pointer-events: none;
		flex-wrap: nowrap;
	}
	header.drawer-mode .bar {
		flex-wrap: nowrap;
		gap: 0.75rem;
	}
	header.drawer-mode .brand {
		flex: 0 0 auto; /* (the logo never squeezed out) */
	}
	/* the narrowest phones: ☰ and the icons (the logo is the drawer's, Library its first link) */
	@media (max-width: 380px) {
		header.drawer-mode .bar {
			gap: 0.4rem;
		}
		header.drawer-mode .bar > .brand {
			display: none;
		}
	}
	header.drawer-mode .right {
		flex: 1 1 auto;
		justify-content: flex-end;
		flex-wrap: nowrap;
		min-width: 0;
	}
	.burger {
		position: relative;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 2.2rem;
		height: 2rem;
		padding: 0;
		flex: 0 0 auto;
	}
	.burger svg {
		width: 1.2rem;
		height: 1.2rem;
		fill: none;
		stroke: currentColor;
		stroke-width: 2;
		stroke-linecap: round;
	}
	.burger-dot {
		position: absolute;
		top: 0.2rem;
		right: 0.2rem;
		width: 0.5rem;
		height: 0.5rem;
		border-radius: 50%;
		background: var(--warn);
	}
	.drawer-back {
		position: fixed;
		inset: 0;
		z-index: 80;
		background: rgb(0 0 0 / 0.45);
	}
	.drawer {
		position: fixed;
		top: 0;
		bottom: 0;
		left: 0;
		z-index: 81;
		width: min(18rem, 85vw);
		display: flex;
		flex-direction: column;
		gap: 0.15rem;
		padding: calc(0.75rem + env(safe-area-inset-top, 0px)) 0.75rem 1rem max(0.75rem, env(safe-area-inset-left, 0px));
		background: var(--surface);
		border-right: 1px solid var(--border);
		box-shadow: 8px 0 32px rgb(0 0 0 / 0.35);
		overflow-y: auto;
		animation: drawer-in 0.16s ease-out;
	}
	@keyframes drawer-in {
		from {
			transform: translateX(-100%);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.drawer {
			animation: none;
		}
	}
	.drawer-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		margin-bottom: 0.6rem;
		padding-left: 0.4rem;
	}
	.drawer-x {
		min-height: 0;
		padding: 0.3rem 0.55rem;
	}
	.drawer a {
		display: flex;
		align-items: center;
		padding: 0.65rem 0.8rem;
		border-radius: 8px;
		color: var(--text);
		font-size: 1.05rem;
	}
	.drawer a:hover {
		background: var(--surface-2);
		text-decoration: none;
	}
	.drawer a.active {
		background: var(--surface-2);
		font-weight: 600;
	}
	/* (more of the menu to scroll to: that edge fades out) */
	@media (max-width: 640px) {
		nav.more-right {
			mask-image: linear-gradient(to right, #000 calc(100% - 2rem), transparent);
		}
		nav.more-left {
			mask-image: linear-gradient(to left, #000 calc(100% - 2rem), transparent);
		}
		nav.more-left.more-right {
			mask-image: linear-gradient(to right, transparent, #000 2rem, #000 calc(100% - 2rem), transparent);
		}
	}
</style>
