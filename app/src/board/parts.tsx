/** The panels of the first screen. Every figure in them comes from the engine. */
import type { ComponentChildren } from "preact";
import { averages, useWidth } from "../charts";
import { bare, inEuro, percent, price } from "../format";
import { code, t } from "../i18n";
import { Opens } from "../opens";

/** With `to`, a tap anywhere on the panel opens that screen. Links and charts inside it keep working. */
export function Panel({ title, aside, children, kind = "", to }: { title: string; aside?: ComponentChildren; children: ComponentChildren; kind?: string; to?: string | undefined }) {
  return <section class={"panel " + kind + (to ? " opens" : "")}><header><h2>{to ? <Opens to={to}>{title}</Opens> : title}</h2>{aside && <span class="aside">{aside}</span>}</header>{children}</section>;
}

const HUES: Record<string, number> = { BTC: 32, ETH: 228, SOL: 272, XRP: 205, ZEC: 44, DOGE: 48, LTC: 215, LINK: 224, AVAX: 356, SUI: 200, HYPE: 164, BNB: 46, NEAR: 150, AAVE: 288, ENA: 240, ADA: 220 };
/** A colour of its own for each coin. Not the coin's logo. */
export function badge(coin: string) {
  const hue = HUES[coin] ?? [...coin].reduce((a, c) => a * 31 + c.charCodeAt(0), 7) % 360;
  return { background: `hsl(${hue} 50% 26%)`, borderColor: `hsl(${hue} 75% 62%)` };
}

export function Trail({ points, up }: { points: number[]; up: boolean }) {
  if (points.length < 2) return null;
  const low = Math.min(...points), high = Math.max(...points);
  const line = points.map((v, i) => `${((i / (points.length - 1)) * 56).toFixed(1)},${(17 - ((v - low) / (high - low || 1)) * 14).toFixed(1)}`).join(" ");
  return <svg class={"trail " + (up ? "up" : "down")} viewBox="0 0 56 20" width="56" height="20" aria-hidden="true"><polyline points={line} /></svg>;
}

export const Change = ({ x, digits = 1 }: { x: number | null; digits?: number }) => <span class={x === null ? "" : x >= 0 ? "up-text" : "down-text"}>{percent(x, digits, true)}</span>;

/** Prices passing by. It stands still under a finger, and when motion is off it can be swiped. The whole strip leads to the market. */
export function Ticker({ rows }: { rows: any[] }) {
  if (!rows.length) return null;
  const items = (copy: string) => rows.map((r) => <span key={copy + r.coin} class="tick"><i style={badge(r.coin)} /><b>{r.coin}</b> {price(r.price)} <Change x={r.change} /><Trail points={r.trail} up={(r.change ?? 0) >= 0} /></span>);
  return <a class="ticker" href="#/market" aria-label={t("ticker_label", { n: rows.length })}><span class="tape" aria-hidden="true" style={{ animationDuration: rows.length * 5 + "s" }}><span>{items("a")}</span><span class="again">{items("b")}</span></span></a>;
}

/** A small candle chart with volume, two averages and the last price. */
export function Mini({ coin, candles, row, call }: { coin: string; candles: number[][]; row: any; call?: any }) {
  const { ref, width } = useWidth(130), height = 150, right = 56, base = height - 4, floor = height - 30;
  const w = Math.max(4.5, (width - right) / candles.length), bars = candles.slice(-Math.max(8, Math.floor((width - right) / w + 1e-6))), from = candles.length - bars.length;
  const entry = call && call.action !== "EXIT" ? call.price as number : null;
  let low = Math.min(...bars.map((b) => b[3]!)), high = Math.max(...bars.map((b) => b[2]!));
  if (entry !== null) { low = Math.min(low, entry); high = Math.max(high, entry); }
  const y = (v: number) => 8 + ((high - v) / (high - low || 1)) * (floor - 14), x = (i: number) => i * w + w / 2, most = Math.max(1e-9, ...bars.map((b) => b[5] ?? 0));
  const closes = candles.map((b) => b[4]!), last = closes.at(-1) ?? 0, up = (row?.change ?? 0) >= 0;
  const line = (n: number) => averages(closes, n).slice(from).map((v, i) => (v === null ? "" : `${x(i).toFixed(1)},${y(v).toFixed(1)}`)).filter(Boolean).join(" ");
  const label = t("mini_label", { coin });
  return (
    <a class="panel mini" href={"#/coin/" + coin} aria-label={label}>
      <header><h2><i class="dotbadge" style={badge(coin)} />{coin}<small>-PERP</small></h2>{call && <span class={"side " + (call.direction > 0 ? "long" : call.direction < 0 ? "short" : "")}>{call.action === "EXIT" ? t("exit_short") : t(call.direction > 0 ? "long" : "short")}</span>}</header>
      <p class="quote"><b>{price(row?.price ?? null)}</b> <Change x={row?.change ?? null} /></p>
      <div ref={ref}>{bars.length < 2 ? <p class="quiet">{t("regime_unknown")}</p> : (
        <svg width={width} height={height} role="img" aria-label={label + ", " + t(inEuro() ? "price_chart" : "price_chart_usd")}>
          {bars.map((b, i) => { const rise = b[4]! >= b[1]!, top = y(Math.max(b[1]!, b[4]!)), v = ((b[5] ?? 0) / most) * 22; return (
            <g key={b[0]} class={"candle " + (rise ? "up" : "down")}><line x1={x(i)} x2={x(i)} y1={y(b[2]!)} y2={y(b[3]!)} /><rect x={x(i) - 1.5} width="3" y={top} height={Math.max(1, y(Math.min(b[1]!, b[4]!)) - top)} />
              <rect class="volume" x={x(i) - 1.5} width="3" y={base - v} height={v} /></g>); })}
          <polyline class="line slow" points={line(30)} /><polyline class="line fast" points={line(10)} />
          {entry !== null && <><line class="reference" x1="0" x2={width - right} y1={y(entry)} y2={y(entry)} /><text x="2" y={y(entry) - 4}>{t("entry")}</text></>}
          <text x={width - right + 4} y="14">{bare(high)}</text><text x={width - right + 4} y={floor}>{bare(low)}</text>
          <g class={"last " + (up ? "up" : "down")}><rect x={width - right + 1} width={right - 1} y={Math.min(floor - 24, Math.max(18, y(last) - 8))} height="16" rx="2" /><text x={width - right + 4} y={Math.min(floor - 24, Math.max(18, y(last) - 8)) + 12}>{bare(last)}</text></g>
        </svg>)}</div>
      <footer>{code("regime_", row?.regime ?? "unknown")}</footer>
    </a>
  );
}

/** How far each idea has come. A wire runs through a gate only when that gate has been passed. */
export function Circuit({ rows }: { rows: { name: string; status: string; steps: string[] }[] }) {
  const gates = ["gate_written", "gate_recorded", "gate_tested", "gate_paper"] as const;
  return (
    <div class="scroll"><table class="circuit"><thead><tr><th><span class="unseen">{t("strategies")}</span></th>{gates.map((g) => <th key={g}>{t(g)}</th>)}</tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.name}><th>{code("name_", r.name)}</th>
          {r.steps.length ? r.steps.map((s, i) => <td key={i} class={s + (r.status === "PAUSED" ? " paused" : "")}><i /><span class="unseen">{t(s === "done" ? "step_done" : s === "now" ? "step_now" : "step_later")}</span></td>)
            : <td colSpan={gates.length} class="note">{code("status_", r.status)}</td>}
        </tr>
      ))}</tbody></table></div>
  );
}

/** One bar for each coin: above the line longs pay, below it shorts pay. */
export function Funding({ rows }: { rows: any[] }) {
  const all = rows.filter((r) => r.funding !== null).sort((a, b) => a.funding - b.funding);
  if (!all.length) return <p class="quiet">{t("data_none")}</p>;
  const most = Math.max(1e-12, ...all.map((r) => Math.abs(r.funding))), w = 200 / all.length, first = all[0]!, last = all.at(-1)!;
  const longs = all.filter((r) => r.funding > 0).length, shorts = all.filter((r) => r.funding < 0).length;
  return <>
    <svg class="funding" viewBox="0 0 200 84" role="img" aria-label={t("funding_bars", { longs, shorts })}>
      <line x1="0" x2="200" y1="42" y2="42" />
      {all.map((r, i) => { const v = (Math.abs(r.funding) / most) * 38; return <rect key={r.coin} class={r.funding >= 0 ? "above" : "below"} x={i * w + w * 0.15} width={Math.min(w * 0.7, 14)} y={r.funding >= 0 ? 42 - v : 42} height={Math.max(1, v)} />; })}
    </svg>
    <p class="caption">{t("funding_bars", { longs, shorts })}</p>
    <p class="caption">{first.coin} {percent(first.funding, 4, true)}{all.length > 1 && <> … {last.coin} {percent(last.funding, 4, true)}</>}</p>
  </>;
}

export function States({ rows }: { rows: any[] }) {
  return <dl class="states">{(["trending", "ranging", "stressed", "unknown"] as const).map((k) => {
    const n = rows.filter((r) => r.regime === k).length;
    return k === "unknown" && !n ? null : <div key={k} class={k}><dt>{code("regime_", k)}</dt><dd>{n}</dd><i style={{ width: `${(n / (rows.length || 1)) * 100}%` }} /></div>;
  })}</dl>;
}

export function Meter({ share }: { share: number | null }) {
  const n = Math.min(1, Math.max(0, share ?? 0));
  return <div class={"meter" + (n > 0.999 ? " full" : "")} aria-hidden="true"><i style={{ width: n * 100 + "%" }} /></div>;
}
