/** What each spike alert, and each burst of trading, would have brought. A record of alerts, never a test and never a reason to change a rule. */
import { badge, Change } from "../board/parts";
import { moment, percent, plain } from "../format";
import { code, t } from "../i18n";
import { Choice, Fact, Facts, Loaded, Notice, Section, useView } from "../ui";

const signed = (x: number | null) => (x === null ? "–" : <Change x={x} />);

export function Scorecard({ of }: { of: "spikes" | "bursts" }) {
  const view = useView<any>("scorecard", { of }), volume = of === "bursts";
  return <>
    <div class="halves"><Choice label={t("scorecard")} value={of} onChange={(v) => location.replace("#/scorecard/" + v)} options={[["spikes", t("spikes")], ["bursts", t("bursts")]]} /></div>
    <Loaded of={view} key={of}>{(d) => <>
      <Notice kind="warn" title={t("score_title")} text={t("score_text")} />
      {volume && <p class="quiet">{t("volume_score")}</p>}
      {!volume ? <Total of={d.hour} few={d.few} name={t("score_hour")} /> : <><Total of={d.rising.hour} few={d.few} name={t("volume_hour_up")} /><Total of={d.falling.hour} few={d.few} name={t("volume_hour_down")} /></>}
      {!volume ? <Total of={d.day} few={d.few} name={t("score_day")} note={t("score_day_note")} /> : <><Total of={d.rising.day} few={d.few} name={t("volume_day_up")} /><Total of={d.falling.day} few={d.few} name={t("volume_day_down")} /></>}
      {d.no_price > 0 && <p class="quiet">{t("score_missing", { n: d.no_price })}</p>}
      <Section title={t("score_alerts")}>
        {!d.rows.length ? <p class="quiet">{t(volume ? "volume_none" : "spike_none")}</p> : <ul class="rows">{d.rows.map((r: any) => (
          <li key={r.id}><a class="row coin-row" href={`#/spot/${r.coin}?${volume ? "volume" : "spike"}=${r.id}`}>
            <i class="round" style={badge(r.coin)} aria-hidden="true">{r.coin.slice(0, 5)}</i>
            <span><b>{r.coin}</b><small>{moment(r.ts)}, {volume ? t("volume_line", { x: plain(r.times, 0), change: percent(r.rise, 1, true) }) : t("score_rise", { x: percent(r.rise, 1) })}</small>{r.why && <small>{code("score_", r.why)}</small>}</span>
            <span class="two">{r.hour !== null && <small>{t("score_1h")} <Change x={r.hour} /></small>}{r.day !== null && <small>{t("score_1d")} <Change x={r.day} /></small>}</span>
          </a></li>))}</ul>}
      </Section>
      <p class="quiet">{t("score_rules", { fee: percent(d.fee.share, 2) })}</p>
    </>}</Loaded>
  </>;
}

function Total({ of, few, name, note }: { of: any; few: number; name: string; note?: string }) {
  return <Section title={name} aside={<span class="quiet">{t("score_n", { n: of.n })}</span>}><div class="card">
    {!of.n ? <p>{t("score_nothing")}</p> : <>
      <Facts>
        <Fact strong name={t("score_mean")}>{signed(of.mean)}</Fact>
        <Fact name={t("score_middle")} note={t("score_middle_note")}>{signed(of.middle)}</Fact>
        <Fact name={t("score_gained")}>{t("score_of", { x: of.gained, n: of.n })}</Fact>
        <Fact name={t("score_worst")}>{signed(of.worst)}</Fact>
      </Facts>
      {of.n < few && <p class="quiet">{t("score_few", { n: few })}</p>}
    </>}
    {note && <p class="quiet">{note}</p>}
  </div></Section>;
}
