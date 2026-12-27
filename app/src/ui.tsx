/** Small pieces shared by every screen. */
import type { ComponentChildren } from "preact";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import { ask, native } from "./engine";
import { problem, t, type Key } from "./i18n";
import { Opens } from "./opens";

// Moving between screens. The address holds the screen, so Android's back button works.
export const go = (to: string) => { location.hash = "#/" + to; };
export const back = () => (history.length > 1 ? history.back() : go("today"));

// Something changed: a recording pass, a setting or a new language.
const listeners = new Set<() => void>();
export const changed = () => listeners.forEach((f) => f());
void native.addListener("changed", changed);
document.addEventListener("visibilitychange", () => { if (!document.hidden) changed(); });

export function useChanged(f: () => void): void {
  useEffect(() => { listeners.add(f); return () => { listeners.delete(f); }; }, [f]);
}

/** Load from the engine, and again whenever something changes. Old content stays on screen meanwhile. */
export function useView<T>(view: string, args: Record<string, unknown> = {}) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const request = JSON.stringify(args);
  const latest = useRef(0);
  const load = useCallback(() => {
    const mine = ++latest.current;
    ask<T>(view, JSON.parse(request)).then(
      (d) => { if (mine === latest.current) { setData(d); setError(null); } },
      (e) => { if (mine === latest.current) setError(problem(e)); });
  }, [view, request]);
  useEffect(() => { load(); return () => { latest.current++; }; }, [load]);
  useChanged(load);
  return { data, error, load };
}

export function Loaded<T>({ of, children }: { of: { data: T | null; error: string | null; load: () => void }; children: (d: T) => ComponentChildren }) {
  if (of.data) return <>{children(of.data)}</>;
  if (of.error) return <Notice kind="bad" title={t("crash")} text={of.error}><Button onClick={of.load}>{t("retry")}</Button></Notice>;
  return <Waiting />;
}

function Waiting() {
  const [slow, setSlow] = useState(false);
  useEffect(() => { const id = setTimeout(() => setSlow(true), 1200); return () => clearTimeout(id); }, []);
  return <p class="waiting" role="status">{t(slow ? "loading_long" : "loading")}</p>;
}

export function Section({ title, aside, children }: { title: string; aside?: ComponentChildren; children: ComponentChildren }) {
  return <section class="section"><header><h2>{title}</h2>{aside}</header>{children}</section>;
}

/** A list of names and values. */
export const Facts = ({ children }: { children: ComponentChildren }) => <dl class="facts">{children}</dl>;
export function Fact({ name, children, note, strong, to }: { name: string; to?: string | undefined; children: ComponentChildren; note?: string | undefined; strong?: boolean }) {
  return <div class={(strong ? "strong" : "") + (to ? " opens" : "") || undefined}><dt>{to ? <Opens to={to}>{name}</Opens> : name}{note && <small>{note}</small>}</dt><dd>{children}</dd></div>;
}

type Kind = "plain" | "warn" | "bad" | "good";
const MARKS: Record<Kind, string> = { plain: "M12 11v6M12 7.5v.5", warn: "M12 7v6M12 16.5v.5", bad: "M8 8l8 8M16 8l-8 8", good: "M7 12.5l3.5 3.5L17 9" };
export function Notice({ kind = "plain", title, text, children }: { kind?: Kind; title: string; text?: string | undefined; children?: ComponentChildren }) {
  return (
    <div class={"notice " + kind} role={kind === "bad" ? "alert" : undefined}>
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" /><path d={MARKS[kind]} /></svg>
      <div><strong>{title}</strong>{text && <p>{text}</p>}{children}</div>
    </div>
  );
}

type ButtonProps = { children: ComponentChildren; onClick: () => unknown; kind?: "main" | "second" | "danger"; disabled?: boolean };
/** Can't be pressed twice while its work is running. */
export function Button({ children, onClick, kind = "second", disabled }: ButtonProps) {
  const [busy, setBusy] = useState(false);
  const press = async () => {
    setBusy(true);
    try { await onClick(); } finally { setBusy(false); }
  };
  return <button type="button" class={"button " + kind} disabled={disabled || busy} aria-busy={busy} onClick={press}>{children}</button>;
}

type FieldProps = { label: string; value: string; onInput: (v: string) => void; note?: string | undefined; error?: string | null | undefined;
  type?: "text" | "email" | "password" | "search"; inputMode?: "decimal" | "numeric" | "url"; maxLength?: number };
export function Field({ label, value, onInput, note, error, type = "text", inputMode, maxLength }: FieldProps) {
  return (
    <label class="field"><span>{label}</span>
      <input value={value} aria-invalid={!!error} onInput={(e) => onInput(e.currentTarget.value)} autocomplete="off" {...({ type, inputMode, maxLength } as object)} />
      {error ? <small class="error" role="alert">{error}</small> : note && <small>{note}</small>}
    </label>
  );
}

export function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return (
    <label class="field"><span>{label}</span>
      <select value={value} onChange={(e) => onChange(e.currentTarget.value)}>{options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}</select>
    </label>
  );
}

export function Switch({ label, note, on, onChange }: { label: string; note?: string | undefined; on: boolean; onChange: (on: boolean) => void }) {
  return (
    <label class="switch"><span>{label}{note && <small>{note}</small>}</span>
      <input type="checkbox" role="switch" checked={on} onChange={(e) => { const want = e.currentTarget.checked; e.currentTarget.checked = on; onChange(want); }} />
    </label>
  );
}

/** Two to four choices side by side. */
export function Choice<T extends string>({ label, value, onChange, options }: { label: string; value: T; onChange: (v: T) => void; options: [T, string][] }) {
  return (
    <fieldset class="choice"><legend>{label}</legend>
      <div>{options.map(([v, text]) => (
        <label key={v}><input type="radio" name={label} checked={v === value} onChange={() => onChange(v)} /><span>{text}</span></label>
      ))}</div>
    </fieldset>
  );
}

export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ComponentChildren }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => { if (e.target === ref.current) ref.current?.close(); }}>
      <div class="sheet"><h2>{title}</h2>{children}</div>
    </dialog>
  );
}

export function Confirm({ text, yes, no, danger, onYes, onNo }: { text: string; yes: string; no?: string; danger?: boolean; onYes: () => unknown; onNo: () => void }) {
  return (
    <Sheet title={text} onClose={onNo}>
      <div class="buttons"><Button onClick={onNo}>{no ?? t("cancel")}</Button><Button kind={danger ? "danger" : "main"} onClick={onYes}>{yes}</Button></div>
    </Sheet>
  );
}

// A short message at the bottom of the screen.
let show: (text: string) => void = () => {};
export const say = (text: string) => show(text);
export const sayKey = (key: Key) => show(t(key));
export function Toast() {
  const [text, setText] = useState("");
  show = setText;
  useEffect(() => { const id = text ? setTimeout(() => setText(""), 5000) : 0; return () => clearTimeout(id); }, [text]);
  return <div class={"toast" + (text ? " visible" : "")} role="status">{text}</div>;
}

/** Do something and tell the reader how it went. Returns whether it worked. */
export async function attempt(work: () => Promise<unknown>, done?: Key): Promise<boolean> {
  try {
    await work();
  } catch (e) {
    say(problem(e));
    return false;
  }
  if (done) sayKey(done);
  return true;
}

export const Side = ({ d }: { d: number }) => <span class={"side " + (d > 0 ? "long" : "short")}>{t(d > 0 ? "long" : "short")}</span>;
export const Chip = ({ children, kind }: { children: ComponentChildren; kind?: Kind }) => <span class={"chip " + (kind ?? "plain")}>{children}</span>;
