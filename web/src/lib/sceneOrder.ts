// The slides' order of a movie's or show's scenes: the first (the background picture
// behind its page) moved to the end of them, so the slides don't open on the picture
// already showing.
export const sceneOrder = (urls: readonly string[] | null | undefined): string[] => {
	const u = urls ?? [];
	return [...u.slice(1), ...u.slice(0, 1)];
};
