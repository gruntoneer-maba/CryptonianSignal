import "@fontsource-variable/atkinson-hyperlegible-next/index.css";
import "@fontsource-variable/jetbrains-mono/index.css";
import "./style.css";
import { Capacitor, SystemBars, SystemBarsStyle } from "@capacitor/core";
import { render } from "preact";
import { useCallback, useEffect, useErrorBoundary, useState } from "preact/hooks";
import type { ComponentChildren } from "preact";
import { ask, native } from "./engine";
import { language, problem, setLanguage, t, type Key } from "./i18n";
import { Mine, type Me } from "./me";
import { Account } from "./screens/Account";
import { Bursts } from "./screens/Bursts";
import { Calculator } from "./screens/Calculator";
import { Idea, Ideas } from "./screens/Ideas";
import { About, Help, More, Welcome } from "./screens/Info";
import { Entry, Journal, Trade } from "./screens/Journal";
import { Check } from "./screens/Check";
import { Coin, Market } from "./screens/Market";
import { Performance } from "./screens/Performance";
import { Scorecard } from "./screens/Scorecard";
import { Search } from "./screens/Search";
import { Settings } from "./screens/Settings";
import { Signal } from "./screens/Signal";
import { Signals } from "./screens/Signals";
import { SpotCoin, SpotMarket, Spikes } from "./screens/Spot";
import { Stops } from "./screens/Stops";
import { Strategies } from "./screens/Strategies";
import { Today } from "./screens/Today";
import { Urges } from "./screens/Urges";
import { Mark } from "./board/core";
import { clock, moment, setRate } from "./format";
import { attempt, back, Button, changed, go, Notice, Toast, useChanged } from "./ui";

const ICONS: Record<string, string> = {
  signals: "M12 20v-7M8.500 16a5 5 0 117 0M5.500 19a9 9 0 1113 0",
  today: "M4 11l8-7 8 7v9h-5v-6H9v6H4z", market: "M4 20V4M4 20h16M8 16v-5M12 16V7M16 16v-7", calculator: "M6 3h12v18H6zM9 7h6M9 12h.01M12 12h.01M15 12h.01M9 16h.01M12 16h.01M15 16h.01",
  journal: "M6 3h12v18H6zM9 8h6M9 12h6M9 16h3", more: "M5 12h.01M12 12h.01M19 12h.01", strategies: "M5 5h6v6H5zM13 13h6v6h-6zM11 8h5v5", performance: "M4 18l5-6 4 3 7-9",
  settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4", help: "M12 21a9 9 0 100-18 9 9 0 000 18zM9.5 9.5a2.5 2.5 0 114 2c-1 .7-1.5 1.200-1.500 2M12 16.500v.5", back: "M15 5l-7 7 7 7", search: "M11 18a7 7 0 100-14 7 7 0 000 14zM16 16l4.500 4.500", about: "M12 21a9 9 0 100-18 9 9 0 000 18zM12 11v5M12 8v.01",
};
const Icon = ({ name }: { name: string }) => <svg viewBox="0 0 24 24" aria-hidden="true"><path d={ICONS[name]} stroke-width={name === "more" ? 3 : undefined} /></svg>;

const TABS = ["today", "signals", "market", "journal"], EXTRA = ["calculator", "strategies", "performance", "settings", "help"];
const UNDER: Record<string, string> = { signal: "signals", coin: "market", spot: "market", spikes: "market", ideas: "market", idea: "market", search: "market", check: "market", bursts: "market", trade: "journal", entry: "journal", urges: "journal", about: "help", account: "settings", stops: "settings", scorecard: "market" };
const OLD_RATE = 86_400;     // seconds. It is renewed every six hours, so an older one means that something is wrong.
const STAYS_REAL = ["spot", "spikes", "ideas", "idea", "search", "check", "stops", "scorecard", "bursts", "urges"];      // also in made-up mode
const SEARCHED = ["signals", "market", "coin", "spot", "spikes", "bursts", "ideas", "idea"];   // these have the search button

function route() {
  const [path = "", query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const [name = "", ...rest] = path.split("/");
  return { name: name || "today", id: decodeURIComponent(rest.join("/")), query: new URLSearchParams(query), key: location.hash };
}

function screen(r: ReturnType<typeof route>): [title: string, body: ComponentChildren] {
  switch (r.name) {
    case "signal": return [t("signal"), <Signal id={r.id} />];
    case "signals": return [t("signals"), <Signals on={r.id === "spot" ? "spot" : "futures"} />];
    case "market": return [t("market"), <Market />];
    case "coin": return [r.id, <Coin coin={r.id} />];
    case "spot": return r.id ? [r.id, <SpotCoin coin={r.id} spike={r.query.get("spike")} burst={r.query.get("volume")} />] : [t("market"), <SpotMarket />];
    case "ideas": return [t("market"), <Ideas />];
    case "idea": return [r.id, <Idea coin={r.id} />];
    case "search": return [t("search"), <Search from={r.query.get("in")} />];
    case "check": return r.id ? [t("check_title", { coin: r.id }), <Check coin={r.id} />] : [t("check"), <Search from="spot" check />];
    case "spikes": return [t("spikes"), <Spikes />];
    case "bursts": return [t("bursts"), <Bursts />];
    case "scorecard": return [t("scorecard"), <Scorecard of={r.id === "bursts" ? "bursts" : "spikes"} />];
    case "calculator": return [t("calculator"), <Calculator />];
    case "strategies": return [t("strategies"), <Strategies />];
    case "journal": return [t("journal"), <Journal />];
    case "urges": return [t("urges"), <Urges />];
    case "entry": return [t("journal"), <Entry id={r.id} />];
    case "trade": return [t("add_trade"), <Trade from={r.query} />];
    case "performance": return [t("performance"), <Performance />];
    case "settings": return [t("settings"), <Settings />];
    case "account": return [t("account"), <Account />];
    case "stops": return [t("stops"), <Stops />];
    case "help": return [t("help"), <Help open={r.id} />];
    case "about": return [t("about"), <About />];
    case "more": return [t("more"), <More />];
    default: return [t("today"), <Today />];
  }
}

function useMeFromPhone() {
  const [me, setMe] = useState<Me | null>(null), [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    Promise.all([native.device(), ask("settings")]).then(([device, s]) => {
      setLanguage(s.values.language, device.language);
      void native.setLanguage({ language: language() }); // for the notifications
      setMe({ device, ...s } as Me);
      setError(null);
    }, (e) => setError(problem(e)));
  }, []);
  useEffect(load, [load]);
  useChanged(load);
  useTheme(me?.values.theme ?? "dark");
  return { me, error, load };
}

function useTheme(choice: string) {
  useEffect(() => {
    const dark = matchMedia("(prefers-color-scheme: dark)");
    const apply = () => { 
      const theme = choice === "dark" || (choice === "auto" && dark.matches) ? "dark" : "light";
      document.documentElement.dataset.theme = theme;
      if (Capacitor.isNativePlatform()) void SystemBars.setStyle({ style: theme === "dark" ? SystemBarsStyle.Dark : SystemBarsStyle.Light }); // the clock stays readable
    };
    apply();
    dark.addEventListener("change", apply);
    return () => dark.removeEventListener("change", apply);
  }, [choice]);
}

function App() {
  const { me, error, load } = useMeFromPhone();
  const [r, setR] = useState(route);
  useEffect(() => {
    const move = () => { setR(route()); scrollTo(0, 0); };
    addEventListener("hashchange", move);
    return () => removeEventListener("hashchange", move);
  }, []);
  const follow = useCallback(() => { void native.opened().then(({ route: to }) => { if (to) go(to); }); }, []); // a tapped notification opens its own screen
  useEffect(follow, [follow]);
  useChanged(follow);
  if (!me) return error ? <main style={{ paddingTop: "4rem" }}><Notice kind="bad" title={t("crash")} text={error}><Button onClick={load}>{t("retry")}</Button></Notice></main> : null;
  if (!me.values.welcomed) return <Mine.Provider value={me}><Welcome /></Mine.Provider>;
  const pretend = me.values.demo && !STAYS_REAL.includes(r.name), late = me.eurusd && Date.now() / 1000 - me.eurusd.ts > OLD_RATE;
  setRate(pretend ? me.made_up_eurusd : me.eurusd?.rate);
  const [title, body] = screen(r), top = TABS.includes(r.name) || r.name === "more" || r.name === "ideas" || (r.name === "spot" && !r.id);
  const here = UNDER[r.name] ?? r.name;
  const side = r.name === "spot" || r.name === "spikes" || r.name === "scorecard" || r.name === "bursts" || r.id === "spot" ? "spot" : r.name === "ideas" || r.name === "idea" ? "all" : "futures";
  const link = (k: string, kind: string) => {
    const on = here === k || (k === "more" && !TABS.includes(here));
    return <a key={k} class={kind} href={"#/" + k} aria-current={on ? "page" : undefined}><Icon name={k} />{t(k as Key)}</a>;
  };
  return (
    <Mine.Provider value={me}>
      <div class="frame">
        {me.values.demo && <div class="made-up" role="note"><p><b>{t(STAYS_REAL.includes(r.name) ? "real_here" : "made_up")}.</b> {t(STAYS_REAL.includes(r.name) ? "real_here_text" : "made_up_text")}</p>
          <button type="button" class="link" onClick={async () => { await attempt(() => ask("change", { key: "demo", value: false })); go("today"); changed(); }}>{t("leave_made_up")}</button></div>}
        <header class={"top" + (top ? "" : " inner")}>
          {r.name === "today" && <Mark />}
          {!top && <button type="button" class="icon" aria-label={t("back")} onClick={back}><Icon name="back" /></button>}
          {r.name === "today" ? <><h1 class="brand" aria-label={"CryptonianSignal, " + title}><span>Cryptonian</span><span class="second">Signal</span></h1>
            {!me.values.demo && <span class={"rec" + (me.device.recording && !me.device.stalled ? "" : " off")}>{t(me.device.recording ? "rec_on" : "rec_off")}{me.device.recording && me.device.last > 0 && " " + clock(me.device.last)}</span>}</>
            : <h1>{title}</h1>}
          {SEARCHED.includes(r.name) && <a class="icon" href={"#/search?in=" + side} aria-label={t("search")} style={{ color: "inherit" }}><Icon name="search" /></a>}
          {r.name !== "help" && <a class="icon" href="#/help" aria-label={t("help")} style={{ color: "inherit" }}><Icon name="help" /></a>}
        </header>
        <main key={r.key + me.values.demo + document.documentElement.lang}>{!pretend && (late || !me.eurusd) && <Notice title={me.eurusd ? t("euro_late", { time: moment(me.eurusd.ts) }) : t("euro_none")} />}<Guard>{body}</Guard></main>
        <nav class="nav" aria-label={t("main_menu")}>{TABS.map((k) => link(k, ""))}{link("more", "narrow")}{EXTRA.map((k) => link(k, "wide"))}</nav>
        <Toast />
      </div>
    </Mine.Provider>
  );
}

/** One broken screen must not take the others down. */
function Guard({ children }: { children: ComponentChildren }) {
  const [error, reset] = useErrorBoundary();
  return error ? <Notice kind="bad" title={t("crash")} text={String(error)}><Button onClick={reset}>{t("retry")}</Button></Notice> : <>{children}</>;
}

render(<App />, document.getElementById("app")!);
