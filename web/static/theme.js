// The saved colour theme, set before the page draws (no flash of the default theme).
// A file, not an inline script: the page's security policy only runs its own scripts.
try {
	// the admin's own themes (Settings > Appearance), as this browser last had them
	var css = localStorage.getItem('fetchbox-themes-css');
	if (css) {
		var st = document.createElement('style');
		st.id = 'fetchbox-custom-themes';
		st.textContent = css;
		document.head.appendChild(st);
	}
	var theme = localStorage.getItem('fetchbox-theme');
	if (theme) document.documentElement.setAttribute('data-theme', theme);
} catch (e) {
	/* storage blocked: the default theme */
}
