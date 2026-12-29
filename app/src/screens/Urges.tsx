/** "I'm tempted to buy": one tap instead of a purchase, and later what the purchase would have brought. */
import { useState } from "preact/hooks";
import { badge, Change, Panel } from "../board/parts";
import { ask } from "../engine";
import { clock, eur, moment, percent, plain, price } from "../format";
import { code, t, type Key } from "../i18n";
import { attempt, Button, changed, Choice, Fact, Facts, Loaded, Notice, Section, Select, Sheet, useView } from "../ui";
import { mood, moods } from "./Journal";
import { At } from "./Price";

type Span = "hour" | "day" | "week";
const SPANS: Span[] = ["hour", "day", "week"];

const Mood = ({ of, onChange }: { of: any; onChange: (u: any) => void }) => (
  <Select label={t("emotion")} value={of.mood ?? "none"} options={moods()} onChange={async (m) => { await attempt(async () => onChange(await ask("urge_feel", { id: of.id, mood: mood(m) })), "saved"); changed(); }} />
);

/** The button, and what appears below it after a tap. */
export function useUrge(coin: string) {
  const [noted, setNoted] = useState<any>(null);
  const tap = () => attempt(async () => { setNoted(await ask("urge", { coin })); });
  const undo = async () => { if (await attempt(() => ask("urge_delete", { id: noted.id }), "urge_undone")) setNoted(null); };
  return {
    button: <Button onClick={tap} disabled={!!noted}>{t("urge_button")}</Button>,
    panel: noted && <Panel title={t("urge_noted")} aside={clock(noted.ts)}>
      <p role="status">{t(noted.why ? (("urge_" + noted.why) as Key) : noted.again ? "urge_again" : "urge_later")}</p>
      <Mood of={noted} onChange={(u) => setNoted({ ...noted, ...u })} />
      <div class="buttons"><a class="button" href="#/urges">{t("urges")}</a>{!noted.again && <Button onClick={undo}>{t("urge_undo")}</Button>}</div>
    </Panel>,
  };
}

export function Urges() {
  const view = useView<any>("urges"), [span, setSpan] = useState<Span>("day"), [open, setOpen] = useState<number | null>(null);
  return (
    <Loaded of={view}>{(d) => {
      const x = d.totals[span], chosen = d.rows.find((r: any) => r.id === open), stake = eur(d.stake).replace(/[.,]00/, ""), out = d.n - x.n;
      return <>
        <p class="quiet">{t("urge_what")}</p>
        {!d.n ? <Notice title={t("urge_none")} text={t("urge_none_text")} /> : <>
          <Choice label={t("urge_after")} value={span} onChange={setSpan} options={SPANS.map((s) => [s, t(("urge_" + s) as Key)])} />
          <Section title={t("urge_total")} aside={<span class="quiet">{t("urge_n", { n: x.n })}</span>}><div class="card">
            {!x.n ? <p>{t("score_nothing")}</p> : <>
              <Facts>
                <Fact strong name={t("urge_sum", { x: stake })} note={t(x.sum_eur < 0 ? "urge_saved" : "urge_cost")}><span class={x.sum_eur < 0 ? "down-text" : "up-text"}>{eur(x.sum_eur, true)}</span></Fact>
                <Fact name={t("score_mean")}><Change x={x.mean} /></Fact>
                <Fact name={t("score_gained")}>{t("score_of", { x: x.gained, n: x.n })}</Fact>
                <Fact name={t("urge_best")}><Change x={x.best} /></Fact>
                <Fact name={t("score_worst")}><Change x={x.worst} /></Fact>
              </Facts>
              {x.n < d.few && <p class="quiet">{t("urge_few", { n: d.few })}</p>}
            </>}
            {out > 0 && <p class="quiet">{t("urge_out", { n: out })}</p>}
          </div></Section>
          <Section title={t("urge_list")}>
            <ul class="rows">{d.rows.map((r: any) => (
              <li key={r.id}><button type="button" class="row coin-row" onClick={() => setOpen(r.id)}>
                <i class="round" style={badge(r.coin)} aria-hidden="true">{r.coin.slice(0, 5)}</i>
                <span><b>{r.coin}</b><small>{moment(r.ts)}{r.mood ? ", " + code("mood_", r.mood) : ""}</small>{r.why && (r.why !== "WAITS" || r[span] === null) && <small>{code("urge_", r.why)}</small>}</span>
                <span>{r[span] === null ? "–" : <Change x={r[span]} />}</span>
              </button></li>))}</ul>
          </Section>
          <p class="quiet">{t("urge_rules", { fee: percent(d.fee.share, 2), n: plain(d.few, 0) })}</p>
        </>}
        {chosen && <Sheet title={chosen.coin + ", " + moment(chosen.ts)} onClose={() => setOpen(null)}><div class="form">
          <Facts>
            <Fact name={t("urge_price")}>{price(chosen.price)}<At x={[chosen.price]} /></Fact>
            {SPANS.map((s) => <Fact key={s} name={t(("urge_" + s) as Key)}>{chosen[s] === null ? "–" : <Change x={chosen[s]} />}</Fact>)}
          </Facts>
          {chosen.why && <p class="quiet">{code("urge_", chosen.why)}</p>}
          <Mood of={chosen} onChange={() => {}} />
          <div class="buttons"><a class="button" href={"#/spot/" + chosen.coin}>{t("urge_open")}</a>
            <Button kind="danger" onClick={async () => { if (await attempt(() => ask("urge_delete", { id: chosen.id }), "urge_undone")) { setOpen(null); changed(); } }}>{t("delete")}</Button></div>
        </div></Sheet>}
      </>;
    }}</Loaded>
  );
}
