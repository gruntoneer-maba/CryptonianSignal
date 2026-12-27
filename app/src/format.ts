/** Numbers and times in the reader's language and time zone. A missing value is a dash, never a zero. */
import { locale } from "./i18n";

export const NONE = "–";
type Maybe = number | null | undefined;

const missing = (x: Maybe): x is null | undefined => x === null || x === undefined || !Number.isFinite(x);
const number = (x: number, o: Intl.NumberFormatOptions) => new Intl.NumberFormat(locale(), o).format(x);
const tidy = (x: number, digits: number) => (Number(x.toFixed(digits)) === 0 ? 0 : x); // "-0.0%" says nothing

export const eur = (x: Maybe, signed = false) =>
  missing(x) ? NONE
    : number(tidy(x, 2), { style: "currency", currency: "EUR", maximumFractionDigits: Math.abs(x) >= 1000 ? 0 : 2, minimumFractionDigits: Math.abs(x) >= 1000 ? 0 : 2,
      signDisplay: signed ? "exceptZero" : "auto" });

export const percent = (x: Maybe, digits = 1, signed = false) =>
  missing(x) ? NONE : number(tidy(x, digits + 2), { style: "percent", minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: signed ? "exceptZero" : "auto" });

/** Prices run from 0.000001 to 100,000, so digits follow the size of the number. */
export const price = (x: Maybe) =>
  missing(x) ? NONE : number(x, Math.abs(x) >= 1000 ? { maximumFractionDigits: 1 } : { minimumSignificantDigits: 4, maximumSignificantDigits: 5 });

export const compact = (x: Maybe) => (missing(x) ? NONE : "$" + number(x, { notation: "compact", maximumFractionDigits: 1 }));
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
