/**
 * Dates that may be vague. A site file writes what its source supports: a day
 * ("2024-03-19"), a month ("2024-03"), a year ("2024"), or a labelled range.
 * Everything is UTC days, so a date never shifts with the viewer's time zone.
 */
export const DAY_MS = 86_400_000;

export type RawDate = string | { from: string; to: string; label: string };

export interface DateSpec {
  /** How the date is shown. Never more precise than the source. */
  label: string;
  /** First and last UTC day the date can mean, in epoch milliseconds. */
  earliest: number;
  latest: number;
}

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

function parsePlain(text: string): DateSpec {
  const match = /^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$/.exec(text);
  if (!match) throw new Error(`"${text}" is not a date (use YYYY, YYYY-MM or YYYY-MM-DD)`);
  const year = Number(match[1]);
  if (match[2] === undefined) {
    return { label: match[1], earliest: Date.UTC(year, 0, 1), latest: Date.UTC(year, 11, 31) };
  }
  const month = Number(match[2]);
  if (month < 1 || month > 12) throw new Error(`"${text}" has no such month`);
  if (match[3] === undefined) {
    return {
      label: `${MONTHS[month - 1]} ${year}`,
      earliest: Date.UTC(year, month - 1, 1),
      latest: Date.UTC(year, month, 0),
    };
  }
  const day = Date.UTC(year, month - 1, Number(match[3]));
  if (toISODay(day) !== text) throw new Error(`"${text}" has no such day`);
  return { label: formatDay(day), earliest: day, latest: day };
}

export function parseDateSpec(raw: RawDate): DateSpec {
  if (typeof raw === "string") return parsePlain(raw);
  const earliest = parsePlain(raw.from).earliest;
  const latest = parsePlain(raw.to).latest;
  if (latest < earliest) throw new Error(`"${raw.label}" ends before it starts`);
  return { label: raw.label, earliest, latest };
}

export function toISODay(ms: number): string {
  return new Date(ms).toISOString().slice(0, 10);
}

export function formatDay(ms: number): string {
  const date = new Date(ms);
  return `${MONTHS[date.getUTCMonth()]} ${date.getUTCDate()}, ${date.getUTCFullYear()}`;
}
