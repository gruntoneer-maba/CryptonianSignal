/** Stop alerts for the coins in the owner's Coinbase account. The app tells, it can't sell. */
import { useState } from "preact/hooks";
import { badge } from "../board/parts";
import { ask, native } from "../engine";
import { eur, moment, percent, price } from "../format";
import { t } from "../i18n";
import { attempt, Button, changed, Choice, Fact, Facts, go, Loaded, Notice, say, Section, Sheet, useView } from "../ui";
import { At, MoneyField, useDollars } from "./Price";
import { Ends } from "./Spot";

const cut = (of: number, share: number) => Number((of * (1 - share)).toPrecision(4));

async function put(coin: string, at: number | null): Promise<boolean> {
  let waits: number | null = null;
  const ok = await attempt(async () => { waits = (await ask("stop_set", { coin, price: at })).waits_until; }, "saved");
  if (waits) say(t("stop_waits", { time: moment(waits) }));
  return ok;
}

export function Stops() {
  const view = useView<any>("stops"), [open, setOpen] = useState<string | null>(null), [share, setShare] = useState("0.1");
  return (
    <Loaded of={view}>{(d) => {
      const rows = d.rows as any[], bare = rows.filter((r) => r.bare && r.price), chosen = rows.find((r) => r.coin === open);
      const all = async () => { for (const r of bare) if (!(await put(r.coin, cut(r.price, Number(share))))) break; await native.watch(); changed(); };
      return <>
        <Notice kind="warn" title={t("stops_title")} text={t("stops_text")} />
        {!d.account && <Notice title={t("stops_no_account")}><Button onClick={() => go("account")}>{t("account")}</Button></Notice>}
        {d.account && !rows.length && <p>{t("stops_none")}</p>}
        {bare.length > 0 && <div class="card">
          <p>{t("stops_bare", { n: bare.length })}</p>
          <Choice label={t("stops_all_at")} value={share} onChange={setShare} options={d.shares.map((x: number) => [String(x), "−" + percent(x, 0)])} />
          <div class="buttons"><Button kind="main" onClick={all}>{t("stops_all")}</Button></div>
          <p class="quiet">{t("stops_which")}</p>
        </div>}
        {rows.length > 0 && <Section title={t("stops_coins")}><ul class="rows">{rows.map((r) => (
          <li key={r.coin}><button type="button" class="row coin-row" onClick={() => setOpen(r.coin)} disabled={!r.price && !r.stop}>
            <i class="round" style={badge(r.coin)} aria-hidden="true">{r.coin.slice(0, 5)}</i>
            <span><b>{r.coin}</b><State r={r} /><Ends of={r.ends} /></span>
            <span>{eur(r.value)}{r.price && <small>{price(r.price)}</small>}</span>
          </button></li>
        ))}</ul></Section>}
        <p class="quiet">{t(d.live ? "stops_live" : "stops_rounds")}</p>
        {chosen && <Edit key={chosen.coin} r={chosen} shares={d.shares} onClose={() => setOpen(null)} />}
      </>;
    }}</Loaded>
  );
}

function State({ r }: { r: any }) {
  const s = r.stop;
  if (!r.price && !s) return <small>{t("stops_no_price")}</small>;
  if (!s) return <small>{t("stops_off")}</small>;
  return <>
    <small class={s.hit ? "down-text" : undefined}>{s.hit ? t("stops_hit", { price: price(s.price), time: moment(s.hit) }) : t("stops_at", { price: price(s.price) })}</small>
    {s.wait && <small>{s.wait.price === null ? t("stops_ends", { time: moment(s.wait.at) }) : t("stops_moves", { price: price(s.wait.price), time: moment(s.wait.at) })}</small>}
    {!r.owned && <small>{t("stops_gone")}</small>}
  </>;
}

function Edit({ r, shares, onClose }: { r: any; shares: number[]; onClose: () => void }) {
  const field = useDollars(r.stop ? r.stop.price : null, "eur"), at = field.usd, under = at !== null && at > 0 && r.price && at < r.price;
  const save = async (x: number | null) => { if (await put(r.coin, x)) { await native.watch(); onClose(); changed(); } };
  return (
    <Sheet title={t("stops_edit", { coin: r.coin })} onClose={onClose}>
      <div class="form">
        {r.price && <>
          <p>{t("stops_price", { price: price(r.price) })} <At x={[r.price]} /></p>
          <div class="buttons">{shares.map((x) => <Button key={x} onClick={() => field.set(cut(r.price, x))}>{"−" + percent(x, 0)}</Button>)}</div>
          <MoneyField label={t("stops_field")} of={field} error={field.text && !under ? t("err_STOP_NOT_BELOW") : null} />
          {under && <Facts>
            <Fact name={t("stops_below")}>{percent(1 - at / r.price, 1)}</Fact>
            {r.value && <Fact name={t("stops_loss")} note={t("stops_loss_note")}>{eur(-r.value * (1 - at / r.price), true)}</Fact>}
          </Facts>}
        </>}
        <p class="quiet">{t("stops_rule")} {t("stops_drift")}</p>
        <div class="buttons">
          {r.price && <Button kind="main" disabled={!under} onClick={() => save(at)}>{t("save")}</Button>}
          {r.stop && <Button onClick={() => save(null)}>{t("stops_remove")}</Button>}
          <Button onClick={onClose}>{t("cancel")}</Button>
        </div>
      </div>
    </Sheet>
  );
}
