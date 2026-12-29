/** Numbers and times in the reader's language and time zone. A missing value is a dash, never a zero. */
import { locale, t } from "./i18n";

export const NONE = "–";
type Maybe = number | null | undefined;

const missing = (x: Maybe): x is null | undefined => x === null || x === undefined || !Number.isFinite(x);
const number = (x: number, o: Intl.NumberFormatOptions) => new Intl.NumberFormat(locale(), o).format(x);
const tidy = (x: number, digits: number) => (Number(x.toFixed(digits)) === 0 ? 0 : x); // "-0.0%" says nothing

export const eur = (x: Maybe, signed = false) =>
  missing(x) ? NONE
    : number(tidy(x, 2), { ...sign(1), maximumFractionDigits: Math.abs(x) >= 1000 ? 0 : 2, minimumFractionDigits: Math.abs(x) >= 1000 ? 0 : 2,
      signDisplay: signed ? "exceptZero" : "auto" });

export const percent = (x: Maybe, digits = 1, signed = false) =>
  missing(x) ? NONE : number(tidy(x, digits + 2), { style: "percent", minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: signed ? "exceptZero" : "auto" });

// Coinbase quotes its coins and contracts in dollars. The app shows them in euros, at the rate that the engine derived
// from Coinbase's own bitcoin prices in both currencies. Until there is a rate, dollars are shown, marked as such.
let rate: number | null = null;
export const setRate = (x: number | null | undefined) => { rate = x && x > 0 ? x : null; };
export const inEuro = () => rate !== null;
/** The word after a label: "in euros", or "in dollars" while the rate is unknown. */
export const unit = () => t(rate ? "in_euro" : "in_dollar");
export const toEuro = (usd: number, at = rate) => (at ? usd / at : usd);
export const toUsd = (shown: number) => (rate ? shown * rate : shown);
const sign = (at: number | null): Intl.NumberFormatOptions => ({ style: "currency", currency: at ? "EUR" : "USD", currencyDisplay: "narrowSymbol" });

/** Prices run from 0.000001 to 100,000, so digits follow the size of the number. `cents` keeps them on large ones too, to match an order. */
const scaled = (x: number, cents = false): Intl.NumberFormatOptions => {
  const n = Math.abs(x);
  return n < 10 ? { minimumSignificantDigits: 4, maximumSignificantDigits: 5 } : n < 10_000 ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : { minimumFractionDigits: 0, maximumFractionDigits: cents ? 2 : 0 };
};
/** A dollar price in euros. `at` is the rate of a past day, for a trade that is over. */
export const price = (usd: Maybe, at = rate) => (missing(usd) ? NONE : number(toEuro(usd, at), { ...scaled(toEuro(usd, at)), ...sign(at) }));
/** The same without a currency sign, where there is little room. The label beside it names the currency. */
export const bare = (usd: Maybe) => (missing(usd) ? NONE : number(toEuro(usd), scaled(toEuro(usd))));
/** The price as Coinbase shows it, to match an order there. Empty when dollars are shown anyway. */
export const dollars = (usd: Maybe) => (missing(usd) || !rate ? "" : number(usd, { ...scaled(usd, true), ...sign(null) }));
/** A price that Coinbase quotes in euros already. */
export const euroPrice = (x: Maybe) => (missing(x) ? NONE : number(x, { ...scaled(x), ...sign(1) }));

/** An amount of dollars in euros. */
export const money = (usd: Maybe, digits = 2, signed = false, at = rate) => {
  if (missing(usd)) return NONE;
  const x = tidy(toEuro(usd, at), digits), n = Math.abs(x) >= 1000 ? 0 : digits;
  return number(x, { ...sign(at), minimumFractionDigits: n, maximumFractionDigits: n, signDisplay: signed ? "exceptZero" : "auto" });
};
/** The largest whole amount that is still allowed, so it is rounded down. */
export const upTo = (usd: Maybe) => (missing(usd) ? NONE : number(Math.floor(toEuro(usd)), { ...sign(rate), maximumFractionDigits: 0, minimumFractionDigits: 0 }));
export const compact = (usd: Maybe) => (missing(usd) ? NONE : number(toEuro(usd), { ...sign(rate), notation: "compact", minimumFractionDigits: 0, maximumFractionDigits: 1 }));
/** Limits that are fixed in dollars, inside a text: "{usd:250000}" becomes "€213,000". */
export const inText = (text: string) => text.replace(/\{usd:([\d.]+)\}/g, (_, n) => {
  const x = toEuro(Number(n));
  return number(rate ? Number(x.toPrecision(3)) : x, { ...sign(rate), minimumFractionDigits: 0, maximumFractionDigits: x < 10 ? 2 : 0 });
});
export const plain = (x: Maybe, digits = 2, signed = false) =>
  missing(x) ? NONE : number(tidy(x, digits), { minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: signed ? "exceptZero" : "auto" });
/** An amount of a coin: 0.00012345 and 1,250,000 must both be readable. */
export const amount = (x: Maybe) => (missing(x) ? NONE : number(x, Math.abs(x) >= 1000 ? { maximumFractionDigits: 2 } : { maximumSignificantDigits: 8 }));
export const times = (x: Maybe) => (missing(x) ? NONE : plain(x) + "×");

export const moment = (ts: number) =>
  new Intl.DateTimeFormat(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(ts * 1000);
export const day = (ts: number) => new Intl.DateTimeFormat(locale(), { day: "numeric", month: "short" }).format(ts * 1000);
export const clock = (ts: number) => new Intl.DateTimeFormat(locale(), { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(ts * 1000);
export const weekday = (ts: number) =>
  new Intl.DateTimeFormat(locale(), { weekday: "long", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(ts * 1000);

/** What someone typed. Accepts a comma or a point as the decimal mark. */
export function typed(text: string): number | null {
  const t = text.trim().replace(/\s/g, "").replace(",", ".");
  return /^-?\d*\.?\d+$|^-?\d+\.$/.test(t) ? Number(t) : null;
}
