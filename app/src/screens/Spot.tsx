/** Coinbase spot: the coins that are watched, the spikes that were seen, and coins the owner bought. */
import { useEffect, useState } from "preact/hooks";
import { badge, Change, Panel } from "../board/parts";
import { ask, native } from "../engine";
import { clock, compact, eur, inText, moment, money as amountOf, percent, plain, price, toUsd, typed, unit, upTo } from "../format";
import { code, t, type Key } from "../i18n";
import { useMe } from "../me";
import { attempt, Button, changed, Chip, Choice, Fact, Facts, Field, go, Loaded, Notice, Section, Select, Sheet, Switch, useView } from "../ui";
import { At, MoneyField, useDollars } from "./Price";
import { EditLimit, set } from "./Settings";
import { useUrge } from "./Urges";

const OLD = 10 * 60;     // seconds after which a spike is history

/** The three parts of the market. */
export const Halves = ({ on }: { on: "market" | "spot" | "ideas" }) => <div class="halves"><Choice label={t("market")} value={on} onChange={(v) => location.replace("#/" + v)} options={[["market", t("futures")], ["spot", t("spot")], ["ideas", t("ideas")]]} /></div>;

export function SpotMarket() {
  const view = useView<any>("spot_market"), { values } = useMe();
  return <><Halves on="spot" />
    <Loaded of={view}>{(d) => {
      const rows = d.rows as any[], ending = rows.filter((r) => r.ends), stay = rows.filter((r) => !r.ends);
      const barred = stay.filter((r) => r.sold_in?.length === 0), open = stay.filter((r) => r.sold_in?.length !== 0);
      const cheap = open.filter((r) => !r.dear && !r.unknown), dear = open.filter((r) => r.dear), unknown = open.filter((r) => r.unknown);
      return <>
        <ul class="rows"><li><a class="row" href="#/spikes"><span><b>{t("spikes")}</b><small>{t(values.spikes ? "spikes_on" : "spikes_off")}</small></span><span aria-hidden="true">›</span></a></li>
          <li><a class="row" href="#/bursts"><span><b>{t("bursts")}</b><small>{t("volume_what")}</small></span><span aria-hidden="true">›</span></a></li></ul>
        {!rows.length && <Notice title={t("data_none")} text={t("spot_empty")} />}
        {cheap.length > 0 && <Section title={t("spot_cheap")} aside={<span class="quiet">{cheap.length}</span>}><p class="quiet">{t("spot_cheap_text", { usd: inText(`{usd:${d.size}}`) })}</p><Coins rows={cheap} /></Section>}
        {dear.length > 0 && <Section title={t("spot_dear")} aside={<span class="quiet">{dear.length}</span>}><p class="quiet">{t("spot_dear_text")}</p><Coins rows={dear} /></Section>}
        {unknown.length > 0 && <Section title={t("spot_unknown")}><p class="quiet">{t("spot_unknown_text")}</p><Coins rows={unknown} /></Section>}
        {ending.length > 0 && <Section title={t("spot_ending")} aside={<span class="quiet">{ending.length}</span>}><p class="quiet">{t("spot_ending_text")}</p><Coins rows={ending} /></Section>}
        {barred.length > 0 && <Section title={t("spot_barred")}><p class="quiet">{t("spot_barred_text")}</p><Coins rows={barred} /></Section>}
        {rows.length > 0 && <p class="quiet">{t("spot_rule", { usd: inText(`{usd:${d.least_day_usd}}`) })} {t(d.fee.own ? "fee_own" : "fee_assumed", { x: percent(d.fee.share, 2) })} {t("updated", { time: moment(d.ts) })}.</p>}
      </>;
    }}</Loaded></>;
}

/** Coinbase's own notice that it will stop trading a coin. */
export const endsText = (x: { at: number | null }) => (x.at ? t("ends_at", { time: moment(x.at) }) : t("ends_soon"));
export const Ends = ({ of }: { of?: { at: number | null } | null }) => (of ? <small class="down-text">{endsText(of)}</small> : null);

const Coins = ({ rows }: { rows: any[] }) => (
  <ul class="rows">{rows.map((r) => (
    <li key={r.coin}><a class="row coin-row" href={"#/spot/" + r.coin}>
      <i class="round" style={badge(r.coin)} aria-hidden="true">{r.coin.slice(0, 5)}</i>
      <span><b>{r.coin}</b><small>{r.name}. {r.even === null ? compact(r.day_usd) : t("costs_line", { x: percent(r.even, 1) })}</small><Ends of={r.ends} /></span>
      <span>{price(r.price)}<small><Change x={r.change} /></small></span>
    </a></li>
  ))}</ul>
);

/** The state of the live watch. It asks again every few seconds, because the connection comes and goes. */
export function useWatch(name: "spikes" | "bursts") {
  const view = useView<any>(name), { load } = view;
  useEffect(() => { const timer = setInterval(() => { if (!document.hidden) load(); }, 5_000); return () => clearInterval(timer); }, [load]);
  return view;
}
const isAway = (d: any) => (d.live ?? d.on) && d.fast && !d.fast.paused && (!d.fast.last || d.now - d.fast.last > 60);

/** What keeps the live alerts from working, and how well the connection has held. */
export function Live({ d }: { d: any }) {
  const { device } = useMe(), f = d.fast;
  return <>
    {!d.on && <p class="quiet">{t(d.live ? "volume_cost" : "spike_cost")}</p>}
    {d.on && !device.recording && <Notice kind="bad" title={t("spike_needs_recording")}><Button onClick={() => go("settings")}>{t("open_settings")}</Button></Notice>}
    {d.on && !device.notifications && <Notice kind="bad" title={t("need_notifications")}><Button kind="main" onClick={() => native.askNotifications()}>{t("allow_notifications")}</Button></Notice>}
    {d.on && !device.background && <Notice kind="bad" title={t("need_background")}><Button kind="main" onClick={() => native.askBackground()}>{t("allow_background")}</Button></Notice>}
    {d.on && device.recording && (isAway(d) || !f) && <Notice title={t("spike_connecting")} text={t("spike_connecting_text")} />}
    {f?.paused && <Notice title={t("spike_paused")} text={t("spike_paused_text")} />}
    {f?.last && <Facts>
      <Fact name={t("spike_last")}>{moment(f.last)}</Fact>
      <Fact name={t("spike_share")} note={t("since", { time: moment(f.since) })}>{percent(f.share, 1)}</Fact>
      <Fact name={t("spike_longest")}>{duration(f.longest)}</Fact>
    </Facts>}
  </>;
}

// Spikes -------------------------------------------------------------------------------------------
export function Spikes() {
  const view = useWatch("spikes"), { values } = useMe();
  const [editing, setEditing] = useState(false);
  const change = async (key: string, value: unknown) => { if (await set(key, value)) await native.watch(); };
  const practise = async () => { if (await attempt(() => ask("practise"), "practice_set")) { await native.watch(); changed(); setTimeout(changed, 65_000); } };
  return (
    <Loaded of={view}>{(d) => {
      const p = d.practice;
      return <>
        <Notice kind="warn" title={t("spike_warning")} text={t("spike_warning_text")} />
        <div class="card">
          <Switch label={t("spikes")} note={t("spike_what", { rise: percent(d.rules.rise, 0), n: d.watched })} on={d.on} onChange={(on) => change("spikes", on)} />
          <Live d={d} />
        </div>

        {d.on && <Section title={t("practice")}><div class="card">
          <p class="quiet">{t("practice_text")}</p>
          {p && (p.delay === undefined ? <p role="status">{t("practice_waits", { time: clock(p.at) })}</p>
            : <p role="status"><b>{t("practice_took", { x: duration(p.delay, 1) })}</b> {t(("asleep_" + p.asleep) as Key)}</p>)}
          <div class="buttons"><Button onClick={practise}>{t("practice_start")}</Button></div>
        </div></Section>}

        <Section title={t("spike_seen")}>
          {!d.rows.length ? <p class="quiet">{t("spike_none")}</p> : <ul class="rows">{d.rows.map((s: any) => (
            <li key={s.id}><a class="row coin-row" href={`#/spot/${s.coin}?spike=${s.id}`}>
              <i class="round" style={badge(s.coin)} aria-hidden="true">{s.coin.slice(0, 5)}</i>
              <span><b>{s.coin}</b><small>{moment(s.ts)}, {t("times_usual", { x: plain(s.times, 0) })}</small></span><span><Change x={s.rise} /></span>
            </a></li>))}</ul>}
          <ul class="rows"><li><a class="row" href="#/scorecard"><span><b>{t("scorecard")}</b><small>{t("score_what")}</small></span><span aria-hidden="true">›</span></a></li></ul>
        </Section>

        {d.risen.length > 0 && <Section title={t("risen")}>
          <p class="quiet">{t("risen_text", { time: moment(d.risen_at) })}</p>
          <ul class="rows">{d.risen.map((r: any) => (
            <li key={r.coin}><a class="row coin-row" href={"#/spot/" + r.coin}>
              <i class="round" style={badge(r.coin)} aria-hidden="true">{r.coin.slice(0, 5)}</i>
              <span><b>{r.coin}</b><small>{t(("risen_" + r.why) as Key, { time: r.ts ? moment(r.ts) : "", rise: percent(r.rise, 1), usd: compact(r.usd), need: compact(r.need), day: compact(r.day_usd), least: compact(d.rules.least_day_usd), limit: percent(d.rules.rise, 0) })}</small><Ends of={r.ends} /></span>
              <span><Change x={r.change} /></span>
            </a></li>))}</ul>
        </Section>}

        <Section title={t("spike_choices")}><div class="card">
          <Choice label={t("spike_rise")} value={String(values.spike_rise)} onChange={(v) => change("spike_rise", Number(v))} options={d.rises.map((x: number) => [String(x), percent(x, 0)])} />
          <Select label={t("spike_exit")} value={values.spike_exit} onChange={(v) => change("spike_exit", v)} options={exits(d.exits)} />
          <Switch label={t("spike_wifi")} note={t("spike_wifi_text")} on={values.spike_wifi} onChange={(on) => change("spike_wifi", on)} />
          <div><p>{t("spot_budget")}: <b>{values.spot_budget_eur ? eur(values.spot_budget_eur) : t("not_set")}</b></p><p class="quiet">{t("spot_budget_text")}</p>
            <div class="buttons"><Button onClick={() => setEditing(true)}>{t("spot_budget_set")}</Button></div></div>
          {editing && <EditLimit id="spot_budget_eur" name="spot_budget" onClose={() => setEditing(false)} />}
        </div></Section>
        <p class="quiet">{t("spike_late")}</p>
      </>;
    }}</Loaded>
  );
}

export const duration = (s: number, digits = 0) => (s < 90 ? plain(s, digits) + " s" : s < 5400 ? plain(s / 60, 0) + " min" : plain(s / 3600, 1) + " h");
const exits = (all: Record<string, any>): [string, string][] => Object.entries(all).map(([k, x]) => [k, exitText(x)]);
export const exitText = (x: { stop: number | null; target: number | null; trail: number | null; longest: number }) =>
  t(x.trail === null ? "exit_target" : "exit_trail", { target: percent(x.target, 0), stop: percent(x.stop, 0), trail: percent(x.trail, 0), min: x.longest / 60 });

// One coin -----------------------------------------------------------------------------------------
export function SpotCoin({ coin, spike, burst }: { coin: string; spike: string | null; burst: string | null }) {
  const view = useView<any>("spot_plan", { coin, ...(spike ? { spike: Number(spike) } : {}), ...(burst ? { volume: Number(burst) } : {}) });
  const [buying, setBuying] = useState(false), { values } = useMe(), urge = useUrge(coin);
  return (
    <Loaded of={view}>{(d) => {
      const c = d.row, v = d.burst, s = spike ? d.spike : null, age = s ? Date.now() / 1000 - s.ts : 0, real = d.exits[d.exit].most.real;
      const pair = !d.sold_in ? "USD" : d.sold_in.includes("USDC") ? "USDC" : d.sold_in[0];
      return <>
        {s && <Panel title={t("spike_title", { x: percent(s.rise, 1, true) })} aside={moment(s.ts)}>
          <Facts>
            <Fact name={t("spike_price")} strong>{price(s.price)}<At x={[s.price]} /></Fact>
            <Fact name={t("spike_before")}>{price(s.before)}</Fact>
            <Fact name={t("spike_volume")} note={t("times_usual", { x: plain(s.times, 0) })}>{compact(s.usd)}</Fact>
          </Facts>
        </Panel>}
        {v && <><Panel title={t("volume_title", { x: plain(v.times, 0) })} aside={moment(v.ts)}>
          <Facts>
            <Fact name={t("spike_volume")} strong>{compact(v.usd)}</Fact>
            <Fact name={t("volume_change")}><Change x={v.change} digits={1} /></Fact>
            <Fact name={t("spike_price")}>{price(v.price)}<At x={[v.price]} /></Fact>
          </Facts>
        </Panel>
          {Date.now() / 1000 - v.ts > OLD ? <Notice kind="warn" title={t("spike_old")} text={t("spike_old_text")} /> : <Notice kind="warn" title={t("spike_warning")} text={t("volume_warning")} />}</>}
        {v ? null : s && age > OLD ? <Notice kind="warn" title={t("spike_old")} text={t("spike_old_text")} />
          : (d.watched || d.spike) && <Notice kind="warn" title={t("spike_warning")} text={t("spike_warning_text")} />}
        {d.ends && <Notice kind="bad" title={endsText(d.ends)} text={t("ends_text")}>{d.ends.link && <Button onClick={() => native.browse({ url: d.ends.link })}>{t("ends_open")}</Button>}</Notice>}
        {c && !d.watched && <Notice kind="warn" title={t("thin_title")} text={t("thin_text", { usd: compact(c.day_usd), least: compact(d.least_day_usd) })} />}
        {d.halt.real && <Notice kind="bad" title={code("block_", d.halt.real)} />}
        {d.sold_in?.length === 0 && <Notice kind="bad" title={t("spot_barred_text")} />}
        <Facts>
          {c && <><Fact name={t("price")} note={t("spot_price_age")}>{price(c.price)}<At x={[c.price]} /></Fact><Fact name={t("change_day")}><Change x={c.change} digits={2} /></Fact><Fact name={t("volume")}>{compact(c.day_usd)}</Fact></>}
          <Fact name={t("spot_even")} note={t(d.fee.own ? "fee_own" : "fee_assumed", { x: percent(d.fee.share, 2) })} strong>{d.book === null ? t("at_least", { x: percent(d.even, 1, true) }) : percent(d.even, 1, true)}<small>{d.book === null ? t("spot_unknown") : t("spot_book", { x: percent(d.book, 2) })}</small></Fact>
          <Fact name={t("spot_most")} note={t(d.budget ? "spot_most_note" : "spot_no_budget")}>{upTo(real)}</Fact>
          {d.sold_in?.length > 0 && <Fact name={t("spot_pays_with")}>{d.sold_in.join(", ")}</Fact>}
          {c?.limit_only && <Fact name={t("spot_limit_only")}>{t("yes")}</Fact>}
        </Facts>
        {urge.panel}
        <div class="buttons">
          <a class="button main" href={"#/check/" + coin}>{t("check")}</a>
          {c && urge.button}
          {!d.read_only && <Button onClick={() => setBuying(true)}>{t("bought")}</Button>}
          <Button onClick={() => native.browse({ url: `https://www.coinbase.com/advanced-trade/spot/${coin}-${pair}` })}>{t("open_coinbase")}</Button>
          {d.futures && <a class="button" href={"#/coin/" + coin}>{t("coin_future")}</a>}
          {!d.budget && <Button onClick={() => go("spikes")}>{t("spot_budget_set")}</Button>}
        </div>
        <p class="quiet">{t("bought_text")}</p>
        {buying && <Bought d={d} start={s && age <= OLD ? s.price : null} spike={s?.id} usual={values.spike_exit} onClose={() => setBuying(false)} />}
      </>;
    }}</Loaded>
  );
}

function Bought({ d, start, spike, usual, onClose }: { d: any; start: number | null; spike?: number; usual: string; onClose: () => void }) {
  const [money, setMoney] = useState<"paper" | "real">("paper"), at = useDollars(start, "eur"), [amount, setAmount] = useState(""), [rule, setRule] = useState(usual);
  const x = d.exits[rule], p = at.usd, typedAmount = typed(amount), n = typedAmount === null ? null : toUsd(typedAmount), most = x.most[money] as number | null, off = x.stop ?? x.trail;
  const save = async () => {
    if (await attempt(() => ask("spot_buy", { coin: d.coin, price: p, usd: n, money, exit_rule: rule, ...(spike ? { spike } : {}) }), "saved")) { await native.watch(); location.hash = "#/journal"; changed(); }
  };
  return (
    <Sheet title={t("bought_title", { coin: d.coin })} onClose={onClose}>
      <div class="form">
        <Choice label={t("money")} value={money} onChange={setMoney} options={[["paper", t("paper")], ["real", t("real")]]} />
        <div class="pair">
          <MoneyField label={t("bought_at")} of={at} />
          <Field label={t("bought_amount", { unit: unit() })} inputMode="decimal" value={amount} onInput={setAmount} note={most === null ? undefined : t("at_most", { x: upTo(most) })} />
        </div>
        <Select label={t("spike_exit")} value={rule} onChange={setRule} options={exits(d.exits)} />
        {p && n ? <Facts>
          <Fact name={t("stop")}>{price(p * (1 - off))}<At x={[p * (1 - off)]} /></Fact>
          {x.target && <Fact name={t("target")}>{price(p * (1 + x.target))}<At x={[p * (1 + x.target)]} /></Fact>}
          <Fact name={t("loss_if_stopped")} note={t("loss_note")}>{amountOf(n * x.loss)}</Fact>
        </Facts> : null}
        {most !== null && n !== null && n > most * 1.05 && <Notice kind="bad" title={t("bought_too_much")} />}
        <Notice kind="warn" title={t("bought_stop")} text={t("bought_exit")} />
        <div class="buttons"><Button kind="main" disabled={!p || !n} onClick={save}>{t("save")}</Button><Button onClick={onClose}>{t("cancel")}</Button></div>
      </div>
    </Sheet>
  );
}

/** On the first screen: is the watch on, and what did it see last? */
export function SpikePanel() {
  const { data: d } = useWatch("spikes"), { device } = useMe();
  if (!d) return null;
  const dead = !device.recording || !device.notifications, state = !d.on ? "off" : dead ? "blocked" : d.fast?.paused ? "paused" : !d.fast || isAway(d) ? "connecting" : "live";
  return (
    <Panel title={t("spikes")} to="spikes" aside={d.on ? t("spike_coins", { n: d.watched }) : t("off")}>
      {d.on && <p role="status"><Chip kind={state === "live" ? "good" : state === "blocked" ? "bad" : undefined}>{t(`watch_${state}` as Key)}</Chip>{state === "live" && " " + t("watch_last", { time: clock(d.fast.last) })}</p>}
      {d.on && d.rows.length > 0 && <ul class="rows">{d.rows.slice(0, 3).map((s: any) => (
        <li key={s.id}><a class="row" href={`#/spot/${s.coin}?spike=${s.id}`}><span><b>{s.coin}</b><small>{moment(s.ts)}</small></span><span><Change x={s.rise} /></span></a></li>))}</ul>}
      <p class="caption">{t(!d.on ? "spike_panel_off" : d.rows.length ? "spike_panel" : "spike_none")} <a href="#/spikes">{t(d.on ? "spike_more" : "spike_turn_on")}</a></p>
    </Panel>
  );
}
