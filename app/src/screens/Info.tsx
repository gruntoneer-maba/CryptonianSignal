/** More, Help, About and the first run. */
import { useEffect, useRef, useState } from "preact/hooks";
import { ask, native } from "../engine";
import { inText } from "../format";
import { language, t, type Key } from "../i18n";
import { MANUAL, SECTIONS } from "../i18n/manual";
import { useMe } from "../me";
import { Button, changed, Field, Notice } from "../ui";
import { plainText } from "./plain";
import { set } from "./Settings";

const REPOSITORY = "https://github.com/gruntoneer-maba/cryptoniansignal";

export function More() {
  return <ul class="rows">{(["check", "search", "calculator", "spikes", "bursts", "scorecard", "urges", "strategies", "performance", "account", "stops", "settings", "help", "about"] as Key[]).map((k) => <li key={k}><a class="row" href={"#/" + k}><b>{t(k)}</b><span aria-hidden="true">›</span></a></li>)}</ul>;
}

export function Help({ open }: { open: string }) {
  const asked = SECTIONS[open], wanted = useRef<HTMLDetailsElement>(null);
  useEffect(() => { wanted.current?.scrollIntoView({ block: "start" }); }, []);
  const [query, setQuery] = useState("");
  const words = plainText(query).split(/\s+/).filter(Boolean);
  const sections = MANUAL[language()].map(([title, text]) => [title, inText(text)] as const), found = sections.filter(([title, text]) => words.every((w) => plainText(title + " " + text).includes(w)));
  return <>
    <Field label={t("help_search")} type="search" value={query} onInput={setQuery} />
    {found.map(([title, text]) => <details key={title} ref={title === sections[asked ?? -1]?.[0] ? wanted : undefined} open={words.length > 0 || title === sections[asked ?? -1]?.[0]}><summary>{title}</summary><div>{text.split("\n").map((p) => <p key={p}>{p}</p>)}</div></details>)}
    {!found.length && <p>{t("help_none")}</p>}
    <Button onClick={async () => { await set("welcomed", false); }}>{t("intro_again")}</Button>
  </>;
}

export function About() {
  const { device } = useMe();
  return <>
    <div class="verdict"><h2>CryptonianSignal</h2><p>{t("about_line")}</p></div>
    <p>{t("version", { version: device.version, build: device.build })}<br />{t("licence")}</p>
    <Notice kind="warn" title={t("terms")} />
    <div class="buttons"><Button onClick={() => native.browse({ url: REPOSITORY })}>{t("source")}</Button></div>
    <details><summary>{t("privacy")}</summary><div><p>{t("privacy_text")}</p></div></details>
    <details><summary>{t("libraries")}</summary><div><p>{t("libraries_text")}</p></div></details>
  </>;
}

export function Welcome() {
  const { device } = useMe();
  const [step, setStep] = useState(1);
  const finish = async () => { await ask("change", { key: "welcomed", value: true }); changed(); };
  return (
    <div class="welcome">
      <div><h1>{t(("welcome_" + step) as Key)}</h1><p>{t(("welcome_" + step + "_text") as Key)}</p>
        {step === 3 && <div class="form" style={{ marginTop: "1.5rem" }}>
          {!device.notifications && <Button onClick={() => native.askNotifications()}>{t("allow_notifications")}</Button>}
          {!device.background && <Button onClick={() => native.askBackground()}>{t("allow_background")}</Button>}
          {!device.recording && <Button onClick={async () => { await native.setRecording({ on: true }); changed(); }}>{t("start")}</Button>}
        </div>}
      </div>
      <div class="buttons">
        {step < 3 ? <><Button kind="main" onClick={() => setStep(step + 1)}>{t("next")}</Button><Button onClick={finish}>{t("skip")}</Button></> : <Button kind="main" onClick={finish}>{t("done")}</Button>}
      </div>
    </div>
  );
}
