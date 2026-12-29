/** Charts drawn by hand in SVG. Green and red differ in brightness too, so candles can be read without seeing colour. */
import { useLayoutEffect, useRef, useState } from "preact/hooks";
import { bare, clock, day, inEuro, moment, toEuro, toUsd } from "./format";
import { t } from "./i18n";

type Point = [number, number];
export interface Series { name: string; colour: string; points: Point[] }
export interface Level { name: string; at: number; colour?: string; band?: [number, number] }

const TOP = 10, BOTTOM = 24, RIGHT = 62;

export function useWidth(least = 240) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(340);
  useLayoutEffect(() => {
    const o = new ResizeObserver(([e]) => { if (e) setWidth(Math.max(least, Math.round(e.contentRect.width))); });
    if (ref.current) o.observe(ref.current);
    return () => o.disconnect();
  }, [least]);
  return { ref, width };
}

export function ticks(low: number, high: number, count = 4): number[] {
  if (!(high > low)) return [low];
  const raw = (high - low) / count, power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((x) => x * power).find((x) => x >= raw)!;
  const out: number[] = [];
  for (let i = Math.ceil(low / step); i * step <= high + step * 1e-9; i++) out.push(i * step);
  return out;
}

/** Moving average of the last n values, and nothing until there are n. */
export function averages(values: number[], n: number): (number | null)[] {
  let sum = 0;
  return values.map((v, i) => { sum += v - (i >= n ? values[i - n]! : 0); return i < n - 1 ? null : sum / n; });
}

/** Keep labels apart without changing their order. */
export function spread(at: number[], gap: number, low: number, high: number): number[] {
  const order = at.map((y, i) => ({ y, i })).sort((a, b) => a.y - b.y);
  order.forEach((o, k) => { o.y = Math.max(o.y, k ? order[k - 1]!.y + gap : low); });
  for (let k = order.length - 1, limit = high; k >= 0; k--) { order[k]!.y = Math.min(order[k]!.y, limit); limit = order[k]!.y - gap; }
  const out: number[] = [];
  order.forEach((o) => { out[o.i] = o.y; });
  return out;
}

const timeLabel = (ts: number, span: number) => (span > 3 * 86_400 ? day(ts) : clock(ts));

function TimeAxis({ from, to, x, height }: { from: number; to: number; x: (ts: number) => number; height: number }) {
  const n = 3, at = Array.from({ length: n }, (_, i) => from + ((to - from) * (i + 0.5)) / n);
  return <g class="axis">{at.map((ts) => <text key={ts} x={x(ts)} y={height - 6} text-anchor="middle">{timeLabel(ts, to - from)}</text>)}</g>;
}

/** Dollar prices, drawn in euros at today's rate. */
export function Candles({ candles, levels = [] }: { candles: number[][]; levels?: Level[] }) {
  const { ref, width } = useWidth(), height = 260, label = t(inEuro() ? "price_chart" : "price_chart_usd"), format = bare;
  const [at, setAt] = useState<number | null>(null);
  const bars = candles.slice(-Math.floor((width - RIGHT) / 6));
  if (bars.length < 2) return <p class="quiet">{t("regime_unknown")}</p>;
  let low = Math.min(...bars.map((b) => b[3]!)), high = Math.max(...bars.map((b) => b[2]!));
  const reach = (high - low) * 1.2;             // a level far away is named in the text, not squeezed into the picture
  const seen = levels.filter((l) => l.at > low - reach && l.at < high + reach);
  for (const l of seen) { low = Math.min(low, l.at, ...(l.band ?? [])); high = Math.max(high, l.at, ...(l.band ?? [])); }
  const pad = (high - low) * 0.04; low -= pad; high += pad;
  const plot = width - RIGHT, w = plot / bars.length, most = Math.max(1e-9, ...bars.map((b) => b[5] ?? 0));
  const y = (p: number) => TOP + ((high - p) / (high - low)) * (height - TOP - BOTTOM);
  const from = bars[0]![0]!, to = bars.at(-1)![0]!, x = (ts: number) => ((ts - from) / (to - from || 1)) * (plot - w) + w / 2;
  const tags = spread(seen.map((l) => y(l.at)), 26, TOP + 8, height - BOTTOM - 14);
  const chosen = at === null ? null : bars[at];
  const point = (e: PointerEvent) => {
    const box = (e.currentTarget as Element).getBoundingClientRect();
    setAt(Math.max(0, Math.min(bars.length - 1, Math.floor(((e.clientX - box.left) / box.width) * width / w))));
  };
  return (
    <div class="chart" ref={ref}>
      <svg width={width} height={height} role="img" aria-label={label} onPointerDown={point} onPointerMove={point} onPointerLeave={() => setAt(null)}>
        {ticks(toEuro(low), toEuro(high)).map(toUsd).map((p) => <g key={p} class="axis"><line x1="0" x2={plot} y1={y(p)} y2={y(p)} />{!seen.length && <text x={plot + 6} y={y(p) + 4}>{format(p)}</text>}</g>)}
        {seen.map((l) => l.band && <rect key={"b" + l.name} class="band" x="0" width={plot} y={y(l.band[1])} height={Math.max(2, y(l.band[0]) - y(l.band[1]))} style={{ fill: l.colour }} />)}
        {bars.map((b, i) => {
          const [ts, o, h, lo, c] = b as [number, number, number, number, number], mid = i * w + w / 2, up = c >= o, t1 = y(Math.max(o, c));
          return <g key={ts} class={"candle " + (up ? "up" : "down")}><line x1={mid} x2={mid} y1={y(h)} y2={y(lo)} />{b[5] !== undefined && <rect class="volume" x={mid - Math.min(w * 0.35, 4)} width={Math.min(w * 0.7, 8)} y={height - BOTTOM - (b[5] / most) * 34} height={(b[5] / most) * 34} />}
            <rect x={mid - Math.min(w * 0.35, 4)} width={Math.min(w * 0.7, 8)} y={t1} height={Math.max(1, y(Math.min(o, c)) - t1)} /></g>;
        })}
        {seen.map((l, i) => (
          <g key={l.name} class="level"><line x1="0" x2={plot} y1={y(l.at)} y2={y(l.at)} style={{ stroke: l.colour }} />
            <path d={`M${plot} ${y(l.at)}L${plot + 5} ${tags[i]}`} style={{ stroke: l.colour }} />
            <text x={plot + 7} y={tags[i]! - 1}>{l.name}</text><text class="value" x={plot + 7} y={tags[i]! + 11}>{format(l.at)}</text></g>
        ))}
        {at !== null && <line class="cross" x1={at * w + w / 2} x2={at * w + w / 2} y1={TOP} y2={height - BOTTOM} />}
        <TimeAxis from={from} to={to} x={x} height={height} />
      </svg>
      <p class="readout" aria-live="off">{chosen ? `${moment(chosen[0]!)}: ${format(chosen[1]!)} / ${format(chosen[2]!)} / ${format(chosen[3]!)} / ${format(chosen[4]!)}` : label}</p>
    </div>
  );
}

/** The space between the best level so far and the line: every fall from a peak. */
function below(points: Point[], x: (t: number) => number, y: (v: number) => number): string {
  let best = -Infinity, before = 0;
  const top = points.map((p) => { before = best; best = Math.max(best, p[1]); return `${before > -Infinity && best > before ? `L${x(p[0]).toFixed(1)} ${y(before).toFixed(1)}` : ""}L${x(p[0]).toFixed(1)} ${y(best).toFixed(1)}`; }).join("");
  return "M" + top.slice(1) + points.slice().reverse().map((p) => `L${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("") + "Z";
}

export function Lines({ series, format, label, zero, height = 170, falls }: { series: Series[]; format: (x: number) => string; label: string; zero?: string; height?: number; falls?: boolean }) {
  const { ref, width } = useWidth();
  const [at, setAt] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const drawn = series.filter((s) => s.points.length > 1);
  if (!drawn.length) return null;
  const all = drawn.flatMap((s) => s.points), plot = width - RIGHT;
  const from = Math.min(...all.map((p) => p[0])), to = Math.max(...all.map((p) => p[0]));
  let low = Math.min(...all.map((p) => p[1]), ...(zero ? [0] : [])), high = Math.max(...all.map((p) => p[1]), ...(zero ? [0] : []));
  const pad = (high - low || Math.abs(high) || 1) * 0.08; low -= pad; high += pad;
  const x = (ts: number) => ((ts - from) / (to - from || 1)) * plot;
  const y = (v: number) => TOP + ((high - v) / (high - low)) * (height - TOP - BOTTOM);
  const nearest = (s: Series, ts: number) => s.points.reduce((a, b) => (Math.abs(b[0] - ts) < Math.abs(a[0] - ts) ? b : a));
  const point = (e: PointerEvent) => {
    const box = (e.currentTarget as Element).getBoundingClientRect();
    setAt(from + Math.max(0, Math.min(1, ((e.clientX - box.left) / box.width) * width / plot)) * (to - from));
  };
  const rows = Array.from({ length: 8 }, (_, i) => from + ((to - from) * i) / 7);
  return (
    <div class="chart" ref={ref}>
      {drawn.length > 1 && <ul class="legend">{drawn.map((s) => <li key={s.name}><i style={{ background: s.colour }} />{s.name}{at !== null && <b>{format(nearest(s, at)[1])}</b>}</li>)}</ul>}
      <svg width={width} height={height} role="img" aria-label={label} onPointerDown={point} onPointerMove={point} onPointerLeave={() => setAt(null)}>
        {ticks(low, high, 3).map((v) => <g key={v} class="axis"><line x1="0" x2={plot} y1={y(v)} y2={y(v)} /><text x={plot + 6} y={y(v) + 4}>{format(v)}</text></g>)}
        {drawn.length === 1 && <path class="area" style={{ fill: drawn[0]!.colour }} d={`M${x(drawn[0]!.points[0]![0])} ${y(low)}${drawn[0]!.points.map((p) => `L${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("")}L${plot} ${y(low)}Z`} />}
        {falls && <path class="falls" d={below(drawn[0]!.points, x, y)} />}
        {zero && <line class="reference" x1="0" x2={plot} y1={y(0)} y2={y(0)} />}
        {drawn.map((s) => <polyline key={s.name} class="line" style={{ stroke: s.colour }} points={s.points.map((p) => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(" ")} />)}
        {at !== null && <><line class="cross" x1={x(at)} x2={x(at)} y1={TOP} y2={height - BOTTOM} />
          {drawn.map((s) => { const p = nearest(s, at); return <circle key={s.name} class="dot" cx={x(p[0])} cy={y(p[1])} r="4.5" style={{ fill: s.colour }} />; })}</>}
        <TimeAxis from={from} to={to} x={x} height={height} />
      </svg>
      <p class="readout">{at === null && zero && <svg width="22" height="10" aria-hidden="true"><line class="reference" x1="0" x2="18" y1="6" y2="6" /></svg>}{at === null ? (zero ?? label) : moment(at) + (drawn.length === 1 ? ": " + format(nearest(drawn[0]!, at)[1]) : "")}</p>
      <button type="button" class="link" aria-expanded={table} onClick={() => setTable(!table)}>{t(table ? "hide_table" : "show_table")}</button>
      {table && <div class="scroll"><table><thead><tr><th>{t("time")}</th>{drawn.map((s) => <th key={s.name}>{s.name}</th>)}</tr></thead>
        <tbody>{rows.map((ts) => <tr key={ts}><td>{moment(ts)}</td>{drawn.map((s) => <td key={s.name}>{format(nearest(s, ts)[1])}</td>)}</tr>)}</tbody></table></div>}
    </div>
  );
}
