import { clock, eur, moment, percent, price, times, weekday } from "../format";
import { ask } from "../engine";
import { code, t } from "../i18n";
import { useMe } from "../me";
import { Opens } from "../opens";
import { attempt, Button, changed, Chip, Confirm, Fact, Facts, go, Loaded, Notice, Side, useView } from "../ui";
import { Lines } from "../charts";
import { Core } from "../board/core";
import { usePace } from "../board/pace";
import { Circuit, Funding, Meter, Mini, Panel, States, Ticker } from "../board/parts";
import { SpikePanel } from "./Spot";
import { useState } from "preact/hooks";

const ORBIT = 12;

export function Today() {
  const view = useView<any>("board"), { device, values } = useMe();
  const [review, setReview] = useState<string | null>(null), moves = usePace(values.motion);
  return (
    <Loaded of={view}>{(d) => {
      const real = d.label !== "MADE_UP", signals = d.signals as any[], rows = d.market as any[];
      const usable = signals.filter((s) => s.action === "EXIT" || !blockedFor(s, values.equity_eur)), calls = usable.filter((s) => s.action !== "EXIT");
      const mine = rows.filter((r) => values.coins.includes(r.coin)), others = rows.filter((r) => !values.coins.includes(r.coin)).sort((a, b) => (b.volume ?? 0) - (a.volume ?? 0));
      const orbit = [...mine, ...others].slice(0, ORBIT);
      return <div class="board">
        <div class="strip"><span class="stamp"><b>{t(real ? "stamp_paper" : "stamp_made_up")}</b><small>{t(real ? "stamp_paper_text" : "stamp_made_up_text")}</small></span><Ticker rows={rows} /></div>

        <Panel title={t("signal")} kind={"verdict-panel " + (usable.length ? "live" : "aside-now")} aside={usable.length ? undefined : t("next_check", { time: clock(d.next_check) })} to={signals.length ? undefined : "signals"}>
          <p class="big">{usable.length ? t("signals_now") : t("stand_aside")}</p>
          {d.stand_aside && !usable.length && <p>{code("why_", d.stand_aside)}</p>}
          <ul class="rows">{signals.map((s) => <li key={s.key}><SignalRow s={s} equity={values.equity_eur} /></li>)}
            <li><a class="row" href="#/signals"><b>{t("futures")}</b><span>{t(usable.length ? "r_signals" : "stand_aside", { n: usable.length })}</span></a></li>
            <li><a class="row" href="#/signals/spot"><b>{t("spot")}</b><span>{t("stand_aside")}</span></a></li>
          </ul>
        </Panel>

        {real && <SpikePanel />}

        {real && !device.notifications && <Notice kind="warn" title={t("allow_notifications")} text={t("need_notifications")}><Button onClick={() => go("settings")}>{t("open_settings")}</Button></Notice>}
        {real && (d.feed.last === null
          ? <Notice kind="warn" title={t("data_none")} text={device.recording ? undefined : t("data_none_text")}>{!device.recording && <Button onClick={() => go("settings")}>{t("open_settings")}</Button>}</Notice>
          : d.feed.stale && <Notice kind="bad" title={t("data_stale")} text={t("data_stale_text")}><Button onClick={() => go("settings")}>{t("open_settings")}</Button></Notice>)}
        {d.limits.map((l: any) => (
          <Notice key={l.money} kind="bad" title={t(l.money === "paper" ? "paper_account" : "real_account")} text={code("limit_", l.reason).replace("{time}", l.until ? moment(l.until) : "")}>
            {l.reason === "DRAWDOWN_HALT" && real && <Button onClick={() => setReview(l.money)}>{t("review_done")}</Button>}
          </Notice>
        ))}

        {d.paper ? <>
          <Panel title={t("paper_result")} aside={t("since", { time: moment(d.paper.since) })} to="performance">
            <p class={"digits " + (d.paper.result_eur < 0 ? "loss" : "gain")}>{eur(d.paper.result_eur, true)}</p>
            <dl class="stats">
              <div><dt>{t("trades")}</dt><dd>{d.paper.trades}</dd></div>
              <div><dt>{t("won_lost")}</dt><dd>{d.paper.wins} / {d.paper.trades - d.paper.wins}</dd></div>
              <div><dt>{t("drawdown")}</dt><dd class="down-text">{eur(-d.paper.fall_eur)}</dd></div>
            </dl>
            <p class="caption">{t(real ? "paper_result_text" : "paper_made_up_text")}</p>
          </Panel>
          <Panel title={t("equity_curve")} kind="wide" to="performance"><Lines series={[{ name: t("paper_result"), colour: "var(--long)", points: d.paper.line }]} format={(x) => eur(x)} zero={t("equity_zero")} label={t("equity_curve")} height={150} falls /></Panel>
        </> : (
          <Panel title={t("days_title")} aside={`${Math.min(d.days, d.days_needed)}\u00a0/\u00a0${d.days_needed}`} kind="wide" to="help/recording">
            <div class="days" aria-hidden="true">{Array.from({ length: d.days_needed }, (_, i) => <i key={i} class={i < d.days ? "full" : undefined} />)}</div>
            <p class="caption">{d.days >= d.days_needed ? t("days_done", { needed: d.days_needed }) : t("days_text", { days: d.days, needed: d.days_needed })}</p>
          </Panel>
        )}

        <section class="panel wide core-panel">
          <header><h2>{t("wave_title", { coin: d.wave.coin })}</h2><h2 class="end">{t("orbit_title")}</h2></header>
          <Core wave={d.wave} coins={orbit} directions={calls.map((s) => s.direction)} days={real ? [Math.min(d.days, d.days_needed), d.days_needed] : null}
            regimes={d.regimes} signals={Object.fromEntries(calls.map((s) => [s.coin, s.direction]))} motion={moves} />
          <dl class="readings">
            <div><dt>{t("r_recorder")}</dt><dd>{real && d.feed.last ? clock(d.feed.last) : "–"}</dd></div>
            <div class={"state " + (usable.length ? "live" : "")}><dt>{t("r_state")}</dt><dd>{usable.length ? t("r_signals", { n: usable.length }) : t("stand_aside")}</dd></div>
            <div><dt>{t("r_next")}</dt><dd>{clock(d.next_check)}</dd></div>
          </dl>
        </section>

        {d.charts.length > 0 && rows.length > 0 && <div class="pair wide minis">{d.charts.map((c: any) => <Mini key={c.coin} coin={c.coin} candles={c.candles} row={rows.find((r) => r.coin === c.coin)} call={usable.find((s) => s.coin === c.coin)} />)}</div>}

        <Panel title={t("circuit_title")} kind="wide" to="strategies"><Circuit rows={d.steps} /><p class="caption">{t("circuit_text")}</p></Panel>

        <div class="pair wide minis">
          <Panel title={t("funding_title")} to="market"><Funding rows={rows} /></Panel>
          <Panel title={t("regime_title")} to="market"><States rows={rows} /><p class="caption">{t("regime_help")}</p></Panel>
        </div>

        <Panel title={t("risk_title")} kind="wide"><div class="columns">{d.accounts.map((a: any) => <Account key={a.money} a={a} />)}</div></Panel>

        <Panel title={t("fills_title")} aside={t("paper")} to="performance">
          {!d.positions.length && !d.paper?.last.length ? <p class="quiet">{t("fills_none")}</p> : <ul class="fills">
            {d.positions.map((p: any) => <Fill key={p.strategy + p.coin} open p={p} from={p.entry} to={p.price} />)}
            {d.paper?.last.map((p: any) => <Fill key={p.strategy + p.coin + p.closed} p={p} from={p.entry} to={p.exit} />)}
          </ul>}
        </Panel>

        <Panel title={t("log_title")}><ul class="log">
          {d.alerts.map((a: any) => <li key={a.key}><time>{moment(a.ts)}</time><b>{t("log_alert")}</b><span>{a.title}<small>{a.body}</small></span></li>)}
          {real && d.feed.last && <li><time>{clock(d.feed.last)}</time><b>{t("log_recorder")}</b><span>{t("log_saved", { n: d.feed.coins })}</span></li>}
          <li><time>{clock(d.now)}</time><b>{t("log_engine")}</b><span>{t("log_looked", { strategies: d.steps.filter((x: any) => x.status === "PAPER").length, signals: signals.length })}</span></li>
          <li><time>{clock(d.next_check)}</time><b>{t("log_next")}</b><span>{t("log_candle")}</span></li>
          {real && <li><time>{weekday(d.next_closure)}</time><b>Coinbase</b><span>{t("log_closure")}</span></li>}
        </ul></Panel>

        <p class="quiet wide">{t("late_note")}</p>
        {review && <Confirm text={t("review_question")} yes={t("review_done")} onNo={() => setReview(null)}
          onYes={async () => { await attempt(() => ask("reviewed", { money: review })); setReview(null); changed(); }} />}
      </div>;
    }}</Loaded>
  );
}

function Fill({ p, from, to, open }: { p: any; from: number; to: number; open?: boolean }) {
  return (
    <li class={p.result_eur < 0 ? "loss" : "gain"}>
      <span class="tag">{t(open ? "risk_open_one" : p.result_eur < 0 ? "fill_loss" : "fill_gain")}</span>
      <span><b>{p.coin}</b> <Side d={p.direction} /><small>{code("name_", p.strategy)}. {price(from)} → {price(to)}</small></span>
      <b class={p.result_eur < 0 ? "down-text" : "up-text"}>{eur(p.result_eur, true)}</b>
    </li>
  );
}

/** The account a signal is judged for: the owner's own if they entered its size, otherwise the paper one. */
export const mainAccount = (equity: number | null) => (equity ? "real" : "paper");
export function blockedFor(s: any, equity: number | null): string | null {
  return s.accounts?.[mainAccount(equity)]?.blocked ?? null;
}

export function SignalRow({ s, equity }: { s: any; equity: number | null }) {
  const blocked = blockedFor(s, equity);
  return (
    <a class="row" href={"#/signal/" + encodeURIComponent(s.key)}>
      <span><b>{code("action_", s.action).replace("{coin}", s.coin)}</b><small>{code("name_", s.strategy)}. {t("valid_until", { time: clock(s.expires) })}</small></span>
      <span>{blocked ? <Chip kind="bad">{t("block_title")}</Chip> : price(s.price)}</span>
    </a>
  );
}

export function Account({ a }: { a: any }) {
  const { values, device } = useMe(), real = a.money === "real", to = !real ? "performance" : device.coinbaseKey ? "account" : "journal";
  return (
    <div class="account opens">
      <h3><Opens to={to}>{t(real ? "real_account" : "paper_account")}</Opens></h3>
      {real && !values.equity_eur ? <Button onClick={() => go("settings")}>{t("set_account")}</Button> : (
        <Facts>
          <Fact name={t("risk_open")}>{a.open}</Fact>
          {a.open > 0 && (["futures", "spot"] as const).map((k) => <Fact key={k} name={t("risk_part", { what: t(k), n: a.parts[k].open })}>{eur(a.parts[k].risk_eur)}</Fact>)}
          <Fact name={t("risk_used")} note={t("of_limit", { limit: percent(a.risk_limit, 2) })}>{eur(a.risk_eur)}<small>{percent(a.risk_share, 2)}</small></Fact>
          <Fact name={t("risk_leverage")} note={t("of_limit", { limit: times(a.leverage_limit) })}>{times(a.leverage)}</Fact>
          {a.coins_eur > 0 && <Fact name={t("risk_coins")} note={real ? t("risk_coins_note") : undefined}>{eur(a.coins_eur)}</Fact>}
          {!!a.fall_eur && <Fact name={t("risk_fall", { x: percent(a.fall, 0) })} note={t("risk_fall_note")}>{eur(-a.fall_eur, true)}</Fact>}
        </Facts>
      )}
      {(!real || values.equity_eur) && <Meter share={a.leverage === null ? null : a.leverage / a.leverage_limit} />}
    </div>
  );
}
