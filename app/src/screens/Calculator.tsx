import { useEffect, useMemo, useState } from "preact/hooks";
import { ask } from "../engine";
import { eur, money, percent, price, typed } from "../format";
import { problem, t } from "../i18n";
import { useMe } from "../me";
import { Button, Choice, Fact, Facts, Field, Notice, Section, Select, useView } from "../ui";
import { At, MoneyField, useDollars } from "./Price";
import { Plan } from "./Signal";

export function Calculator() {
  const { values, coins } = useMe(), market = useView<any>("market");
  const [coin, setCoin] = useState(values.coins[0] ?? "BTC"), [side, setSide] = useState<"1" | "-1">("1");
  const entry = useDollars(null, "eur"), stop = useDollars(null, "eur"), [tried, setTried] = useState("");
  const [equity, setEquity] = useState(values.equity_eur ? String(Math.round(values.equity_eur * 100) / 100) : "");
  const [out, setOut] = useState<any>(null), [error, setError] = useState<string | null>(null);
  const last = market.data?.rows.find((r: any) => r.coin === coin)?.price as number | undefined;

  const args = useMemo(() => {
    const e = entry.usd, s = stop.usd, a = typed(equity), n = typed(tried);
    return e === null || s === null || a === null ? null : { coin, direction: Number(side), entry: e, stop: s, equity_eur: a, ...(n ? { contracts: n } : {}) };
  }, [coin, side, entry.usd, stop.usd, equity, tried]);
  useEffect(() => {
    if (!args) { setOut(null); setError(null); return; }
    let live = true;
    const id = setTimeout(() => ask("calculate", args).then((d) => { if (live) { setOut(d); setError(null); } }, (e) => { if (live) { setOut(null); setError(problem(e)); } }), 300);
    return () => { live = false; clearTimeout(id); };
  }, [args]);

  return <>
    <p>{t("calculator_intro")}</p>
    <div class="form">
      <div class="pair">
        <Select label={t("coin")} value={coin} onChange={(c) => { setCoin(c); entry.set(null); stop.set(null); setTried(""); }} options={coins.map((c) => [c, c])} />
        <Choice label={t("direction")} value={side} onChange={setSide} options={[["1", t("long")], ["-1", t("short")]]} />
      </div>
      <div class="pair">
        <MoneyField label={t("entry")} of={entry} />
        <MoneyField label={t("stop_price")} of={stop} />
      </div>
      {last && <button type="button" class="link" onClick={() => entry.set(last)}>{t("use_price")} ({price(last)})</button>}
      <Field label={t("account_eur")} inputMode="decimal" value={equity} onInput={setEquity} />
    </div>
    {error ? <Notice kind="bad" title={error} /> : !args ? <p class="quiet">{t("fill_in")}</p> : out && <>
      <Section title={t("fits", { n: out.plan.contracts })}>
        <div class="card"><Plan p={out.plan} /></div>
        <Facts>
          <Fact name={t("one_contract")}>{eur(out.one_contract_eur)}</Fact>
          <Fact name={t("smallest_account")}>{eur(out.smallest_account_eur)}</Fact>
        </Facts>
      </Section>
      <Section title={t("what_if")}>
        <Field label={t("contracts_try")} inputMode="numeric" value={tried} onInput={setTried} />
        {out.contracts > 0 && out.loss_share > values.risk_per_trade * 1.0001 &&
          <Notice kind="bad" title={t("over_limit", { n: out.contracts, share: percent(out.loss_share, 2), limit: percent(values.risk_per_trade, 2) })} />}
        {out.what_if.length > 0 && <div class="card scroll"><table>
          <thead><tr><th>{t("price")}</th><th>{t("result")}</th><th>{t("of_account")}</th></tr></thead>
          <tbody>{out.what_if.map((w: any) => (
            <tr key={w.move}><td>{percent(w.move, 0, true)}<br /><small>{price(w.price)}</small><At x={[w.price]} /></td>
              <td>{eur(w.result_eur, true)}</td><td>{w.liquidated ? <span class="bad-text">{t("liquidated")}</span> : percent(w.share, 1, true)}</td></tr>
          ))}</tbody>
        </table></div>}
      </Section>
      <p class="quiet">{t("assumptions", { fee: money(0.12) })}</p>
      <Button onClick={() => { setTried(""); stop.set(null); entry.set(null); }}>{t("clear")}</Button>
    </>}
  </>;
}
