/** What every watched coin traded in the last five minutes, beside its own usual five minutes. Information, never a signal. */
import { useEffect, useRef, useState } from "preact/hooks";
import { badge, Change } from "../board/parts";
import { EngineError, native } from "../engine";
import { clock, compact, inText, moment, percent, plain } from "../format";
import { problem, t } from "../i18n";
import { useMe } from "../me";
import { Button, changed, Choice, Loaded, Notice, Section, Switch } from "../ui";
import { set } from "./Settings";
import { Ends, Live, useWatch } from "./Spot";

const OLD = 180;           // seconds after the five minutes, when the list no longer says "now"
const REST = 10;           // this many of the other coins are shown at first

export function Bursts() {
  const view = useWatch("bursts"), { values } = useMe();
  const [reading, setReading] = useState(false), [error, setError] = useState<string | null>(null), [all, setAll] = useState(false), busy = useRef(false);
  const read = async () => {
    if (busy.current) return;
    busy.current = true;
    setReading(true);
    try {
      const { code } = await native.readVolumes();
      setError(code ? problem(new EngineError(code)) : null);
      changed();
    } catch (e) { setError(problem(e)); } finally { busy.current = false; setReading(false); }
  };
  useEffect(() => { void read(); }, []);
  const change = async (key: string, value: unknown) => { if (await set(key, value)) await native.watch(); };
  return (
    <Loaded of={view}>{(d) => {
      const unusual = d.rows.filter((r: any) => r.unusual), rest = d.rows.filter((r: any) => !r.unusual);
      return <>
        <Notice kind="warn" title={t("spike_warning")} text={t("volume_warning")} />
        <div class="buttons"><Button kind="main" disabled={reading} onClick={read}>{t(reading ? "volume_reading" : "volume_again")}</Button></div>
        {reading && <p class="quiet" role="status">{t("volume_waits", { n: d.watched })}</p>}
        {error && <Notice kind="bad" title={error} />}
        {d.ts && <>
          {d.now - d.ts > OLD && !reading && <Notice title={t("volume_old", { time: moment(d.ts) })} />}
          <Section title={t("volume_unusual")} aside={<span class="quiet">{clock(d.ts - 300)} – {clock(d.ts)}</span>}>
            <p class="quiet">{t("volume_unusual_text", { x: d.from_times, usd: inText(`{usd:${d.least_usd}}`) })}</p>
            {unusual.length ? <Rows of={unusual} /> : <p>{t("volume_calm")}</p>}
            {d.missed > 0 && <p class="quiet">{t("volume_missed", { n: d.missed })}</p>}
          </Section>
          {rest.length > 0 && <Section title={t("volume_rest")} aside={<span class="quiet">{rest.length}</span>}>
            <Rows of={all ? rest : rest.slice(0, REST)} />
            {!all && rest.length > REST && <div class="buttons"><Button onClick={() => setAll(true)}>{t("volume_all", { n: rest.length })}</Button></div>}
          </Section>}
        </>}

        <Section title={t("volume_alerts")}><div class="card">
          <Switch label={t("volume_tell")} note={t("volume_tell_text")} on={d.on} onChange={(on) => change("volume_alerts", on)} />
          <Choice label={t("volume_from")} value={String(values.volume_times)} onChange={(v) => change("volume_times", Number(v))} options={d.times.map((x: number) => [String(x), x + "×"])} />
          <Live d={d} />
        </div></Section>

        <Section title={t("spike_seen")}>
          {!d.seen.length ? <p class="quiet">{t(d.live ? "volume_none" : "volume_none_off")}</p> : <ul class="rows">{d.seen.map((s: any) => (
            <li key={s.id}><a class="row coin-row" href={`#/spot/${s.coin}?volume=${s.id}`}>
              <i class="round" style={badge(s.coin)} aria-hidden="true">{s.coin.slice(0, 5)}</i>
              <span><b>{s.coin}</b><small>{moment(s.ts)}, {t("volume_in", { usd: compact(s.usd) })}</small></span><span>{plain(s.times, 0)}×<small><Change x={s.change} digits={1} /></small></span>
            </a></li>))}</ul>}
          <ul class="rows"><li><a class="row" href="#/scorecard/bursts"><span><b>{t("scorecard")}</b><small>{t("score_what")}</small></span><span aria-hidden="true">›</span></a></li></ul>
        </Section>
        <p class="quiet">{t("volume_rule", { day: inText(`{usd:${d.least_day_usd}}`) })}</p>
      </>;
    }}</Loaded>
  );
}

const Rows = ({ of }: { of: any[] }) => (
  <ul class="rows">{of.map((r) => (
    <li key={r.coin}><a class="row coin-row" href={"#/spot/" + r.coin}>
      <i class="round" style={badge(r.coin)} aria-hidden="true">{r.coin.slice(0, 5)}</i>
      <span><b>{r.coin}</b><small>{t("volume_in", { usd: compact(r.usd) })}</small><Ends of={r.ends} /></span>
      <span>{plain(r.times, r.times < 10 ? 1 : 0)}×<small>{r.change === null ? percent(null) : <Change x={r.change} digits={1} />}</small></span>
    </a></li>
  ))}</ul>
);
