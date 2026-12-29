const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

/** "2026-03" -> "March 2026". Anything else comes back unchanged. */
export function monthLabel(id: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(id);
  const month = match ? MONTHS[Number(match[2]) - 1] : undefined;
  return match && month ? `${month} ${match[1]}` : id;
}

/** "2026-03" -> "Mar". */
export function monthShort(id: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(id);
  const month = match ? MONTHS[Number(match[2]) - 1] : undefined;
  return month ? month.slice(0, 3) : id;
}

/** UTC seconds -> "December 29, 2026" in the given IANA timezone. */
export function dayLabel(utcSeconds: number, timeZone: string): string {
  try {
    return new Intl.DateTimeFormat("en-US", {
      timeZone,
      year: "numeric",
      month: "long",
      day: "numeric",
    }).format(new Date(utcSeconds * 1000));
  } catch {
    return new Date(utcSeconds * 1000).toISOString().slice(0, 10);
  }
}

export function count(n: number): string {
  return n.toLocaleString("en-US");
}
