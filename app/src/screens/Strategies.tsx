import { ask } from "../engine";
import { moment } from "../format";
import { code, t } from "../i18n";
import { useMe } from "../me";
import { attempt, changed, Chip, Loaded, Switch, useView } from "../ui";
import { Past } from "./Signal";

export function Strategies() {
  const view = useView<any>("strategies"), { values } = useMe();
  const wait = values.pending.strategies_off;
  const flip = (name: string, on: boolean) => attempt(async () => {
    const from: string[] = wait?.value ?? values.strategies_off;
    await ask("change", { key: "strategies_off", value: on ? from.filter((x) => x !== name) : [...from, name] });
    changed();
  });
  return (
    <Loaded of={view}>{(d) => <>
      <p>{t(d.label === "MADE_UP" ? "made_up_text" : "strategies_intro")}</p>
      {d.rows.map((r: any) => (
        <article key={r.name} class="card">
          <header><h2>{code("name_", r.name)}</h2><Chip kind={r.status === "PAPER" ? "good" : r.status === "PAUSED" ? "warn" : "plain"}>{code("status_", r.status)}</Chip></header>
          <p>{code("idea_", r.name)}</p>
          <p class="quiet">{t("loser_label")}: {code("loser_", r.name)}{r.settings_tried > 0 && " " + t("settings_tried", { n: r.settings_tried }) + "."}</p>
          {(r.status === "PAPER" || r.status === "PAUSED") && <>
            <p>{t("paper_progress", { days: r.paper_days, needed: d.paper_needs.days, trades: r.paper.trades, wanted: d.paper_needs.signals })}</p>
            <div class="columns"><Past name="backtest" h={r.past} /><Past name="paper_trading" h={r.paper} /></div>
            <Switch label={t("follow")} on={r.on} onChange={(on) => flip(r.name, on)}
              note={wait && !r.on && !wait.value.includes(r.name) ? t("waits_until", { value: t("on").toLowerCase(), time: moment(wait.at) }) : undefined} />
          </>}
        </article>
      ))}
    </>}</Loaded>
  );
}
