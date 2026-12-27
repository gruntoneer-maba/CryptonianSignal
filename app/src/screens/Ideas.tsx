/** Ideas: why some coins could succeed, what speaks against them, and what following them on paper has brought. Never a signal. */
import { badge, Change } from "../board/parts";
import { Lines } from "../charts";
import { native } from "../engine";
import { day, moment, percent, plain, price } from "../format";
import { language, t, type Key } from "../i18n";
import { Button, Fact, Facts, Loaded, Notice, Section, useView } from "../ui";
import { Ends, endsText, Halves } from "./Spot";

const OLD = 14 * 86_400;      // the texts are renewed about once a week
const date = (text: string) => Date.parse(text + "T12:00:00Z") / 1000;
const PARTS = ["what", "why", "against", "watch"] as const;

export function Ideas() {
  const view = useView<any>("ideas");
  return <><Halves on="ideas" />
    <Loaded of={view}>{(d) => {
      const of = (g: string) => (d.rows as any[]).filter((r) => r.group === g);
      return <>
        <Notice kind="warn" title={t("ideas_title")} text={t("ideas_text")} />
        {d.now - date(d.updated) > OLD && <Notice title={t("ideas_old", { date: day(date(d.updated)) })} text={t("ideas_old_text")} />}
        <Section title={t("ideas_picks")} aside={<span class="quiet">{t("paper")}</span>}>
          <Result g={d.groups.picks} d={d} />
          {d.line.length > 1 && <Lines series={[{ name: t("ideas_picks"), colour: "var(--long)", points: d.line }, { name: t("curve_btc"), colour: "var(--warn)", points: d.btc_line }]} format={(x) => percent(x, 1)} zero={t("curve_cash")} label={t("ideas_line")} />}
          <Coins rows={of("picks")} />
        </Section>
        <Section title={t("ideas_new")} aside={<span class="quiet">{t("paper")}</span>}>
          <p class="quiet">{t("ideas_new_text")}</p>
          <Result g={d.groups.new} d={d} />
          <Coins rows={of("new")} />
        </Section>
        <p class="quiet">{t("ideas_rule", { usd: "$" + plain(d.stake, 0), fee: percent(d.fee.share, 2) })}</p>
        <p class="quiet">{t("ideas_updated", { date: day(date(d.updated)) })}</p>
      </>;
    }}</Loaded></>;
}

/** What the whole group brought, next to bitcoin bought at the same moments, and to cash, which stays at zero. */
function Result({ g, d }: { g: any; d: any }) {
  if (g.result === null) return <p class="quiet">{t("ideas_waiting")}</p>;
  return <>
    <Facts>
      <Fact name={t("ideas_all", { n: g.n })} note={t("ideas_since", { time: moment(g.at) })} strong><Change x={g.result} /></Fact>
      <Fact name={t("curve_btc")} note={t("ideas_btc_note")}><Change x={g.btc} /></Fact>
      <Fact name={t("curve_cash")}>{percent(0, 1)}</Fact>
      <Fact name={t("ideas_ahead")}>{t("ideas_of", { n: g.ahead, all: g.n })}</Fact>
    </Facts>
    <p class="quiet">{t(g.early ? "ideas_early" : "ideas_few", { date: day(g.first_look), usd: "$" + plain(d.stake, 0) })}</p>
  </>;
}

const Coins = ({ rows }: { rows: any[] }) => (
  <ul class="rows">{rows.map((r) => (
    <li key={r.coin}><a class="row coin-row" href={"#/idea/" + r.coin}>
      <i class="round" style={badge(r.coin)} aria-hidden="true">{r.coin.slice(0, 5)}</i>
      <span><b>{r.name}</b><small>{r[language()]?.what ?? t("ideas_removed")}</small><Ends of={r.ends} />{r.sold_in?.length === 0 && <small class="down-text">{t("spot_barred_text")}</small>}</span>
      <span>{r.paper && r.paper.result !== null ? <Change x={r.paper.result} /> : "–"}</span>
    </a></li>
  ))}</ul>
);

export function Idea({ coin }: { coin: string }) {
  const view = useView<any>("ideas");
  return (
    <Loaded of={view}>{(d) => {
      const r = d.rows.find((x: any) => x.coin === coin), p = r?.paper;
      if (!r) return <Notice title={t("ideas_removed")} />;
      const words = r[language()], pair = !r.sold_in?.length || r.sold_in.includes("USD") ? "USD" : r.sold_in.includes("USDC") ? "USDC" : r.sold_in[0];
      return <>
        <h2>{r.name}</h2>
        {r.ends && <Notice kind="bad" title={endsText(r.ends)} text={t("ends_text")}>{r.ends.link && <Button onClick={() => native.browse({ url: r.ends.link })}>{t("ends_open")}</Button>}</Notice>}
        {r.sold_in?.length === 0 && <Notice kind="bad" title={t("spot_barred_text")} />}
        {!words && <Notice title={t("ideas_removed")} />}
        {words && PARTS.map((k) => k === "against" ? <Notice key={k} kind="warn" title={t("idea_against")} text={words[k]} />
          : <div key={k}><h3>{t(("idea_" + k) as Key)}</h3><p>{words[k]}</p></div>)}
        <Section title={t("idea_paper")} aside={<span class="quiet">{t("paper")}</span>}>
          {!p ? <p class="quiet">{t("ideas_starts", { time: moment(r.follow) })}</p> : <Facts>
            <Fact name={t("idea_result")} note={t("ideas_since", { time: moment(p.at) })} strong><Change x={p.result} /></Fact>
            <Fact name={t("curve_btc")} note={t("ideas_btc_note")}><Change x={p.bitcoin} /></Fact>
            <Fact name={t("idea_start")}>{price(p.start)}</Fact>
            <Fact name={t("idea_now")} note={p.ts ? moment(p.ts) : undefined}>{price(p.price)}</Fact>
            <Fact name={t("idea_cost")} note={t(d.fee.own ? "fee_own" : "fee_assumed", { x: percent(d.fee.share, 2) })}>{p.book === null ? t("spot_unknown") : t("spot_book", { x: percent(p.book, 2) })}</Fact>
          </Facts>}
          <p class="quiet">{t("ideas_one")}</p>
        </Section>
        <div class="buttons">
          <a class="button" href={"#/check/" + coin}>{t("check")}</a>
          {r.listed && <a class="button" href={"#/spot/" + coin}>{t("idea_spot")}</a>}
          {r.sold_in?.length !== 0 && <Button onClick={() => native.browse({ url: `https://www.coinbase.com/advanced-trade/spot/${coin}-${pair}` })}>{t("open_coinbase")}</Button>}
        </div>
        {r.sources.length > 0 && <Section title={t("idea_sources")}>
          <ul class="rows">{r.sources.map(([name, url]: [string, string]) => <li key={url}><button type="button" class="row" onClick={() => native.browse({ url })}><span>{name}</span><span aria-hidden="true">›</span></button></li>)}</ul>
          <p class="quiet">{t("idea_written", { date: day(date(r.written)) })}</p>
        </Section>}
      </>;
    }}</Loaded>
  );
}
