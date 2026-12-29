/** Prices in euros, with the dollar price that an order at Coinbase needs beside them. */
import { useState } from "preact/hooks";
import { dollars, inEuro, price, toEuro, toUsd, typed } from "../format";
import { t } from "../i18n";

/** The dollar price or prices in small print. */
export const At = ({ x }: { x: (number | null)[] }) => (inEuro() ? <small>{x.map(dollars).filter(Boolean).join(" – ")}</small> : null);

type Unit = "eur" | "usd";
const text = (usd: number, unit: Unit) => String(Number((unit === "eur" ? toEuro(usd) : usd).toPrecision(unit === "eur" ? 6 : 12)));

/** A price or an amount that is typed in either currency and always handed on in dollars.
 *  A number that nobody retyped stays exactly as it was, whatever the rate does. */
export function useDollars(start: number | null, first: Unit) {
  const usual: Unit = inEuro() ? first : "usd";
  const [now, setNow] = useState({ usd: start, text: start === null ? "" : text(start, usual), unit: usual });
  const from = (typing: string, unit: Unit) => { const n = typed(typing); return n === null ? null : unit === "eur" ? toUsd(n) : n; };
  return {
    ...now,
    type: (typing: string) => setNow((x) => ({ ...x, text: typing, usd: from(typing, x.unit) })),
    set: (usd: number | null) => setNow((x) => ({ ...x, usd, text: usd === null ? "" : text(usd, x.unit) })),
    flip: () => setNow((x) => { const unit = x.unit === "eur" ? "usd" : "eur"; return { ...x, unit, text: x.usd === null ? x.text : text(x.usd, unit) }; }),
  };
}

/** The button changes the currency that is typed. Below stands the same number in the other one. */
export function MoneyField({ label, of, note, error, minus }: { minus?: boolean; label: string; of: ReturnType<typeof useDollars>; note?: string | undefined; error?: string | null | undefined }) {
  const other = !of.usd || !inEuro() ? "" : of.unit === "eur" ? dollars(of.usd) : price(of.usd);
  return (
    <div class="field money">
      <label><span>{label}</span><input value={of.text} inputMode={minus ? undefined : "decimal"} autocomplete="off" aria-invalid={!!error} onInput={(e) => of.type(e.currentTarget.value)} /></label>
      {inEuro() ? <button type="button" onClick={of.flip} aria-label={t(of.unit === "eur" ? "type_dollars" : "type_euros")}>{of.unit === "eur" ? "€" : "$"}</button> : <i aria-hidden="true">$</i>}
      {error ? <small class="error" role="alert">{error}</small> : (other || note) && <small>{[other && "= " + other, note].filter(Boolean).join(". ")}</small>}
    </div>
  );
}
