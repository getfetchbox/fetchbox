import { dayText } from "./days.ts";
// When a movie in Add's lists can be downloaded: its digital (else disc) release date,
// fetched for the movies on screen in the background (the list shows straight away with
// its release date; the cards change when these arrive). Kept for the visit.
import { get } from "./api.ts";
import { i18n, tx } from "#lib/i18n/index.svelte.ts";

type Dates = {
  tmdb_id: number;
  cinema?: string | null;
  digital?: string | null;
  disc?: string | null;
};

const known = $state<Record<number, Dates | null>>({});
const asked = new Set<number>();

/** Fetch these movies' dates (the ones not asked about yet), 40 at a time. */
export function wantMovieDates(ids: number[]): void {
  const fresh = ids.filter((id) => !asked.has(id));
  fresh.forEach((id) => asked.add(id));
  for (let i = 0; i < fresh.length; i += 40) {
    const chunk = fresh.slice(i, i + 40);
    get<Dates[]>("/discovery/movies/dates", { ids: chunk.join(",") })
      .then((got) => {
        for (const id of chunk)
          known[id] = got.find((d) => d.tmdb_id === id) ?? null;
      })
      .catch(() =>
        chunk.forEach((id) => {
          asked.delete(id); // (asked again next time)
          if (!(id in known)) known[id] = null; // (meanwhile its year: not left blank)
        }),
      );
  }
}

const day = dayText;

/** What a movie's card says for its date: "Digital Apr 7, 2017" (else "Disc …"); not
 *  out at home and not known when: "In cinemas …" while that's still to come. Null: not
 *  known (yet): the card shows its release date. */
export function movieWhen(id: number): string | null {
  const d = known[id];
  if (!d) return null;
  const home = [
    d.digital ? { at: d.digital, how: tx.dates_digital } : null,
    d.disc ? { at: d.disc, how: tx.dates_disc } : null,
  ]
    .filter((x): x is { at: string; how: string } => !!x)
    .sort((a, b) => a.at.localeCompare(b.at))[0];
  if (home) return `${home.how} ${day(home.at)}`;
  const today = new Date().toISOString().slice(0, 10);
  if (d.cinema && d.cinema > today)
    return `${tx.dates_in_cinemas} ${day(d.cinema)}`;
  return null;
}


/** A date for a poster: "Apr 7" this year, "Apr 7, 2017" another (in the viewer's
 *  language: 4月7日, 7 апр.). */
function shortDay(d: string): string {
  const at = new Date(`${d.slice(0, 10)}T12:00:00`);
  const thisYear = at.getFullYear() === new Date().getFullYear();
  return at.toLocaleDateString(i18n.locale, {
    day: "numeric",
    month: "short",
    ...(thisYear ? {} : { year: "numeric" }),
  });
}

/** What a movie's poster says for its date: "Digital Apr 7" (else "Disc …"; "In cinemas …"
 *  while that's still to come), or null when there's none to say (its year instead); and
 *  undefined while its dates are still being read (the poster waits, so it changes once). */
export function moviePosterWhen(id: number): string | null | undefined {
  if (!(id in known)) return undefined;
  const d = known[id];
  if (!d) return null;
  const home = [
    d.digital ? { at: d.digital, how: tx.dates_digital } : null,
    d.disc ? { at: d.disc, how: tx.dates_disc } : null,
  ]
    .filter((x): x is { at: string; how: string } => !!x)
    .sort((a, b) => a.at.localeCompare(b.at))[0];
  if (home) return `${home.how} ${shortDay(home.at)}`;
  const today = new Date().toISOString().slice(0, 10);
  if (d.cinema && d.cinema > today) return `${tx.dates_in_cinemas} ${shortDay(d.cinema)}`;
  return null;
}
