import { Lines, type Series } from "../charts";
import { eur, percent, plain } from "../format";
import { code, t, type Key } from "../i18n";
import { useState } from "preact/hooks";
import { useMe } from "../me";
import { Choice, Fact, Facts, Loaded, Notice, Section, Select, useView } from "../ui";

export function Performance() {
  const view = useView<any>("performance");
  const [money, setMoney] = useState<"paper" | "real">(useMe().device.coinbaseKey ? "real" : "paper"), [picked, setPicked] = useState("");
  return (
    <Loaded of={view}>{(d) => {
      const names = d.strategies.map((s: any) => s.name).filter((n: string) => d.curves[n]) as string[], chosen = names.includes(picked) ? picked : names[0];
      const title = (n: string) => (n === chosen ? code("name_", n) : t(("curve_" + n) as Key));
      const shown = [chosen, "btc", "trend"].filter((n): n is string => !!n && !!d.curves[n]);
      const colours = ["var(--long)", "var(--warn)", "var(--third)"];
      const series: Series[] = shown.map((n) => ({ name: title(n), colour: colours[n === chosen ? 0 : n === "btc" ? 1 : 2]!, points: d.curves[n].line }));
      const mine = d.mine[money];
      return <>
        {!chosen ? <Notice title={t("perf_none")} text={t("perf_none_text")} /> : (
          <Section title={t("versus")}>
            {names.length > 1 && <Select label={t("strategies")} value={chosen} onChange={setPicked} options={names.map((n) => [n, code("name_", n)])} />}
            <Lines series={series} format={(x) => percent(x, 1)} zero={t("curve_cash")} label={t("versus")} height={240} />
            <div class="card scroll"><table>
              <thead><tr><th /><th>{t("return_")}</th><th>{t("drawdown")}</th><th>{t("sharpe")}</th></tr></thead>
              <tbody>{shown.map((n) => <tr key={n}><td>{title(n)}</td><td>{percent(d.curves[n].return, 1, true)}</td><td>{percent(d.curves[n].drawdown, 1)}</td><td>{plain(d.curves[n].sharpe)}</td></tr>)}</tbody>
            </table></div>
            <p class="quiet">{t("not_annual")}</p>
          </Section>
        )}
        {d.strategies.length > 0 && <Section title={t("strategy_results")}><div class="card scroll"><table>
          <thead><tr><th /><th>{t("trades")}</th><th>{t("result")}</th><th>{t("funding_paid")}</th></tr></thead>
          <tbody>{d.strategies.map((s: any) => <tr key={s.name}><td>{code("name_", s.name)}</td><td>{s.trades}</td><td>{eur(s.net_eur, true)}</td><td>{eur(s.funding_eur)}</td></tr>)}</tbody>
        </table></div></Section>}
        <Section title={t("my_trades")}>
          <Choice label={t("money")} value={money} onChange={setMoney} options={[["paper", t("paper")], ["real", t("real")]]} />
          {!mine.trades ? <p class="quiet">{t("my_none")}</p> : <>
            <Facts>
              <Fact name={t("result")} strong>{eur(mine.result_eur, true)}</Fact>
              <Fact name={t("trades")}>{mine.trades}</Fact>
              <Fact name={t("wins")}>{mine.wins}</Fact>
              <Fact name={t("fees_paid")}>{eur(mine.fees_eur)}</Fact>
              <Fact name={t("funding_paid")}>{eur(mine.funding_eur)}</Fact>
              <Fact name={t("skipped_count")}>{d.skipped}</Fact>
            </Facts>
            <h3>{t("mistakes")}</h3>
            <Facts>
              <Fact name={t("followed")}>{eur(mine.followed_eur, true)}</Fact>
              {mine.unchecked > 0 && <Fact name={t("unchecked", { n: mine.unchecked })}>{eur(mine.unchecked_eur, true)}</Fact>}
              <Fact name={`${t("broke_rules")} (${mine.mistakes})`}>{eur(mine.mistakes_eur, true)}</Fact>
              {Object.entries(mine.by_flag).map(([f, [n, sum]]: any) => <Fact key={f} name={`${code("flag_", f)} (${n})`}>{eur(sum, true)}</Fact>)}
            </Facts>
            <h3>{t("by_mood")}</h3>
            <Facts>{Object.entries(mine.by_mood).map(([m, [n, sum]]: any) => <Fact key={m} name={`${code("mood_", m)} (${n})`}>{eur(sum, true)}</Fact>)}</Facts>
          </>}
        </Section>
      </>;
    }}</Loaded>
  );
}
