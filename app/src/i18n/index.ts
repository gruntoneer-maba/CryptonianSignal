import { price } from "../format";
import { en, type Key } from "./en";
import { ro } from "./ro";

export type { Key };
export type Language = "en" | "ro";
const TEXTS: Record<Language, Record<Key, string>> = { en, ro };
let current: Language = "en";

export function setLanguage(choice: string, phone: string): void {
  current = (choice === "auto" ? phone : choice).toLowerCase().startsWith("ro") ? "ro" : "en";
  document.documentElement.lang = current;
}

export const language = () => current;
export const locale = () => (current === "ro" ? "ro-RO" : "en-IE");

export function t(key: Key, values: Record<string, string | number> = {}): string {
  return TEXTS[current][key].replace(/\{(\w+)\}/g, (whole, name) => (name in values ? String(values[name]) : whole));
}

/** A text for a code from the engine, such as err_BAD_STOP. */
export function code(prefix: string, value: string, fallback: Key = "err_OTHER"): string {
  const key = (prefix + value) as Key;
  return key in en ? t(key) : t(fallback, { code: value });
}

export function problem(e: unknown): string {
  const value = e instanceof Error ? e.message : String(e);
  const refused = /^EMAIL_REFUSED_(\d+)$/.exec(value);
  const hidden = /^ACCOUNT_NOT_SHOWN_(\d+)$/.exec(value);
  return refused ? t("err_EMAIL_REFUSED", { code: refused[1]! }) : hidden ? t("err_ACCOUNT_NOT_SHOWN", { code: hidden[1]! }) : code("err_", value);
}

// The strategies explain themselves in English. Each sentence they can produce has a Romanian twin here, and a test checks that none is missing.
const side = (w: string) => (w === "above" ? "peste" : "sub");
const REASONS: [RegExp, (...m: string[]) => string][] = [
  [/^close (\S+) is (above|below) its (\d+)-candle average, which is (?:above|below) the (\d+)-candle average$/,
    (_, p, w, a, b) => `închiderea ${p} este ${side(w!)} media pe ${a} lumânări, care este ${side(w!)} media pe ${b} lumânări`],
  [/^close (\S+) is (above|below) the (\d+)-candle range edge (\S+), on (\S+) times the usual volume$/,
    (_, p, w, n, e, v) => `închiderea ${p} este ${side(w!)} marginea ${e} a intervalului de ${n} lumânări, la un volum de ${v} ori mai mare decât de obicei`],
  [/^price moved (\S+) average ranges against a (rising|falling) trend and then closed (?:above|below) the previous candle$/,
    (_, d, w) => `prețul s-a mișcat cu ${d} amplitudini medii împotriva unui trend ${w === "rising" ? "crescător" : "descrescător"}, apoi s-a închis ${w === "rising" ? "peste" : "sub"} lumânarea anterioară`],
  [/^close (\S+) left a (\d+)-candle range that was narrow: only (\S+) of the last (\d+) were narrower$/,
    (_, p, n, s, w) => `închiderea ${p} a ieșit dintr-un interval îngust de ${n} lumânări: doar ${s} din ultimele ${w} au fost mai înguste`],
  [/^close crossed the (\d+)-candle average at (\S+)$/, (_, n, p) => `închiderea a trecut de media pe ${n} lumânări, la ${p}`],
  [/^close is beyond the trailing stop at (\S+)$/, (_, p) => `închiderea este dincolo de stopul mobil de la ${p}`],
  [/^there is a hole in the price history$/, () => "istoricul prețurilor are o întrerupere"],
  [/^averages react late, so sideways markets cause one small loss after another$/, () => "mediile reacționează târziu, așa că piețele laterale aduc o pierdere mică după alta"],
  [/^most breakouts fail, and the entry is at the worst price of the recent range$/, () => "majoritatea străpungerilor eșuează, iar intrarea este la cel mai prost preț din intervalul recent"],
  [/^every trend that ends looks like a pullback first$/, () => "orice trend care se termină arată la început ca o retragere"],
  [/^the first move out of a narrow range is often false, and the direction is a guess$/, () => "prima ieșire dintr-un interval îngust este adesea falsă, iar direcția este o presupunere"],
];

/** The prices that a strategy names are dollars, like everything it reads. */
const PRICES = /(\bclose |range edge |average at |stop at )(\d[\d.]*(?:e[+-]?\d+)?)/g;
const GAP = "\ue000";       // stands for the space before a currency sign while the sentence is translated

export function reason(dollars: string): string {
  const text = dollars.replace(PRICES, (_, words, n) => words + price(Number(n)).replace(/\s/g, GAP));
  if (current === "ro") {
    for (const [pattern, say] of REASONS) {
      const m = pattern.exec(text);
      if (m) return sentence(say(...m));
    }
  }
  return sentence(text);
}

const sentence = (s: string) => (s ? s[0]!.toUpperCase() + s.slice(1) + (s.endsWith(".") ? "" : ".") : s).replaceAll(GAP, "\u00a0");
