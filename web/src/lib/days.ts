import { i18n } from "./i18n/index.svelte.ts";

// How many calendar days until a moment, in the viewer's own time zone: 0 today, 1
// tomorrow, 2 the day after (not elapsed time rounded: 1.5 days left is "tomorrow" when
// that moment falls tomorrow). The same count everywhere a deletion or request date is
// told as "in N days".

const dayOf = (d: Date): number =>
  Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());

/** Calendar days from `now` until `at` (a time in ms, or an ISO date-time): 0 today, negative past. */
export function daysUntil(at: number | string, now: Date = new Date()): number {
  const end = new Date(typeof at === "string" ? Date.parse(at) : at);
  return Math.round((dayOf(end) - dayOf(now)) / 86_400_000);
}

/** That moment's date in the viewer's own time zone, as YYYY-MM-DD. */
export function localDay(at: number | string): string {
  const d = new Date(typeof at === "string" ? Date.parse(at) : at);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** A date (YYYY-MM-DD, or an ISO date-time) as it's shown everywhere: written out in the
 *  viewer's language, "Mar 16, 2027" / "16 мар. 2027 г." (never the raw numbers). */
export function dayText(d: string): string {
  return new Date(`${d.slice(0, 10)}T12:00:00`).toLocaleDateString(
    i18n.locale,
    { day: "numeric", month: "short", year: "numeric" },
  );
}
