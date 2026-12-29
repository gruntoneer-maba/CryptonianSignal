import { Candles, type Level } from "../charts";
import { eur, moment, NONE, percent, plain, price, times } from "../format";
import { code, reason, t, type Key } from "../i18n";
import { useMe } from "../me";
import { Button, Chip, Fact, Facts, go, Loaded, Notice, Section, useView } from "../ui";
import { At } from "./Price";
import { mainAccount } from "./Today";

export function Signal({ id }: { id: string }) {
  const view = useView<any>("signal", { key: id }), { values } = useMe();
  return (
    <Loaded of={view}>{(s) => {
      const enter = s.action !== "EXIT", own = mainAccount(values.equity_eur), mine = s.accounts?.[own];
      const levels: Level[] = enter ? [
        { name: t("entry"), at: s.price, band: s.zone, colour: "var(--warn)" },
        { name: t("stop"), at: s.stop, colour: "var(--bad)" },
        ...(s.target ? [{ name: t("target"), at: s.target, colour: "var(--good)" }] : []),
        ...(mine?.liquidation ? [{ name: t("liquidation"), at: mine.liquidation, colour: "var(--third)" }] : []),
      ] : [{ name: t("price"), at: s.price, colour: "var(--accent)" }];
      const params = new URLSearchParams({ signal: s.key, coin: s.coin, direction: String(s.direction), entry: String(s.price), stop: String(s.stop), contracts: String(mine?.contracts || "") });
      return <>
        <div class="verdict">
          <h2>{code("action_", s.action).replace("{coin}", s.coin)}</h2>
          <div class="chips" style={{ marginTop: "0.75rem" }}><Chip>{code("name_", s.strategy)}</Chip><Chip>{t("paper")}</Chip></div>
        </div>
        {s.withdrawn && <Notice kind="warn" title={t("withdrawn")} />}
        {s.expired && <Notice kind="warn" title={t("expired")} />}
        {s.paused && <Notice kind="warn" title={t("strategy_paused")} />}
        {enter && mine?.blocked && <Notice kind="bad" title={t("block_title")} text={code("block_", mine.blocked)} />}
        <Candles candles={s.candles} levels={levels} />
        <Section title={t("why")}><p>{reason(s.reason)}</p></Section>
        {enter && <Section title={t("against")}><p>{reason(s.against)}</p></Section>}
        <Facts>
          <Fact name={t("contract")}>{s.contract}</Fact>
          <Fact name={t("time")}>{moment(s.time)}</Fact>
          {enter && <>
            <Fact name={t("zone")}>{price(s.zone[0])} – {price(s.zone[1])}<At x={s.zone} /></Fact>
            <Fact name={t("stop")}>{price(s.stop)}<At x={[s.stop]} /></Fact>
            <Fact name={t("target")}>{s.target ? <>{price(s.target)}<At x={[s.target]} /></> : t("no_target")}</Fact>
          </>}
          <Fact name={t("valid_until", { time: "" }).trim()}>{moment(s.expires)}</Fact>
        </Facts>
        {enter && <Section title={t("exit_plan")}><p>{code("exit_", s.strategy[0])}</p></Section>}
        {enter && <Section title={t("sizes")}><div class="columns">
          {(["paper", "real"] as const).map((m) => <Size key={m} money={m} p={s.accounts[m]} />)}
        </div></Section>}
        <Section title={t("past_results")}>
          <div class="columns"><Past name="backtest" h={s.history} /><Past name="paper_trading" h={s.paper} /></div>
        </Section>
        {enter && !s.expired && s.label !== "MADE_UP" && <div class="buttons">
          <Button kind={mine?.blocked ? "second" : "main"} onClick={() => go("trade?" + params)}>{t("took_it")}</Button>
          <Button onClick={() => go("trade?kind=skipped&" + params)}>{t("skipped_it")}</Button>
        </div>}
        <Notice title={t("late_note")} />
      </>;
    }}</Loaded>
  );
}

function Size({ money, p }: { money: "paper" | "real"; p: any }) {
  return (
    <div class="card"><h3>{t(money === "real" ? "real_account" : "paper_account")}</h3>
      {!p ? <Button onClick={() => go("settings")}>{t("set_account")}</Button> : <Plan p={p} />}
    </div>
  );
}

export function Plan({ p }: { p: any }) {
  return <>
    {p.blocked && <p class="bad-text">{code("block_", p.blocked)}</p>}
    <Facts>
      <Fact name={t("contracts")} strong>{p.contracts}</Fact>
      {p.contracts > 0 && <>
        <Fact name={t("loss_if_stopped")} note={t("loss_note")} strong>{eur(p.loss_eur)}</Fact>
        <Fact name={t("notional")}>{eur(p.notional_eur)}</Fact>
        <Fact name={t("leverage")}>{times(p.leverage)}</Fact>
        <Fact name={t("margin")}>{eur(p.margin_eur)}</Fact>
        <Fact name={t("liquidation")}>{p.liquidation ? <>{price(p.liquidation)}<At x={[p.liquidation]} /></> : t("no_liquidation")}</Fact>
        {p.liquidation && <Fact name={t("stop_to_liquidation")}>{percent(p.stop_to_liquidation)}</Fact>}
        <Fact name={t("reward")}>{p.reward_to_risk === null ? t("no_target") : plain(p.reward_to_risk)}</Fact>
        <Fact name={t("fees")}>{eur(p.fees_eur)}</Fact>
        <Fact name={t("slippage")}>{eur(p.slippage_eur)}</Fact>
        <Fact name={t("funding_for", { hours: Math.round(p.hours) })} note={p.funding_eur < 0 ? t("receive") : undefined}>{eur(p.funding_eur)}</Fact>
        <Fact name={t("costs") + ", " + t("total").toLowerCase()}>{eur(p.cost_eur)}</Fact>
      </>}
    </Facts>
  </>;
}

export function Past({ name, h }: { name: Key; h: any }) {
  const r = (x: number | null) => (x === null ? NONE : t("r_unit", { x: plain(x, 2, true) }));
  return (
    <div class="card"><h3>{t(name)}</h3>
      {!h.trades ? <p class="quiet">{t("no_results")}</p> : <>
        <Facts>
          <Fact name={t("trades")}>{h.trades}</Fact>
          <Fact name={t("average_r")}>{r(h.average_r)}</Fact>
          <Fact name={t("worst_r")}>{r(h.worst_r)}</Fact>
          <Fact name={t("wins")}>{h.wins} / {h.trades}</Fact>
        </Facts>
        {h.trades < 100 && <p class="quiet">{t("small_sample")}</p>}
      </>}
    </div>
  );
}
