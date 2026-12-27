/** All signals, futures and spot apart. Their numbers differ too much for one list, but their risk is added up. */
import { Circuit, Panel } from "../board/parts";
import { clock, moment } from "../format";
import { code, t, type Key } from "../i18n";
import { useMe } from "../me";
import { Button, Choice, Fact, Facts, go, Loaded, Section, useView } from "../ui";
import { Account, blockedFor, SignalRow } from "./Today";

type Side = "futures" | "spot";
const TELLS: Record<Side, Key[]> = { futures: ["tells_f_1", "tells_f_2", "tells_f_3", "tells_f_4"], spot: ["tells_s_1", "tells_s_2", "tells_s_3", "tells_s_4"] };

export function Signals({ on }: { on: Side }) {
  const view = useView<any>("signals"), { values } = useMe();
  return <>
    <div class="halves"><Choice label={t("signals")} value={on} onChange={(v) => location.replace("#/signals" + (v === "spot" ? "/spot" : ""))} options={[["futures", t("futures")], ["spot", t("spot")]]} /></div>
    <Loaded of={view}>{(d) => {
      const side = d[on], signals = side.signals as any[], usable = signals.filter((s) => s.action === "EXIT" || !blockedFor(s, values.equity_eur));
      return <>
        <Panel title={t(on)} kind={"verdict-panel " + (usable.length ? "live" : "aside-now")} to={signals.length ? undefined : on === "futures" ? "help/aside" : "help/signals"}>
          <p class="big">{t(usable.length ? "signals_now" : "stand_aside")}</p>
          {side.stand_aside && !usable.length && <p>{code("why_", side.stand_aside)}</p>}
          {signals.length > 0 && <ul class="rows">{signals.map((s) => <li key={s.key}><SignalRow s={s} equity={values.equity_eur} /></li>)}</ul>}
        </Panel>

        {on === "futures" && <>
          <Facts>
            <Fact name={t("r_next")} to="market">{clock(side.next_check)}</Fact>
            <Fact name={t("days_title")} to="help/recording">{t("ideas_of", { n: Math.min(side.days, side.days_needed), all: side.days_needed })}</Fact>
          </Facts>
          <Panel title={t("circuit_title")} to="strategies"><Circuit rows={side.steps} /><p class="caption">{t("circuit_text")}</p></Panel>
        </>}
        {on === "spot" && <><p>{t("spot_not_here")}</p>
          <ul class="rows">{([["check", "check"], ["spot", "spot_all_coins"], ["spikes", "spikes"], ["ideas", "ideas"]] as const).map(([to, name]) => <li key={to}><a class="row" href={"#/" + to}><b>{t(name)}</b><span aria-hidden="true">›</span></a></li>)}</ul></>}

        <Panel title={t("tells_title")} to={on === "futures" ? "help/reading" : "help/signals"}><ul class="tells">{TELLS[on].map((k) => <li key={k}>{t(k)}</li>)}</ul></Panel>
        {on === "futures" && <div class="buttons"><Button onClick={() => go("calculator")}>{t("calculator")}</Button></div>}

        <Section title={t("risk_both")}><p class="quiet">{t("risk_both_text")}</p><div class="columns">{d.accounts.map((a: any) => <Account key={a.money} a={a} />)}</div></Section>

        {on === "futures" && side.sent.length > 0 && <Section title={t("signals_sent")}><ul class="rows">{side.sent.map((s: any) => (
          <li key={s.key}><a class="row" href={"#/signal/" + encodeURIComponent(s.key)}><span><b>{code("action_", s.action).replace("{coin}", s.coin)}</b><small>{code("name_", s.strategy)}</small></span><span>{moment(s.time)}</span></a></li>))}</ul></Section>}
        <p class="quiet">{t("late_note")}</p>
      </>;
    }}</Loaded>
  </>;
}
