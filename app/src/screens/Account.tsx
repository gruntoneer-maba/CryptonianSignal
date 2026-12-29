/** The owner's own Coinbase account, seen through a key that can only look. */
import type { ComponentChildren } from "preact";
import { useEffect, useState } from "preact/hooks";
import { fromBase64 } from "../backup";
import { EngineError, native } from "../engine";
import { amount, eur, euroPrice, inEuro, moment, money, plain, price } from "../format";
import { problem, t, type Key } from "../i18n";
import { useMe } from "../me";
import { attempt, Button, changed, Chip, Confirm, Fact, Facts, Field, go, Loaded, Notice, sayKey, Section, Side, useView } from "../ui";
import { At } from "./Price";
import { set } from "./Settings";
import { Ends } from "./Spot";

const KEYS = "https://portal.cdp.coinbase.com/api-keys/secret";
const OLD = 5 * 60;     // seconds after which the values are read again when the owner opens this screen
const STEPS = ["key_step_1", "key_step_2", "key_step_3", "key_step_4", "key_step_5"] as const;

export function Account() {
  const { device, values } = useMe(), view = useView<any>("own_account");
  if (values.demo) return <Notice title={t("account_demo")} />;
  return <Loaded of={view}>{(d) => (device.coinbaseKey && d.known ? <Shown d={d} /> : <Connect trouble={d.known?.problem ?? null} />)}</Loaded>;
}

function Connect({ trouble }: { trouble: string | null }) {
  const [text, setText] = useState(""), [error, setError] = useState<string | null>(null);
  const use = async (key: string) => {
    setError(null);
    try {
      const { code } = await native.connectAccount({ text: key });
      if (code) throw new EngineError(code);
      setText("");
      sayKey("account_connected");
      changed();
    } catch (e) { setError(problem(e)); }
  };
  const choose = async () => {
    const { data } = await native.openFile();
    if (data) await use(new TextDecoder().decode(fromBase64(data)));
  };
  return <>
    <p>{t("account_intro")}</p>
    {trouble && !error && <Notice kind="bad" title={problem(new EngineError(trouble))} />}
    <Section title={t("key_make")}><div class="card">
      <ol class="steps-list">{STEPS.map((k) => <li key={k}>{t(k)}</li>)}</ol>
      <div class="buttons"><Button onClick={() => native.browse({ url: KEYS })}>{t("key_open")}</Button></div>
    </div></Section>
    <Section title={t("key_enter")}><div class="card">
      <div class="buttons"><Button kind="main" onClick={choose}>{t("key_file")}</Button></div>
      <Field label={t("key_paste")} type="password" value={text} onInput={setText} />
      <div class="buttons"><Button disabled={!text.trim()} onClick={() => use(text)}>{t("key_use")}</Button></div>
      {error && <Notice kind="bad" title={error} />}
      <p class="quiet">{t("key_safe")}</p>
    </div></Section>
  </>;
}

/** A coin that has a page of its own opens it. */
const Row = ({ to, children }: { to: string | null; children: ComponentChildren }) => (to ? <a class="row" href={"#/" + to}>{children}</a> : <div class="row">{children}</div>);

function Shown({ d }: { d: any }) {
  const [asking, setAsking] = useState(false), k = d.known, f = k.futures, missing = k.missing ?? {}, s = d.spot;
  const read = async () => { const { code } = await native.refreshAccount(); changed(); if (code) throw new EngineError(code); };
  useEffect(() => {
    if (Date.now() / 1000 - (k.tried ?? 0) > OLD || (k.ts && k.coins === undefined)) native.refreshAccount().then(changed, () => {});      // a problem is shown above the values
  }, []);
  const usable = d.size_eur > 0 ? Math.floor(d.size_eur * 100) / 100 : null;
  const seen = (x: number | null) => x === null || Math.abs(x) >= 0.005;      // less than that would read 0.00
  const listed = (s?.coins ?? []).filter((c: any) => seen(c.value)), tiny = (s?.coins.length ?? 0) - listed.length;
  // The futures account is kept in dollars, so its figures stand below in small print, to compare with Coinbase.
  const both = (x: number, signed = false) => (inEuro() && f?.currency !== "EUR" ? <>{money(x, 2, signed)}<small>{plain(x, 2, signed)} {f?.currency ?? "USD"}</small></> : plain(x, 2, signed) + " " + (f?.currency ?? "USD"));
  const cash = (currency: string, x: number) => { const own = `${plain(x)} ${currency}`; return currency.startsWith("EUR") || !inEuro() ? own : <>{money(x)}<small>{own}</small></>; };
  const each = (c: any) => (c.currency.startsWith("EUR") ? euroPrice(c.price) : price(c.price));
  const hidden = (...parts: ("cash" | "prices" | "spot" | "futures")[]) => parts.filter((x) => missing[x])
    .map((x) => <Notice key={x} kind="warn" title={t(`${x}_hidden` as Key)} text={problem(new EngineError(missing[x]))} />);
  return <>
    <div class="chips"><Chip>{t("real")}</Chip><Chip kind="good">{t("view_only")}</Chip></div>
    {k.problem && <Notice kind="bad" title={problem(new EngineError(k.problem))} />}
    {!k.ts ? !k.problem && <p>{t("account_empty")}</p> : <>
      <Section title={t("account_money")}>
        <Facts>
          <Fact name={t("account_all")} note={missing.cash || missing.futures ? t("account_total_part") : s && !s.whole ? t("spot_total_part") : undefined} strong>{eur(d.total_eur)}</Fact>
          <Fact name={t("account_total")} note={t("account_total_note")}>{eur(d.equity_eur)}</Fact>
        </Facts>
        {usable && Math.abs(usable - (d.setting_eur ?? 0)) > 0.01 * usable && <div class="buttons"><Button onClick={() => set("equity_eur", usable)}>{t("account_use", { x: eur(usable) })}</Button></div>}
        {!usable && listed.length > 0 && <><p class="quiet">{t("account_size_coins")}</p><div class="buttons"><Button onClick={() => go("settings")}>{t("open_settings")}</Button></div></>}
      </Section>
      <Section title={t("spot")}>
        {s && <Facts>
          <Fact name={t("spot_total")} note={s.whole ? undefined : t("spot_total_part")} strong>{eur(s.total)}</Fact>
          {k.cash.filter(([, x]: [string, number]) => seen(x)).map(([currency, x]: [string, number]) => <Fact key={currency} name={`${t("account_cash")}, ${currency}`}>{cash(currency, x)}</Fact>)}
        </Facts>}
        {hidden("cash", "prices", "spot")}
        {s && (!listed.length ? <p class="quiet">{t("coins_none")}</p> : <ul class="rows">{listed.map((c: any) => <li key={c.coin}><Row to={d.pairs.includes(c.coin) ? "spot/" + c.coin : null}>
          <span><b>{c.coin}</b><small>{c.price === null ? t("coin_unpriced", { n: amount(c.amount) }) : t("coin_line", { n: amount(c.amount), price: each(c) })}</small>{d.stops[c.coin] && <small>{t("stops_at", { price: price(d.stops[c.coin].price) })}</small>}<Ends of={d.ends[c.coin]} /></span>
          <span>{eur(c.value)}</span></Row></li>)}</ul>)}
        {d.bare.length > 0 && <Notice title={t("stops_bare", { n: d.bare.length })} text={t("stops_bare_text")}><Button onClick={() => go("stops")}>{t("stops_choose")}</Button></Notice>}
        {!d.bare.length && Object.keys(d.stops).length > 0 && <div class="buttons"><Button onClick={() => go("stops")}>{t("stops")}</Button></div>}
        {s && <p class="quiet">{tiny > 0 && t("coins_tiny", { n: tiny }) + " "}{t("coins_note")}</p>}
      </Section>
      <Section title={t("futures_account")}>
        {f && <Facts>
          <Fact name={t("futures_cash")}>{both(f.cash)}</Fact>
          {(f.margin > 0 || k.positions?.length > 0) && <>
            <Fact name={t("futures_open")}>{both(f.open_result, true)}</Fact>
            <Fact name={t("futures_margin")}>{both(f.margin)}</Fact>
            <Fact name={t("futures_buffer")} note={t("futures_buffer_note")}>{both(f.buffer)}</Fact>
          </>}
        </Facts>}
        {!f && !missing.futures && <p class="quiet">{t("futures_none")}</p>}
        {hidden("futures")}
      </Section>
      <Section title={t("account_positions")}>
        {missing.positions ? <Notice kind="warn" title={t("positions_hidden")} text={problem(new EngineError(missing.positions))} />
          : !k.positions?.length ? <p class="quiet">{t("positions_none")}</p>
          : <ul class="rows">{k.positions.map((p: any) => <li key={p.product}><Row to={p.coin ? "coin/" + p.coin : null}>
              <span><b>{p.coin ?? p.product}</b> <Side d={p.direction} /><small>{t("position_line", { n: plain(p.contracts, 0), entry: price(p.entry), price: price(p.price) })}</small><At x={[p.entry, p.price]} /></span>
              <span>{both(p.result, true)}</span></Row></li>)}</ul>}
      </Section>
      <Section title={t("account_trades")}>
        <p>{t("account_trades_text", { n: d.from_coinbase })}</p>
        {missing.trades && <Notice kind="warn" title={t("trades_hidden")} text={problem(new EngineError(missing.trades))} />}
        {k.older_hidden && !missing.trades && <Notice kind="warn" title={t("trades_older")} />}
        {k.cut?.length > 0 && <Notice kind="warn" title={t("trades_cut", { coins: k.cut.join(", ") })} />}
        {k.unused > 0 && <p class="quiet">{t("trades_unused", { n: k.unused })}</p>}
        <div class="buttons"><Button onClick={() => go("journal")}>{t("journal")}</Button><Button onClick={() => go("performance")}>{t("performance")}</Button></div>
      </Section>
    </>}
    <p class="quiet">{k.ts ? t("account_read", { time: moment(k.ts) }) + " " : ""}{t("key_safe")}</p>
    <div class="buttons"><Button kind="main" onClick={() => attempt(read, "account_updated")}>{t("account_now")}</Button><Button onClick={() => setAsking(true)}>{t("account_off")}</Button></div>
    {asking && <Confirm danger text={t("account_off_question")} yes={t("account_off")} onNo={() => setAsking(false)}
      onYes={async () => { await attempt(() => native.disconnectAccount(), "account_is_off"); setAsking(false); changed(); }} />}
  </>;
}
