// Every picture loads without holding anything up: decoded off the main thread, hidden
// until it has loaded and then faded in over its box's placeholder (a tint, a name, their
// initials), and hidden for good when it won't load, so the placeholder stays. Styles:
// app.css's img.img-loading / img.img-broken.

/** Svelte action: `<img use:loads src=…>`. */
export function loads(img: HTMLImageElement) {
	img.decoding = 'async';
	img.classList.add('img-fade');
	const loaded = () => img.classList.remove('img-loading', 'img-broken');
	const broken = () => {
		img.classList.remove('img-loading');
		img.classList.add('img-broken');
	};
	const start = () => {
		img.classList.remove('img-broken');
		if (!img.getAttribute('src')) return broken();
		if (!img.complete) img.classList.add('img-loading');
		else if (!img.naturalWidth) broken();
		else loaded();
	};
	img.addEventListener('load', loaded);
	img.addEventListener('error', broken);
	const watch = new MutationObserver(start); // (a new picture in the same place)
	watch.observe(img, { attributes: true, attributeFilter: ['src'] });
	start();
	return {
		destroy() {
			watch.disconnect();
			img.removeEventListener('load', loaded);
			img.removeEventListener('error', broken);
		}
	};
}
