/** Find any coin that has a page: the futures, and every coin that trades in dollars on Coinbase, watched or not. */
import { useState } from "preact/hooks";
import { badge, Change } from "../board/parts";
import { compact, moment, price } from "../format";
import { t } from "../i18n";
import { Button, Choice, Field, Loaded, Notice, useView } from "../ui";
import { findCoins, type Found } from "./plain";
import { Ends } from "./Spot";

const PAGE = 50;
type Where = "all" | "futures" | "spot";
const kept = { query: "", where: "all" as Where, sort: "traded" as "traded" | "name", shown: PAGE };      // still there after a look at a coin

/** With `check`, a coin leads to the page that is read before buying it. */
export function Search({ from, check }: { from: string | null; check?: boolean }) {
  const view = useView<any>("search"), [, redraw] = useState(0);
  if (history.state?.searched !== true) {        // opened from a tab, not reached again with "back"
    Object.assign(kept, { query: "", where: from === "spot" || from === "futures" ? from : "all", shown: PAGE });
    history.replaceState({ ...history.state, searched: true }, "");
  }
  const set = (x: Partial<typeof kept>) => { Object.assign(kept, { shown: PAGE }, x); redraw((n) => n + 1); };
  return <>
    {check && <p>{t("check_choose")}</p>}
    <Field label={t("coin_search")} note={t("coin_search_note")} type="search" value={kept.query} onInput={(query) => set({ query })} />
    {!check && <div class="halves"><Choice label={t("coin_where")} value={kept.where} onChange={(where) => set({ where })} options={[["all", t("coin_all")], ["futures", t("futures")], ["spot", t("spot")]]} /></div>}
    <div class="halves"><Choice label={t("coin_sort")} value={kept.sort} onChange={(sort) => set({ sort })} options={[["traded", t("sort_traded")], ["name", t("sort_name")]]} /></div>
    <Loaded of={view}>{(d) => {
      const rows = findCoins(d.rows as Found[], kept.query, kept.where, kept.sort);
      return <>
        {!d.ts && kept.where !== "futures" && <Notice title={t("coin_waiting")} text={t("coin_waiting_text")} />}
        <p class="quiet" role="status">{rows.length ? t("coin_found", { n: rows.length }) : t("coin_none")}</p>
        {rows.length > 0 && <ul class="rows">{rows.slice(0, kept.shown).map((r) => (
          <li key={r.coin}><a class="row coin-row" href={(check ? "#/check/" : r.spot && kept.where !== "futures" ? "#/spot/" : "#/coin/") + r.coin}>
            <i class="round" style={badge(r.coin)} aria-hidden="true">{r.coin.slice(0, 5)}</i>
            <span><b>{r.coin}</b><small>{r.name}{r.name && ". "}{[r.futures && t("futures"), r.spot && t("spot")].filter(Boolean).join(", ")}</small>
              {r.spot && <small>{t(r.watched ? "coin_traded" : "coin_thin", { usd: compact(r.day_usd) })}</small>}<Ends of={r.ends} /></span>
            <span>{price(r.price)}<small>{r.change !== null && <Change x={r.change} />}</small></span>
          </a></li>
        ))}</ul>}
        {rows.length > kept.shown && <div class="buttons"><Button onClick={() => set({ shown: kept.shown + 4 * PAGE })}>{t("coin_more", { n: rows.length - kept.shown })}</Button></div>}
        <p class="quiet">{t("coin_text")}{d.ts && <> {t("updated", { time: moment(d.ts) })}.</>}</p>
      </>;
    }}</Loaded>
  </>;
}
