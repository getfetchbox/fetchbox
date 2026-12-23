// The same search as before: the words typed again, spaces and capitals aside (its results
// stay on screen); other words clear them at once, so what shows is never another search's.
export const sameSearch = (a: string, b: string) => {
	const norm = (s: string) => s.trim().replace(/\s+/g, ' ').toLocaleLowerCase();
	return !!norm(a) && norm(a) === norm(b);
};
