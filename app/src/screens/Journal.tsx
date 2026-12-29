import { useState } from "preact/hooks";
import { ask } from "../engine";
import { amount, eur, moment, money as amountOf, plain, price, typed } from "../format";
import { code, t, type Key } from "../i18n";
import { useMe } from "../me";
import { At, MoneyField, useDollars } from "./Price";
import { attempt, back, Button, changed, Chip, Choice, Confirm, Fact, Facts, Field, go, Loaded, Notice, Select, Sheet, Side, useView } from "../ui";

const MOODS = ["none", "calm", "fomo", "unsure", "revenge", "bored"];
export const moods = () => MOODS.map((m) => [m, t(("mood_" + m) as Key)] as [string, string]);
const given = (x: string | null) => typed(x ?? "");
export const mood = (m: string) => (m === "none" ? null : m);

export function Journal() {
  const view = useView<any>("journal");
  return (
    <Loaded of={view}>{(d) => <>
      {d.read_only ? <p class="quiet">{t("made_up_journal")}</p> : <div class="buttons"><Button kind="main" onClick={() => go("trade")}>{t("add_trade")}</Button><Button onClick={() => go("spot")}>{t("bought")}</Button><Button onClick={() => go("account")}>{t("account")}</Button></div>}
      <ul class="rows"><li><a class="row" href="#/urges"><span><b>{t("urges")}</b><small>{t("urge_line")}</small></span><span aria-hidden="true">›</span></a></li></ul>
      {!d.rows.length ? <Notice title={t("journal_empty")} text={t("journal_empty_text")} /> : (
        <ul class="rows">{d.rows.map((e: any, i: number) => (
          <li key={e.id ?? i}><a class="row" href={"#/entry/" + (e.id ?? i)}>
            <span><b>{e.coin}</b> {e.market === "spot" ? <Chip>{t("spot")}</Chip> : <Side d={e.direction} />}<small>{t(e.kind === "skipped" ? "skipped" : e.money)}, {moment(e.created ?? e.opened)}{e.coinbase ? ", " + t("from_coinbase") : ""}{e.flags?.length ? ", " + e.flags.map((f: string) => code("flag_", f)).join(", ") : ""}</small></span>
            <span>{e.kind === "skipped" ? "" : e.closed ? eur(e.result_eur, true) : t("risk_open_one")}</span>
          </a></li>
        ))}</ul>
      )}
    </>}</Loaded>
  );
}

/** One journal entry, with what can still be done to it. */
export function Entry({ id }: { id: string }) {
  const view = useView<any>("journal");
  const [open, setOpen] = useState<"" | "close" | "stop" | "note" | "delete">("");
  const done = () => { setOpen(""); changed(); };
  return (
    <Loaded of={view}>{(d) => {
      const e = d.rows.find((x: any, i: number) => String(x.id ?? i) === id);
      if (!e) return <p>{t("journal_empty")}</p>;
      const taken = e.kind === "taken", running = taken && !e.closed, spot = e.market === "spot", rate = e.closed ? e.eurusd : undefined;      // what a trade brought does not change with the rate afterwards
      return <>
        <div class="chips">{spot ? <Chip>{t("spot")}</Chip> : <Side d={e.direction} />}<Chip>{t(taken ? e.money : "skipped")}</Chip>{e.coinbase && <Chip>{t("from_coinbase")}</Chip>}{(e.flags ?? []).map((f: string) => <Chip key={f} kind="warn">{code("flag_", f)}</Chip>)}</div>
        <Facts>
          <Fact name={t("coin")}>{e.coin}</Fact>
          {e.signal && <Fact name={t("signal")}>{code("name_", String(e.signal).split(":")[0]!)}</Fact>}
          {taken && <>
            {e.closed && <Fact name={t("result")} strong>{eur(e.result_eur, true)}</Fact>}
            {spot ? <Fact name={t("bought_for")}>{amountOf(e.contracts * e.entry, 2, false, rate)}<small>{amount(e.contracts)} {e.coin}</small></Fact> : <Fact name={t("contracts")}>{plain(e.contracts, 0)}</Fact>}
            {spot && <Fact name={t("spike_exit")}>{code("rule_", e.exit_rule)}</Fact>}
            <Fact name={t("entry")}>{price(e.entry, rate)}<At x={[e.entry]} /></Fact>
            <Fact name={t("stop")} note={running && e.stop === null ? t("stop_missing") : undefined}>{e.stop === null ? t("not_set") : <>{price(e.stop, rate)}<At x={[e.stop]} /></>}</Fact>
            {e.closed && <><Fact name={t("exit")}>{price(e.exit, rate)}<At x={[e.exit]} /></Fact><Fact name={t("fees_both")}>{amountOf(e.fees, 2, false, rate)}</Fact>{!spot && <Fact name={t("funding_paid")} note={e.funding_source ? t(e.funding_source === "recorded" ? "funding_estimated" : "funding_unknown") : undefined}>{amountOf(e.funding, 2, false, rate)}</Fact>}</>}
            <Fact name={t("opened_at", { time: "" }).trim()}>{moment(e.opened)}</Fact>
            {e.closed && <Fact name={t("closed_at", { time: "" }).trim()}>{moment(e.closed)}</Fact>}
          </>}
          <Fact name={t("emotion")}>{code("mood_", e.emotion ?? "none")}</Fact>
          {e.broke && <Fact name={t("broke")}>{e.broke}</Fact>}
          {e.note && <Fact name={t("note")}>{e.note}</Fact>}
        </Facts>
        {!d.read_only && <div class="buttons">
          {running && !e.coinbase && <Button kind="main" onClick={() => setOpen("close")}>{t("close_trade")}</Button>}
          {running && <Button kind={e.stop === null ? "main" : "second"} onClick={() => setOpen("stop")}>{t(e.stop === null ? "set_stop" : "move_stop")}</Button>}
          <Button onClick={() => setOpen("note")}>{t("add_note")}</Button>
          <Button kind="danger" onClick={() => setOpen("delete")}>{t("delete")}</Button>
        </div>}
        {open === "close" && <CloseTrade e={e} onDone={done} onCancel={() => setOpen("")} />}
        {open === "stop" && <MoveStop e={e} onDone={done} onCancel={() => setOpen("")} />}
        {open === "note" && <Remember e={e} onDone={done} onCancel={() => setOpen("")} />}
        {open === "delete" && <Confirm danger text={t("delete_question")} yes={t("delete")} onNo={() => setOpen("")}
          onYes={async () => { if (await attempt(() => ask("journal_delete", { id: e.id }))) { back(); changed(); } }} />}
      </>;
    }}</Loaded>
  );
}

type Done = { e: any; onDone: () => void; onCancel: () => void };
function CloseTrade({ e, onDone, onCancel }: Done) {
  const usual = e.market === "spot" ? "eur" : "usd", exit = useDollars(null, usual), fees = useDollars(null, usual), funding = useDollars(0, usual), [feel, setFeel] = useState(e.emotion ?? "none"), [broke, setBroke] = useState(e.broke ?? "");
  const save = async () => {
    if (await attempt(() => ask("journal_close", { id: e.id, exit: exit.usd, fees: fees.usd, funding: funding.usd, emotion: mood(feel), broke: broke.trim() || null }), "saved")) onDone();
  };
  return (
    <Sheet title={t("close_trade")} onClose={onCancel}>
      <div class="form">
        <MoneyField label={t("exit")} of={exit} />
        <MoneyField label={t("fees_both")} of={fees} />
        {e.market !== "spot" && <MoneyField minus label={t("funding_paid")} note={t("funding_help")} of={funding} />}
        <Select label={t("emotion")} value={feel} onChange={setFeel} options={moods()} />
        <Field label={t("broke")} value={broke} onInput={setBroke} maxLength={200} />
        <div class="buttons"><Button kind="main" onClick={save}>{t("save")}</Button><Button onClick={onCancel}>{t("cancel")}</Button></div>
      </div>
    </Sheet>
  );
}

function MoveStop({ e, onDone, onCancel }: Done) {
  const stop = useDollars(null, e.market === "spot" ? "eur" : "usd"), value = stop.usd, wider = value !== null && e.stop !== null && (value - e.stop) * e.direction < 0;
  const save = async () => { if (await attempt(() => ask("journal_stop", { id: e.id, stop: value }), "saved")) onDone(); };
  return (
    <Sheet title={t(e.stop === null ? "set_stop" : "move_stop")} onClose={onCancel}>
      <div class="form">
        <MoneyField label={t("stop_price")} of={stop} note={e.stop === null ? t("set_stop_note") : `${t("stop")}: ${price(e.stop)}`} />
        {wider && <Notice kind="bad" title={t("widen_warning")} />}
        <div class="buttons"><Button kind={wider ? "danger" : "main"} disabled={value === null} onClick={save}>{t(wider ? "widen_anyway" : "save")}</Button><Button onClick={onCancel}>{t("cancel")}</Button></div>
      </div>
    </Sheet>
  );
}

/** What only the owner knows. It can be added at any time, also to a trade that Coinbase reported. */
function Remember({ e, onDone, onCancel }: Done) {
  const [feel, setFeel] = useState(e.emotion ?? "none"), [note, setNote] = useState(e.note ?? ""), [broke, setBroke] = useState(e.broke ?? "");
  const save = async () => { if (await attempt(() => ask("journal_note", { id: e.id, emotion: mood(feel), note: note.trim() || null, broke: broke.trim() || null }), "saved")) onDone(); };
  return (
    <Sheet title={t("add_note")} onClose={onCancel}>
      <div class="form">
        <Select label={t("emotion")} value={feel} onChange={setFeel} options={moods()} />
        <Field label={t("note")} value={note} onInput={setNote} maxLength={500} />
        {e.kind === "taken" && <Field label={t("broke")} value={broke} onInput={setBroke} maxLength={200} />}
        <div class="buttons"><Button kind="main" onClick={save}>{t("save")}</Button><Button onClick={onCancel}>{t("cancel")}</Button></div>
      </div>
    </Sheet>
  );
}

/** A trade taken or a signal skipped. A signal fills in what it knows. */
export function Trade({ from }: { from: URLSearchParams }) {
  const { values, coins } = useMe();
  const signal = from.get("signal");
  const [kind, setKind] = useState<"taken" | "skipped">(from.get("kind") === "skipped" ? "skipped" : "taken"), [money, setMoney] = useState<"paper" | "real">("paper");
  const [coin, setCoin] = useState(from.get("coin") ?? values.coins[0] ?? "BTC"), [side, setSide] = useState<"1" | "-1">(from.get("direction") === "-1" ? "-1" : "1");
  const [n, setN] = useState(from.get("contracts") ?? ""), entry = useDollars(given(from.get("entry")), "usd"), stop = useDollars(given(from.get("stop")), "usd");
  const [feel, setFeel] = useState("none"), [note, setNote] = useState(""), [broke, setBroke] = useState("");
  const save = async () => {
    const base = { kind, signal, coin, direction: Number(side), emotion: mood(feel), note: note.trim() || null, broke: broke.trim() || null };
    const entryOf = kind === "skipped" ? base : { ...base, money, contracts: typed(n), entry: entry.usd, stop: stop.usd };
    if (await attempt(() => ask("journal_add", { entry: entryOf }), "saved")) { location.replace("#/journal"); changed(); }
  };
  return (
    <div class="form">
      <Choice label={t("journal")} value={kind} onChange={setKind} options={[["taken", t("taken")], ["skipped", t("skipped")]]} />
      {kind === "taken" && <Choice label={t("money")} value={money} onChange={setMoney} options={[["paper", t("paper")], ["real", t("real")]]} />}
      <div class="pair">
        <Select label={t("coin")} value={coin} onChange={setCoin} options={coins.map((c) => [c, c])} />
        <Choice label={t("direction")} value={side} onChange={setSide} options={[["1", t("long")], ["-1", t("short")]]} />
      </div>
      {kind === "taken" && <>
        <Field label={t("contracts")} inputMode="numeric" value={n} onInput={setN} />
        <div class="pair">
          <MoneyField label={t("entry")} of={entry} />
          <MoneyField label={t("stop_price")} of={stop} />
        </div>
      </>}
      <Select label={t("emotion")} value={feel} onChange={setFeel} options={moods()} />
      <Field label={t("note")} value={note} onInput={setNote} maxLength={500} />
      {kind === "taken" && <Field label={t("broke")} value={broke} onInput={setBroke} maxLength={200} />}
      {kind === "taken" && !signal && <Notice kind="warn" title={t("no_signal_warning")} />}
      <div class="buttons"><Button kind="main" onClick={save}>{t("save")}</Button><Button onClick={back}>{t("cancel")}</Button></div>
    </div>
  );
}
