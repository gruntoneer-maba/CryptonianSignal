/** Before the owner buys a coin: all costs, whether it can be sold again, what has already happened, and the loss at the stop. */
import { useEffect, useRef, useState } from "preact/hooks";
import { Change, Panel } from "../board/parts";
import { EngineError, native } from "../engine";
import { clock, compact, inEuro, money, percent, price, toUsd, typed, unit, upTo } from "../format";
import { code, problem, t, type Key } from "../i18n";
import { Button, changed, Choice, Fact, Facts, Field, Loaded, Notice, useView } from "../ui";
import { At } from "./Price";
import { endsText } from "./Spot";
import { useUrge } from "./Urges";

const OLD = 60;            // seconds after which the order book is read again
const typing = { amount: "100", stop: "0.05" };      // still there after a look at another screen

export function Check({ coin }: { coin: string }) {
  const [amount, setAmount] = useState(typing.amount), [stop, setStop] = useState(typing.stop), [error, setError] = useState<string | null>(null), busy = useRef(false);
  const n = typed(amount), view = useView<any>("buy_check", { coin, usd: toUsd(n || 100), stop: Number(stop) }), d = view.data;
  const read = async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      const { code } = await native.checkCoin({ coin });
      setError(code ? problem(new EngineError(code)) : null);
      if (!code) changed();
    } catch (e) { setError(problem(e)); } finally { busy.current = false; }
  };
  useEffect(() => { void read(); }, []);
  return <>
    <div class="form">
      <Field label={t("check_amount", { unit: unit() })} inputMode="decimal" value={amount} onInput={(v) => { typing.amount = v; setAmount(v); }} error={n ? undefined : t(inEuro() ? "bad_euros" : "err_BAD_AMOUNT")} />
      <Choice label={t("check_stop")} value={stop} onChange={(v) => { typing.stop = v; setStop(v); }} options={["0.05", "0.1", "0.2"].map((x) => [x, "−" + percent(Number(x), 0)])} />
    </div>
    {error && <Notice kind="bad" title={error}><Button onClick={read}>{t("retry")}</Button></Notice>}
    <Loaded of={view}>{() => (!d.seen ? !error && <p class="waiting" role="status">{t("check_reading")}</p> : n ? <Answer d={d} read={read} /> : null)}</Loaded>
  </>;
}

function Answer({ d, read }: { d: any; read: () => Promise<void> }) {
  const urge = useUrge(d.coin), x = d.past, old = Date.now() / 1000 - d.seen > 5 * OLD, pair = !d.sold_in?.length || d.sold_in.includes("USD") ? "USD" : d.sold_in.includes("USDC") ? "USDC" : d.sold_in[0];
  const words = (k: string) => t(("check_" + k) as Key, { usd: money(d.usd, 0), near: money(d.near, 0), most: upTo(d.most), day: percent(x.day, 1, true), week: percent(x.week, 1, true), usual: percent(x.usual, 1), stop: percent(d.stop, 0) });
  return <>
    {old && <Notice title={t("check_old", { time: clock(d.seen) })}><Button onClick={read}>{t("check_again")}</Button></Notice>}
    {d.bad.map((k: string) => <Notice key={k} kind="bad" title={k === "ENDS" ? endsText(d.ends) : k === "HALT" ? code("block_", d.halt) : words(k)} text={k === "ENDS" ? t("ends_text") : undefined} />)}
    {d.warn.map((k: string) => <Notice key={k} kind="warn" title={words(k)} />)}
    <Notice title={t(d.bad.length === 1 && d.bad[0] === "OVER_LIMIT" ? "check_less" : d.bad.length ? "check_stop_here" : d.warn.length ? "check_think" : "check_nothing")} text={t("check_no_promise")} />

    <Panel title={t("check_costs")}><Facts>
      <Fact name={t("check_fees")} note={t(d.fee.own ? "fee_own" : "fee_assumed", { x: percent(d.fee.share, 2) })}>{money(d.fees)}</Fact>
      <Fact name={t("check_book")} note={t("check_spread", { x: percent(d.spread, 2) })}>{d.book === null ? t("check_too_big") : money(d.book)}</Fact>
      <Fact name={t("check_cost")} strong>{money(d.cost)}</Fact>
      <Fact name={t("spot_even")} strong>{percent(d.even, 1, true)}</Fact>
    </Facts></Panel>

    <Panel title={t("check_selling")}><Facts>
      <Fact name={t("check_ease")}>{t(("ease_" + d.ease) as Key)}</Fact>
      <Fact name={t("check_near", { x: percent(d.near_share, 0) })} note={t("check_near_note")}>{d.near_whole ? "" : t("check_over") + " "}{money(d.near, 0)}</Fact>
      <Fact name={t("volume")}>{compact(x.day_usd)}</Fact>
    </Facts></Panel>

    <Panel title={t("check_past")}><Facts>
      <Fact name={t("price")} note={clock(d.seen)}>{price(d.price)}<At x={[d.price]} /></Fact>
      <Fact name={t("change_day")}><Change x={x.day} /></Fact>
      <Fact name={t("check_week")}><Change x={x.week} /></Fact>
      <Fact name={t("check_month")}><Change x={x.month} /></Fact>
      <Fact name={t("check_low")}><Change x={d.price / x.low - 1} /></Fact>
      <Fact name={t("check_high")}><Change x={d.price / x.high - 1} /></Fact>
      <Fact name={t("check_usual")} note={t("check_usual_note")}>{percent(x.usual, 1)}</Fact>
    </Facts></Panel>

    <Panel title={t("check_loss")}><Facts>
      <Fact name={t("stop")}>{price(d.stop_price)}<At x={[d.stop_price]} /></Fact>
      <Fact name={t("loss_if_stopped")} note={t("check_loss_note")} strong>{money(-d.lost)}</Fact>
      <Fact name={t("check_jump", { x: percent(d.jump, 0) })} note={t("check_jump_note")}>{money(-d.jump_lost)}</Fact>
      <Fact name={t("spot_most")} note={t(d.budget ? "spot_most_note" : "spot_no_budget")}>{upTo(d.most)}</Fact>
    </Facts></Panel>

    {urge.panel}
    <div class="buttons">
      {urge.button}
      <Button onClick={read}>{t("check_again")}</Button>
      <a class="button" href={"#/spot/" + d.coin}>{t("check_page")}</a>
      {d.sold_in?.length !== 0 && <Button onClick={() => native.browse({ url: `https://www.coinbase.com/advanced-trade/spot/${d.coin}-${pair}` })}>{t("open_coinbase")}</Button>}
    </div>
    <p class="quiet">{t("check_note")}</p>
  </>;
}
