/**
 * The picture in the middle of the first screen. Three things in it are data: the 48 spokes (hourly BTC moves), the needle
 * (signals you may follow) and the coins (their last 24 hours). The threads between them are decoration, and the manual says so.
 */
import { useEffect, useRef } from "preact/hooks";
import { percent } from "../format";
import { code, t } from "../i18n";
import { useWidth } from "../charts";
import { badge } from "./parts";

export interface Place { w: number; h: number; wave: [number, number, number]; dial: [number, number, number]; orbit: [number, number, number] }

/** Side by side on a wide screen, on a diagonal on a phone, so that the coins stay large enough to tap. */
export function place(w: number): Place {
  if (w >= 520) {
    const h = Math.min(w * 0.44, 380), r = h * 0.36;
    return { w, h, wave: [w * 0.22, h * 0.5, r * 0.82], dial: [w * 0.475, h * 0.5, 26], orbit: [w - r - h * 0.17, h * 0.5, r] };
  }
  const s = w / 392;
  return { w, h: 440 * s, wave: [100 * s, 108 * s, 66 * s], dial: [162 * s, 190 * s, 23 * s], orbit: [266 * s, 306 * s, 97 * s] };
}

/** Which way the needle points: 1 is long, -1 is short, 0 is stand aside. */
export function lean(directions: number[]): number {
  return directions.length ? directions.reduce((a, b) => a + b, 0) / directions.length : 0;
}

const TURN = Math.PI * 2;
const at = ([x, y, r]: [number, number, number], angle: number, k = 1): [number, number] => [x + Math.cos(angle) * r * k, y + Math.sin(angle) * r * k];

type Paint = Record<"long" | "short" | "third" | "warn" | "soft" | "rule" | "card", string>;
function paint(): Paint {
  const css = getComputedStyle(document.documentElement), out = {} as Paint;
  for (const k of ["long", "short", "third", "warn", "soft", "rule", "card"] as const) out[k] = css.getPropertyValue("--" + k).trim();
  return out;
}

function draw(c: CanvasRenderingContext2D, p: Place, hours: [number, number][], needle: number, ink: Paint, s: number) {
  c.clearRect(0, 0, p.w, p.h);
  c.lineCap = "round";
  const most = Math.max(1e-9, ...hours.map((h) => Math.abs(h[1]))), n = Math.max(hours.length, 1);
  const size = (angle: number) => {               // how far the ring bulges here: the size of the move, smoothed over its neighbours
    const x = (((angle + Math.PI / 2) / TURN) * n % n + n) % n, i = Math.floor(x), f = x - i;
    const m = (k: number) => Math.abs(hours[(k + n) % n]?.[1] ?? 0) / most;
    const near = (k: number) => (m(k - 2) + 2 * m(k - 1) + 3 * m(k) + 2 * m(k + 1) + m(k + 2)) / 9;
    return near(i) * (1 - f) + near(i + 1) * f;
  };

  // Threads from the ring through the dial to the orbit.
  const a = Math.atan2(p.dial[1] - p.wave[1], p.dial[0] - p.wave[0]), b = Math.atan2(p.dial[1] - p.orbit[1], p.dial[0] - p.orbit[0]);
  const threads = (from: [number, number, number], angle: number, colour: string, phase: number) => {
    const edge = c.createLinearGradient(...at(from, angle, 0.6), p.dial[0], p.dial[1]);
    edge.addColorStop(0, "transparent"); edge.addColorStop(0.35, colour); edge.addColorStop(1, ink.warn);
    c.strokeStyle = edge; c.lineWidth = 0.8; c.globalAlpha = 0.6;
    for (let i = -8; i <= 8; i++) {
      const [x0, y0] = at(from, angle + i * 0.085, 0.86), [x1, y1] = at(p.dial, angle + Math.PI + i * 0.09, 0.96), bend = Math.sin(s * 0.5 + i * 0.9 + phase) * 9;
      c.beginPath(); c.moveTo(x0, y0);
      c.quadraticCurveTo((x0 + x1) / 2 - Math.sin(angle) * bend, (y0 + y1) / 2 + Math.cos(angle) * bend, x1, y1); c.stroke();
    }
  };
  threads(p.wave, a, ink.long, 0);
  threads(p.orbit, b, ink.third, 2);

  // The wave ring.
  const [wx, wy, wr] = p.wave;
  c.lineWidth = 0.6;
  for (let k = 0; k < 30; k++) {
    const depth = k / 29;
    c.beginPath();
    for (let i = 0; i <= 96; i++) {
      const angle = (i / 96) * TURN;
      const r = wr * (0.5 + 0.38 * depth + 0.16 * size(angle) * depth + 0.035 * Math.sin(angle * 3 + s * 0.35 + k * 0.24) + 0.025 * Math.sin(angle * 7 - s * 0.22 + k * 0.5));
      const x = wx + Math.cos(angle) * r, y = wy + Math.sin(angle) * r;
      if (i) c.lineTo(x, y); else c.moveTo(x, y);
    }
    c.strokeStyle = k % 5 === 4 ? ink.long : ink.soft; c.globalAlpha = k % 5 === 4 ? 0.75 : 0.36;
    c.stroke();
  }
  c.lineWidth = Math.max(1.5, wr / 32);
  hours.forEach(([, move], i) => {                 // oldest at the top, then clockwise
    const angle = (i / n) * TURN - Math.PI / 2, [x0, y0] = at(p.wave, angle, 1.1), [x1, y1] = at(p.wave, angle, 1.13 + 0.36 * (Math.abs(move) / most));
    c.strokeStyle = move >= 0 ? ink.long : ink.short; c.globalAlpha = 0.45 + 0.55 * (i / n);
    c.beginPath(); c.moveTo(x0, y0); c.lineTo(x1, y1); c.stroke();
  });

  // The orbit. The threads inside it join points on the circle and turn slowly.
  c.lineWidth = 0.6; c.strokeStyle = ink.third; c.globalAlpha = 0.42;
  for (let i = 0; i < 84; i++) {
    const angle = (i / 84) * TURN;
    c.beginPath(); c.moveTo(...at(p.orbit, angle + s * 0.02, 0.8)); c.lineTo(...at(p.orbit, angle * 3 + s * 0.05, 0.8)); c.stroke();
  }
  c.lineWidth = 1; c.strokeStyle = ink.rule; c.globalAlpha = 1;
  c.beginPath(); c.arc(...p.orbit, 0, TURN); c.stroke();
  for (const [[x, y, r], colour, k] of [[p.wave, ink.long, 0.42], [p.orbit, ink.third, 0.3]] as [Place["wave"], string, number][]) {
    c.fillStyle = ink.card; c.strokeStyle = colour; c.lineWidth = 1.5; c.globalAlpha = 1;
    c.beginPath(); c.arc(x, y, r * k, 0, TURN); c.fill(); c.stroke();
  }

  // The dial. The needle never trembles: it moves only when there is a signal.
  const [dx, dy, dr] = p.dial, tilt = needle * 1.25;
  c.fillStyle = ink.card; c.strokeStyle = needle > 0 ? ink.long : needle < 0 ? ink.short : ink.warn; c.lineWidth = 2;
  c.beginPath(); c.arc(dx, dy, dr, 0, TURN); c.fill(); c.stroke();
  c.lineWidth = 0.7; c.globalAlpha = 0.45;
  c.beginPath(); c.ellipse(dx, dy, dr, dr * 0.35, 0, 0, TURN); c.ellipse(dx, dy, dr * 0.35, dr, 0, 0, TURN); c.stroke();
  c.globalAlpha = 1; c.lineWidth = 2.5;
  c.beginPath(); c.moveTo(dx, dy); c.lineTo(dx + Math.cos(tilt) * dr * 0.78, dy - Math.sin(tilt) * dr * 0.78); c.stroke();
  c.fillStyle = c.strokeStyle; c.beginPath(); c.arc(dx, dy, 3, 0, TURN); c.fill();
}

interface Props { wave: { coin: string; hours: [number, number][] }; coins: any[]; directions: number[]; days: [number, number] | null; signals: Record<string, number>; regimes: { coin: string; regime: string }[]; motion: boolean }
export function Core({ wave, coins, directions, days, signals, regimes, motion }: Props) {
  const { ref, width } = useWidth(260), canvas = useRef<HTMLCanvasElement>(null);
  const p = place(width), needle = lean(directions), latest = useRef({ p, hours: wave.hours, needle });
  latest.current = { p, hours: wave.hours, needle };
  const redraw = useRef(() => {});

  useEffect(() => {
    const c = canvas.current!.getContext("2d")!, still = matchMedia("(prefers-reduced-motion: reduce)");
    let ink = paint(), frame = 0, last = 0, clock = 20, seen = true;
    const once = () => {
      const { p, hours, needle } = latest.current, dpr = Math.min(devicePixelRatio || 1, 2), el = canvas.current;
      if (!el) return;
      if (el.width !== Math.round(p.w * dpr) || el.height !== Math.round(p.h * dpr)) { el.width = Math.round(p.w * dpr); el.height = Math.round(p.h * dpr); }
      c.setTransform(dpr, 0, 0, dpr, 0, 0);
      draw(c, p, hours, needle, ink, clock);
    };
    const step = (now: number) => {                // 20 pictures a second are enough, and nothing runs off screen
      frame = requestAnimationFrame(step);
      if (now - last < 50) return;
      clock += Math.min(0.1, (now - last) / 1000); last = now;
      once();
    };
    const run = () => {
      cancelAnimationFrame(frame);
      once();
      if (motion && seen && !still.matches && !document.hidden) frame = requestAnimationFrame(step);
    };
    redraw.current = once;
    const theme = new MutationObserver(() => { ink = paint(); once(); });
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    const view = new IntersectionObserver(([e]) => { seen = !!e?.isIntersecting; run(); });
    view.observe(canvas.current!);
    still.addEventListener("change", run);
    document.addEventListener("visibilitychange", run);
    run();
    return () => { cancelAnimationFrame(frame); theme.disconnect(); view.disconnect(); still.removeEventListener("change", run); document.removeEventListener("visibilitychange", run); };
  }, [motion]);
  useEffect(() => redraw.current());

  const spot = ([x, y]: [number, number]) => ({ left: `${(x / p.w) * 100}%`, top: `${(y / p.h) * 100}%` });
  const sum = wave.hours.reduce((a, h) => a * (1 + h[1]), 1) - 1;
  return (
    <div class="core" ref={ref} style={{ height: p.h + "px", "--coin": Math.min(36, p.orbit[2] * 0.35) + "px" }}>
      <canvas ref={canvas} role="img" aria-label={wave.hours.length ? t("wave_label", { coin: wave.coin, x: percent(sum, 1, true) }) : t("data_none")} />
      <div class="hub" style={spot(p.wave.slice(0, 2) as [number, number])}>{days ? <><b>{days[0]}/{days[1]}</b><small>{t("days_short")}</small></> : <Mark />}</div>
      <div class="hub" style={spot(p.orbit.slice(0, 2) as [number, number])}><Mark /></div>
      <span class={"pole up" + (needle > 0 ? " lit" : "")} style={spot([p.dial[0], p.dial[1] - p.dial[2] - 11])}>{t("long")}</span>
      <span class={"pole down" + (needle < 0 ? " lit" : "")} style={spot([p.dial[0], p.dial[1] + p.dial[2] + 11])}>{t("short")}</span>
      <div class="corner top-right"><b class={sum >= 0 ? "up-text" : "down-text"}>{wave.hours.length ? percent(sum, 1, true) : "–"}</b><small>{t("corner_wave", { coin: wave.coin })}</small>
        {regimes.slice(0, 3).map((r) => <span key={r.coin}>{r.coin} <em>{code("regime_", r.regime)}</em></span>)}</div>
      <div class="corner bottom-left"><span class="up-text">{t("corner_up")}</span><span class="down-text">{t("corner_down")}</span></div>
      {coins.map((r, i) => {
        const d = signals[r.coin];
        return (
          <a key={r.coin} class={"coin " + (r.change === null ? "" : r.change >= 0 ? "up" : "down") + (d ? " called" : "")} href={"#/coin/" + r.coin}
            style={spot(at(p.orbit, (i / coins.length) * TURN - Math.PI / 2))} aria-label={`${r.coin}, ${percent(r.change, 1, true)}`}>
            <i style={badge(r.coin)}>{r.coin.slice(0, 5)}</i><small>{percent(r.change, 1, true).replace(/\s/g, "")}</small>
          </a>
        );
      })}
    </div>
  );
}

export const Mark = () => <svg class="mark" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 14h3v6H4zM10.5 9h3v11h-3zM17 4h3v16h-3z" /></svg>;
