/**
 * One way to show a date across the product (L4): "Nov 29, 2026", in the
 * reader's locale, and "Nov 29, 2026, 2:02 PM" when the time matters.
 * A bare `YYYY-MM-DD` is a calendar day: it is shown as that day in every
 * time zone (never shifted by the offset).
 */
const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

export function formatDate(value: string | null | undefined, withTime = false): string {
  if (!value) return "";
  const day = DAY.exec(value);
  if (day) {
    const d = new Date(Date.UTC(Number(day[1]), Number(day[2]) - 1, Number(day[3])));
    return d.toLocaleDateString(undefined, { dateStyle: "medium", timeZone: "UTC" });
  }
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString(undefined, withTime ? { dateStyle: "medium", timeStyle: "short" } : { dateStyle: "medium" });
}
