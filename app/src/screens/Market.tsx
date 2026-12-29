import { Candles, Lines } from "../charts";
import { compact, dollars, moment, percent, plain, price } from "../format";
import { code, t } from "../i18n";
import { badge, Change } from "../board/parts";
import { Chip, Fact, Facts, Loaded, Notice, Section, useView } from "../ui";
import { Halves } from "./Spot";

const yearly = (hourly: number | null) => (hourly === null ? null : hourly * 24 * 365);

export function Market() {
  const view = useView<any>("market");
  return <><Halves on="market" />
    <Loaded of={view}>{(d) => {
      if (!d.rows.length) return <Notice title={t("data_none")} text={t("market_empty")} />;
      const mine = d.rows.filter((r: any) => d.mine.includes(r.coin)), rest = d.rows.filter((r: any) => !d.mine.includes(r.coin));
      return <>
        {d.feed.stale && <Notice kind="bad" title={t("data_stale")} text={t("data_stale_text")} />}
        {mine.length > 0 && <Section title={t("my_coins")}><Coins rows={mine} /></Section>}
        {rest.length > 0 && <Section title={t(mine.length ? "other_coins" : "market")}><Coins rows={rest} /></Section>}
        {d.feed.last && <p class="quiet">{t("updated", { time: moment(d.feed.last) })}. {t("positive_pays")}</p>}
      </>;
    }}</Loaded></>;
}

const Coins = ({ rows }: { rows: any[] }) => (
  <ul class="rows">{rows.map((r) => (
    <li key={r.coin}><a class="row coin-row" href={"#/coin/" + r.coin}>
      <i class="round" style={badge(r.coin)} aria-hidden="true">{r.coin.slice(0, 5)}</i>
      <span><b>{r.coin}</b> {r.stale && <Chip kind="warn">{t("stale")}</Chip>}<small>{t("funding")} {t("funding_year", { x: percent(yearly(r.funding), 1, true) })}</small></span>
      <span>{price(r.price)}<small>{r.change === null ? code("regime_", r.regime) : <Change x={r.change} />}</small></span>
    </a></li>
  ))}</ul>
);

export function Coin({ coin }: { coin: string }) {
  const view = useView<any>("coin", { coin });
  return (
    <Loaded of={view}>{(d) => {
      const r = d.row;
      return <>
        {d.problems.length > 0 && <Notice kind="bad" title={t("problems")} text={d.problems.map((p: string) => (["STALE_DATA", "NOT_TRADABLE", "CONTRACT_CHANGED"].includes(p) ? code("block_", p) : code("fault_", p, "fault_OTHER"))).join(" ")} />}
        <Candles candles={d.candles} />
        {r && <Facts>
          <Fact name={t("price")} strong>{price(r.price)}<small>{dollars(r.price)}</small></Fact>
          <Fact name={t("change_day")}><Change x={r.change} digits={2} /></Fact>
          <Fact name={t("regime_title")}>{code("regime_", r.regime)}</Fact>
          <Fact name={t("funding_hour")} note={t("positive_pays")}>{percent(r.funding, 4, true)}<small>{t("funding_year", { x: percent(yearly(r.funding), 1, true) })}</small></Fact>
          <Fact name={t("basis")}>{percent(r.basis, 3, true)}</Fact>
          <Fact name={t("open_interest")}>{compact(r.open_interest)}</Fact>
          <Fact name={t("volume")}>{compact(r.volume)}</Fact>
          <Fact name={t("volatility")}>{percent(r.volatility, 2)}</Fact>
          <Fact name={t("spread")}>{r.spread_bps === null ? "–" : percent(r.spread_bps / 10_000, 3)}</Fact>
          {d.margin && <Fact name={t("overnight_margin")}>{t("long")} {percent(d.margin.long)}<small>{t("short")} {percent(d.margin.short)}</small></Fact>}
          <Fact name={t("contract")}>{r.contract}<small>{t("contract_size")} {d.size} {coin}</small></Fact>
        </Facts>}
        {d.funding.length > 1 && <Section title={t("funding_hour")}><Lines series={[{ name: t("funding"), colour: "var(--long)", points: d.funding }]} format={(x) => percent(x, 4)} zero={t("positive_pays")} label={t("funding_hour")} /></Section>}
        {d.open_interest.length > 1 && <Section title={t("open_interest")}><Lines series={[{ name: t("open_interest"), colour: "var(--long)", points: d.open_interest }]} format={(x) => plain(x, 0)} label={`${t("open_interest")}, ${coin}`} /></Section>}
        {d.basis.length > 1 && <Section title={t("basis")}><Lines series={[{ name: t("basis"), colour: "var(--long)", points: d.basis }]} format={(x) => percent(x, 3)} zero={t("basis")} label={t("basis")} /></Section>}
        {d.spot && <div class="buttons"><a class="button" href={"#/spot/" + coin}>{t("idea_spot")}</a></div>}
        {d.label !== "MADE_UP" && <p class="quiet">{t("history_growing")}</p>}
      </>;
    }}</Loaded>
  );
}
