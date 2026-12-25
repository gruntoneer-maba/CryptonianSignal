import { clock, eur, moment, percent, price, times, weekday } from "../format";
import { ask } from "../engine";
import { code, t } from "../i18n";
import { useMe } from "../me";
import { attempt, Button, changed, Chip, Confirm, Fact, Facts, go, Loaded, Notice, Section, Side, useView } from "../ui";
import { useState } from "preact/hooks";

export function Today() {
  const view = useView<any>("today"), { device, values } = useMe();
  const [review, setReview] = useState<string | null>(null);
  return (
    <Loaded of={view}>{(d) => {
      const real = d.label !== "MADE_UP", signals = d.signals as any[];
      const usable = signals.filter((s) => s.action === "EXIT" || !blockedFor(s, values.equity_eur));
      return <>
        <div class="verdict">
          <h2>{usable.length ? t("signals_now") : t("stand_aside")}</h2>
          {d.stand_aside && !usable.length && <p>{code("why_", d.stand_aside)}</p>}
        </div>
        {real && !device.notifications && <Notice kind="warn" title={t("allow_notifications")} text={t("need_notifications")}><Button onClick={() => go("settings")}>{t("open_settings")}</Button></Notice>}
        {real && (d.feed.last === null
          ? <Notice kind="warn" title={t("data_none")} text={device.recording ? undefined : t("data_none_text")}>{!device.recording && <Button onClick={() => go("settings")}>{t("open_settings")}</Button>}</Notice>
          : d.feed.stale && <Notice kind="bad" title={t("data_stale")} text={t("data_stale_text")}><Button onClick={() => go("settings")}>{t("open_settings")}</Button></Notice>)}
        {d.limits.map((l: any) => (
          <Notice key={l.money} kind="bad" title={t(l.money === "paper" ? "paper_account" : "real_account")} text={code("limit_", l.reason).replace("{time}", l.until ? moment(l.until) : "")}>
            {l.reason === "DRAWDOWN_HALT" && real && <Button onClick={() => setReview(l.money)}>{t("review_done")}</Button>}
          </Notice>
        ))}
        {signals.length > 0 && <ul class="rows">{signals.map((s) => <li key={s.key}><SignalRow s={s} equity={values.equity_eur} /></li>)}</ul>}
        {real && d.stand_aside === "NO_STRATEGY_PASSED" && (
          <Section title={t("days_title")}>
            <div class="days" aria-hidden="true">{Array.from({ length: d.days_needed }, (_, i) => <i key={i} class={i < d.days ? "full" : undefined} />)}</div>
            <p class="quiet">{d.days >= d.days_needed ? t("days_done", { needed: d.days_needed }) : t("days_text", { days: d.days, needed: d.days_needed })}</p>
          </Section>
        )}
        <Section title={t("regime_title")}>
          <Facts>{d.regimes.map((r: any) => <Fact key={r.coin} name={r.coin}>{code("regime_", r.regime)}</Fact>)}</Facts>
          <p class="quiet">{t("regime_help")} {t("next_check", { time: clock(d.next_check) })}.</p>
        </Section>
        <Section title={t("risk_title")}>
          <div class="columns">{d.accounts.map((a: any) => <Account key={a.money} a={a} />)}</div>
        </Section>
        {d.positions.length > 0 && (
          <Section title={t("positions_title")}>
            <ul class="rows">{d.positions.map((p: any) => (
              <li key={p.strategy + p.coin} class="row"><span><b>{p.coin}</b> <Side d={p.direction} /><small>{code("name_", p.strategy)}, {t("since", { time: moment(p.opened) })}</small></span>
                <span>{eur(p.result_eur, true)}<small>{t("stop")} {price(p.stop)}</small></span></li>
            ))}</ul>
          </Section>
        )}
        {d.alerts.length > 0 && (
          <Section title={t("alerts_title")}>
            <ul class="rows">{d.alerts.map((a: any) => <li key={a.key} class="row"><span><b>{a.title}</b><small>{a.body}</small></span><span><small>{moment(a.ts)}</small></span></li>)}</ul>
          </Section>
        )}
        <p class="quiet">{t("closure", { time: weekday(d.next_closure) })}. {t("late_note")}</p>
        {review && <Confirm text={t("review_question")} yes={t("review_done")} onNo={() => setReview(null)}
          onYes={async () => { await attempt(() => ask("reviewed", { money: review })); setReview(null); changed(); }} />}
      </>;
    }}</Loaded>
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

function Account({ a }: { a: any }) {
  const { values } = useMe(), real = a.money === "real";
  return (
    <div class="card">
      <h3>{t(real ? "real_account" : "paper_account")}</h3>
      {real && !values.equity_eur ? <Button onClick={() => go("settings")}>{t("set_account")}</Button> : (
        <Facts>
          <Fact name={t("risk_open")}>{a.open}</Fact>
          <Fact name={t("risk_used")} note={t("of_limit", { limit: percent(a.risk_limit, 2) })}>{eur(a.risk_eur)}<small>{percent(a.risk_share, 2)}</small></Fact>
          <Fact name={t("risk_leverage")} note={t("of_limit", { limit: times(a.leverage_limit) })}>{times(a.leverage)}</Fact>
        </Facts>
      )}
    </div>
  );
}
