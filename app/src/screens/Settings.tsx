import type { ComponentChildren } from "preact";
import { useState } from "preact/hooks";
import { BackupError, fromBase64, seal, toBase64, unseal, weeklyKey, SHORTEST_PASSWORD } from "../backup";
import { ask, EngineError, native } from "../engine";
import { dollars, eur, inEuro, moment, percent, times, typed } from "../format";
import { code, problem, t, type Key } from "../i18n";
import { useMe, type Values } from "../me";
import { attempt, Button, changed, Choice, Confirm, Fact, Facts, Field, go, Notice, say, sayKey, Section, Sheet, Switch } from "../ui";

/** Saves one setting. A looser limit is kept waiting by the engine, and the reader is told until when. */
export async function set(key: string, value: unknown): Promise<boolean> {
  const done = await attempt(() => ask("change", { key, value }));
  if (done) {
    const wait = (await ask<{ values: Values }>("settings")).values.pending[key];
    if (wait) say(t("saved_waits", { time: moment(wait.at) })); else sayKey("saved");
    changed();
  }
  return done;
}

export function Settings() {
  return <><Recording /><Limits /><Euro /><Coins /><Alerts /><Coinbase /><Email /><Watchdog /><Look /><Backup /><Weekly /><Demo /><Check /><Delete /></>;
}

const Part = ({ title, text, children }: { title: Key; text?: Key; children: ComponentChildren }) => (
  <Section title={t(title)}><div class="card">{text && <p class="quiet">{t(text)}</p>}{children}</div></Section>
);

function Recording() {
  const { device } = useMe();
  const [asking, setAsking] = useState(false);
  const turn = async (on: boolean) => { await attempt(() => native.setRecording({ on })); setAsking(false); changed(); };
  return (
    <Part title="s_recording" text="s_recording_text">
      {device.stalled && <Notice kind="bad" title={t("data_stale")} text={t("data_stale_text")} />}
      <p>{device.last ? t("last_saved", { time: moment(device.last), coins: device.coins }) : t("nothing_saved")}</p>
      {!device.notifications && <Notice kind="warn" title={t("need_notifications")}><Button kind="main" onClick={() => native.askNotifications()}>{t("allow_notifications")}</Button></Notice>}
      {!device.background && <Notice kind="warn" title={t("need_background")}><Button kind="main" onClick={() => native.askBackground()}>{t("allow_background")}</Button></Notice>}
      <div class="buttons">
        {device.recording ? <Button onClick={() => setAsking(true)}>{t("stop_recording")}</Button> : <Button kind="main" onClick={() => turn(true)}>{t("start")}</Button>}
        <Button onClick={() => attempt(async () => { if ((await native.saveRecording()).saved) sayKey("copy_saved"); })}>{t("save_copy")}</Button>
      </div>
      <p class="quiet">{t("save_copy_text")}</p>
      {asking && <Confirm danger text={t("stop_question")} yes={t("stop_recording")} no={t("keep_recording")} onYes={() => turn(false)} onNo={() => setAsking(false)} />}
    </Part>
  );
}

const SHARES: [keyof Values & string, Key, number][] = [["risk_per_trade", "risk_per_trade", 2], ["max_leverage", "max_leverage", 0], ["daily_loss", "daily_loss", 1], ["weekly_loss", "weekly_loss", 1], ["max_drawdown", "max_drawdown", 0]];
function Limits() {
  const { values, caps } = useMe();
  const [editing, setEditing] = useState("");
  const show = (key: string, x: number | null) => (key === "equity_eur" ? (x === null ? t("not_set") : eur(x)) : key === "spot_budget_eur" ? (x === null ? t("not_set") : eur(x)) : key === "max_leverage" ? times(x) : percent(x, key === "risk_per_trade" ? 2 : 1));
  const row = (key: string, name: Key) => {
    const wait = values.pending[key], cap = caps[key];
    return (
      <li key={key}><button type="button" class="row" onClick={() => setEditing(key)}>
        <span>{t(name)}<small>{wait ? t("waits_until", { value: show(key, wait.value), time: moment(wait.at) }) : cap ? t("at_most", { x: show(key, cap) }) : ""}</small></span>
        <span><b>{show(key, (values as any)[key])}</b></span>
      </button></li>
    );
  };
  return (
    <Section title={t("s_account")}>
      <p class="quiet">{t("s_account_text")}</p>
      <ul class="rows">{row("equity_eur", "equity")}{row("spot_budget_eur", "spot_budget")}{SHARES.map(([k, name]) => row(k, name))}</ul>
      {editing && <EditLimit key={editing} id={editing} name={editing === "equity_eur" ? "equity" : editing === "spot_budget_eur" ? "spot_budget" : SHARES.find((s) => s[0] === editing)![1]} onClose={() => setEditing("")} />}
    </Section>
  );
}

export function EditLimit({ id, name, onClose }: { id: string; name: Key; onClose: () => void }) {
  const { values, caps } = useMe();
  const share = id !== "equity_eur" && id !== "max_leverage" && id !== "spot_budget_eur", scale = share ? 100 : 1, now = (values as any)[id] as number | null;
  const [text, setText] = useState(now === null ? "" : String(Math.round(now * scale * (id.endsWith("_eur") ? 100 : 1e6)) / (id.endsWith("_eur") ? 100 : 1e6))), [first] = useState(text);
  const cap = caps[id];
  const save = async () => { const x = typed(text); if (text === first && now !== null) return onClose(); if (await set(id, x === null ? null : x / scale)) onClose(); };
  return (
    <Sheet title={t(name) + (share ? " (%)" : id === "max_leverage" ? " (×)" : "")} onClose={onClose}>
      <div class="form">
        <Field label={t(name)} inputMode="decimal" value={text} onInput={setText} note={cap ? t("at_most", { x: share ? percent(cap, 2) : times(cap) }) : undefined} />
        <p class="quiet">{t("s_account_text")}</p>
        <div class="buttons"><Button kind="main" onClick={save}>{t("save")}</Button><Button onClick={onClose}>{t("cancel")}</Button></div>
      </div>
    </Sheet>
  );
}

/** Where the euro figures come from. */
function Euro() {
  const { eurusd } = useMe();
  return (
    <Part title="s_euro" text="s_euro_text">
      {eurusd && inEuro() ? <Facts>
        <Fact name={t("euro_one")} note={t("euro_source")}>{dollars(eurusd.rate)}</Fact>
        <Fact name={t("euro_read")}>{moment(eurusd.ts)}</Fact>
      </Facts> : <p>{t("euro_none")}</p>}
      <p class="quiet">{t("euro_drift")}</p>
    </Part>
  );
}

function Coins() {
  const { values, coins } = useMe();
  const flip = (c: string, on: boolean) => set("coins", coins.filter((x) => (x === c ? on : values.coins.includes(x))));
  return (
    <Part title="s_coins" text="s_coins_text">
      <div class="coins">{coins.map((c) => (
        <label key={c}><input type="checkbox" checked={values.coins.includes(c)} disabled={values.coins.length === 1 && values.coins[0] === c} onChange={(e) => flip(c, e.currentTarget.checked)} /><span>{c}</span></label>
      ))}</div>
    </Part>
  );
}

function Alerts() {
  const { values } = useMe(), q = values.quiet;
  return (
    <Part title="s_alerts">
      <Switch label={t("alert_signals")} on={values.alert_signals} onChange={(on) => set("alert_signals", on)} />
      <Switch label={t("alert_warnings")} on={values.alert_warnings} onChange={(on) => set("alert_warnings", on)} />
      <Switch label={t("quiet")} note={t("quiet_text")} on={q.on} onChange={(on) => set("quiet", { ...q, on })} />
      {q.on && <div class="pair">
        {(["from", "to"] as const).map((k) => <label key={k} class="field"><span>{t(k)}</span><input type="time" value={q[k]} onChange={(e) => e.currentTarget.value && set("quiet", { ...q, [k]: e.currentTarget.value })} /></label>)}
      </div>}
      <div class="buttons"><Button onClick={() => attempt(() => native.testAlert(), "test_sent")}>{t("test_alert")}</Button></div>
      <p class="quiet">{t("late_note")}</p>
    </Part>
  );
}

function Coinbase() {
  const { device } = useMe();
  return <Part title="account" text="s_account_link"><div class="buttons"><Button onClick={() => go("account")}>{t(device.coinbaseKey ? "account_open" : "account_connect")}</Button></div></Part>;
}

function Email() {
  const { device, email_problem: trouble } = useMe();
  const [to, setTo] = useState(device.mailTo), [key, setKey] = useState("");
  const [state, setState] = useState<{ ok: boolean; text: string } | null>(null);
  const test = async () => {
    setState(null);
    try {
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(to.trim())) throw new EngineError("BAD_ADDRESS");
      if (key.trim() ? !/^re_\w+$/.test(key.trim()) : !device.mailKey) throw new EngineError("BAD_KEY");
      await native.setMail({ to: to.trim(), ...(key.trim() ? { key: key.trim() } : {}) });
      const { code: failed } = await native.testMail();
      if (failed) throw new EngineError(failed);
      setKey("");
      setState({ ok: true, text: t("email_ok") });
    } catch (e) {
      setState({ ok: false, text: problem(e) });
    }
    changed();
  };
  return (
    <Part title="s_email" text="s_email_text">
      <Button onClick={() => native.browse({ url: "https://resend.com/api-keys" })}>{t("open_resend")}</Button>
      <div class="form">
        <Field label={t("email_to")} type="email" value={to} onInput={setTo} />
        <Field label={t("email_key")} type="password" value={key} onInput={setKey} note={device.mailKey ? t("email_key_kept") : undefined} />
      </div>
      {!state && device.mailKey && trouble && <Notice kind="bad" title={problem(new EngineError(trouble))} />}
      {state && <Notice kind={state.ok ? "good" : "bad"} title={state.text} />}
      <div class="buttons"><Button kind="main" onClick={test}>{t("email_test")}</Button>
        {device.mailKey && <Button onClick={async () => { await attempt(() => native.setMail({ to: "", key: "" }), "email_is_off"); setTo(""); setState(null); changed(); }}>{t("email_off")}</Button>}</div>
    </Part>
  );
}

function Watchdog() {
  const { device } = useMe();
  const [url, setUrl] = useState(device.watchdog), [bad, setBad] = useState(false);
  const save = () => attempt(async () => { const { ok } = await native.setWatchdog({ url: url.trim() }); setBad(!ok); if (ok) { sayKey("saved"); changed(); } });
  return (
    <Part title="s_watchdog" text="s_watchdog_text">
      <Button onClick={() => native.browse({ url: "https://healthchecks.io" })}>{t("open_healthchecks")}</Button>
      <Field label="https://hc-ping.com/…" inputMode="url" value={url} onInput={setUrl} error={bad ? t("watchdog_bad") : null} />
      <div class="buttons"><Button kind="main" onClick={save}>{t("save")}</Button></div>
    </Part>
  );
}

function Look() {
  const { values } = useMe();
  return (
    <Part title="s_look">
      <Choice label={t("language")} value={values.language} onChange={(v) => set("language", v)} options={[["auto", t("auto")], ["en", "English"], ["ro", "Română"]]} />
      <Choice label={t("theme")} value={values.theme} onChange={(v) => set("theme", v)} options={[["auto", t("auto")], ["light", t("light")], ["dark", t("dark")]]} />
      <Switch label={t("motion")} note={t("motion_text")} on={values.motion} onChange={(v) => set("motion", v)} />
    </Part>
  );
}

function Backup() {
  const { device } = useMe();
  const [password, setPassword] = useState(""), [found, setFound] = useState<any>(null), [error, setError] = useState<string | null>(null);
  const run = async (work: () => Promise<void>) => { setError(null); try { await work(); } catch (e) { setError(e instanceof BackupError || e instanceof EngineError ? problem(e) : code("err_", "OTHER").replace("{code}", String(e))); } };
  const save = () => run(async () => {
    const file = await seal(await ask("backup"), password, device.version);
    const { saved } = await native.saveFile({ name: `CryptonianSignal-backup-${new Date().toISOString().slice(0, 10)}.csbackup`, data: toBase64(file) });
    if (saved) { sayKey("backup_saved"); setPassword(""); }
  });
  const open = () => run(async () => {
    if (password.length < SHORTEST_PASSWORD) throw new BackupError("PASSWORD_TOO_SHORT");
    const { data } = await native.openFile();
    if (data) setFound(await unseal(fromBase64(data), password));
  });
  const restore = async () => { if (await attempt(() => ask("restore", { data: found.data }), "restored")) setPassword(""); setFound(null); changed(); };
  return (
    <Part title="s_backup" text="s_backup_text">
      <Field label={t("password")} type="password" value={password} onInput={setPassword} error={error} />
      <div class="buttons"><Button kind="main" onClick={save}>{t("back_up")}</Button><Button onClick={open}>{t("restore")}</Button></div>
      {found && <Confirm danger yes={t("restore_now")} onYes={restore} onNo={() => setFound(null)}
        text={t("restore_question", { date: moment(Date.parse(found.manifest.created) / 1000), n: found.data.journal?.length ?? 0 })} />}
    </Part>
  );
}

/** The phone writes this one by itself. It gets the key made from the password, never the password. */
function Weekly() {
  const { device: { weekly } } = useMe();
  const [open, setOpen] = useState(false), [password, setPassword] = useState(""), [again, setAgain] = useState(""), [error, setError] = useState<string | null>(null), [busy, setBusy] = useState(false);
  const run = async (work: () => Promise<{ code: string }>) => {
    setError(null); setBusy(true);
    try { const { code: failed } = await work(); if (failed) throw new BackupError(failed); return true; } catch (e) { setError(problem(e)); return false; } finally { setBusy(false); changed(); }
  };
  const start = async () => {
    if (again !== password) return setError(t("err_PASSWORDS_DIFFER"));
    let chosen = false;
    if (await run(async () => { const r = await native.weeklyOn(await weeklyKey(password)); chosen = r.chosen; return { code: r.chosen ? r.code : "" }; }) && chosen) sayKey("backup_saved");
    if (chosen) { setPassword(""); setAgain(""); setOpen(false); }
  };
  const save = async () => { if (await run(() => native.weeklyNow())) sayKey("backup_saved"); };
  const stop = () => attempt(async () => { await native.weeklyOff(); setOpen(false); setError(null); changed(); }, "saved");
  const trouble = error ?? (weekly?.problem ? problem(new BackupError(weekly.problem)) : null);
  return (
    <Part title="s_weekly" text="s_weekly_text">
      {weekly && <Facts>
        <Fact name={t("weekly_folder")}>{weekly.name || "–"}</Fact>
        <Fact name={t("weekly_last")}>{weekly.last ? moment(weekly.last / 1000) : t("weekly_never")}</Fact>
      </Facts>}
      {weekly && !open && trouble && <Notice kind="bad" title={t("weekly_failed")} text={trouble} />}
      {!weekly || open ? <>
        <div class="form">
          <Field label={t("weekly_password")} type="password" value={password} onInput={setPassword} />
          <Field label={t("password_again")} type="password" value={again} onInput={setAgain} error={error} />
        </div>
        <p class="quiet">{t("weekly_place")}</p>
        <div class="buttons"><Button kind="main" disabled={busy || !password} onClick={start}>{t("weekly_on")}</Button>{open && <Button onClick={() => { setOpen(false); setError(null); }}>{t("cancel")}</Button>}</div>
      </> : <div class="buttons">
        <Button disabled={busy} onClick={save}>{t("weekly_now")}</Button><Button onClick={() => { setOpen(true); setError(null); }}>{t("weekly_change")}</Button><Button onClick={stop}>{t("weekly_off")}</Button>
      </div>}
    </Part>
  );
}

function Demo() {
  const { values } = useMe();
  return <Part title="s_demo" text="s_demo_text"><Switch label={t("made_up")} on={values.demo} onChange={(on) => set("demo", on)} /></Part>;
}

function Check() {
  const [r, setR] = useState<any>(null);
  return (
    <Part title="s_check" text="s_check_text">
      {r && <Notice kind={r.same ? "good" : "bad"} title={r.same ? t("check_same", { signals: r.signals, trades: r.trades, seconds: r.seconds }) : t("check_different")} text={String(r.fingerprint).slice(0, 16)} />}
      <div class="buttons"><Button onClick={() => attempt(async () => setR(await ask("check")))}>{t("check_run")}</Button></div>
    </Part>
  );
}

function Delete() {
  const [asking, setAsking] = useState(false);
  const wipe = async () => {
    await attempt(async () => { await ask("forget"); await native.setMail({ to: "", key: "" }); await native.disconnectAccount(); await native.weeklyOff(); }, "deleted");
    setAsking(false);
    changed();
  };
  return (
    <Part title="s_delete" text="s_delete_text">
      <div class="buttons"><Button kind="danger" onClick={() => setAsking(true)}>{t("delete_all")}</Button></div>
      {asking && <Confirm danger text={t("delete_all_question")} yes={t("delete_all")} onYes={wipe} onNo={() => setAsking(false)} />}
    </Part>
  );
}
