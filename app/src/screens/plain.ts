/** Search ignores case and accents, so "functioneaza" finds "funcționează". */
export const plainText = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

export interface Found { coin: string; name: string; price: number | null; change: number | null; day_usd: number | null; futures: boolean; spot: boolean; watched: boolean; ends: { at: number | null } | null }

/** The coins that fit, those whose short name begins with the words first. There is no order by the day's rise: it invites chasing. */
export function findCoins(rows: Found[], query: string, where: "all" | "futures" | "spot", sort: "traded" | "name"): Found[] {
  const q = plainText(query).trim(), words = q.split(/\s+/).filter(Boolean);
  const rank = (r: Found) => { const short = r.coin.toLowerCase(); return !q ? 0 : short === q ? 0 : short.startsWith(q) ? 1 : 2; };
  return rows.filter((r) => (where === "all" || r[where]) && words.every((w) => plainText(r.coin + " " + r.name).includes(w)))
    .sort((a, b) => rank(a) - rank(b) || (sort === "traded" ? (b.day_usd ?? -1) - (a.day_usd ?? -1) : 0) || (a.coin < b.coin ? -1 : 1));
}
