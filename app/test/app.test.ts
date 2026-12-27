import { afterEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { BackupError, fromBase64, seal, toBase64, unseal } from "../src/backup";
import { struggling } from "../src/board/pace";
import { lean, place } from "../src/board/core";
import { averages, spread, ticks } from "../src/charts";
import { eur, percent, plain, price, typed } from "../src/format";
import { code, problem, reason, setLanguage, t, type Key } from "../src/i18n";
import { en } from "../src/i18n/en";
import { MANUAL, SECTIONS } from "../src/i18n/manual";
import { ro } from "../src/i18n/ro";
import { findCoins, plainText, type Found } from "../src/screens/plain";

vi.stubGlobal("document", { documentElement: {} });
afterEach(() => setLanguage("en", "en"));

const python = (name: string) => readFileSync(new URL("../../cryptonian/" + name, import.meta.url), "utf8");
const codes = (text: string, pattern: RegExp) => [...new Set([...text.matchAll(pattern)].map((m) => m[1]!))];

describe("backup", () => {
  const data = { schema: 1, kv: { "set.coins": ["BTC"] }, journal: [{ id: 1, note: "șț €" }] };

  it("opens again with the right password and gives identical data", async () => {
    const file = await seal(data, "correct horse", "1.0", new Date("2026-12-25T10:00:00Z"));
    const back = await unseal(fromBase64(toBase64(file)), "correct horse");
    expect(back.data).toEqual(data);
    expect(back.manifest).toMatchObject({ version: "1.0", created: "2026-12-25T10:00:00.000Z" });
  });

  it("refuses a wrong password, a changed file, another file and a newer format", async () => {
    const file = await seal(data, "correct horse", "1.0");
    await expect(unseal(file, "wrong horse")).rejects.toThrow("WRONG_PASSWORD");
    for (const at of [14, file.length - 1]) { // in the salt, and in the contents
      const bad = file.slice();
      bad[at]! ^= 1;
      await expect(unseal(bad, "correct horse")).rejects.toThrow("WRONG_PASSWORD");
    }
    await expect(unseal(new Uint8Array(500), "correct horse")).rejects.toThrow("NOT_A_BACKUP");
    const newer = file.slice();
    newer[8] = 2;
    await expect(unseal(newer, "correct horse")).rejects.toThrow("BACKUP_TOO_NEW");
    await expect(seal(data, "short", "1.0")).rejects.toThrow(BackupError);
  });

  it("does not contain readable text or the password", async () => {
    const text = new TextDecoder("latin1").decode(await seal(data, "correct horse", "1.0"));
    expect(text).not.toContain("BTC");
    expect(text).not.toContain("horse");
  });
});

describe("finding a coin", () => {
  const coin = (coin: string, name: string, day_usd: number | null, futures = false, spot = true): Found => ({ coin, name, price: 1, change: 0, day_usd, futures, spot, watched: true, ends: null });
  const rows = [coin("BTC", "Bitcoin", 900, true), coin("BCH", "Bitcoin Cash", 90, true), coin("SOLX", "Solaxy", 70), coin("SOL", "Solana", 60, true), coin("AZ", "Ázure", 5), coin("PAXG", "", null, true, false)];
  const found = (...a: [string, "all" | "futures" | "spot", "traded" | "name"]) => findCoins(rows, ...a).map((r) => r.coin);

  it("takes the short or the full name, in any case and without accents", () => {
    expect(found("btc", "all", "traded")).toEqual(["BTC"]);
    expect(found(" bitcoin  CASH", "all", "traded")).toEqual(["BCH"]);
    expect(found("azure", "all", "traded")).toEqual(["AZ"]);
    expect(found("nothing", "all", "traded")).toEqual([]);
  });

  it("puts the exact short name first, although another coin is traded more", () => expect(found("sol", "all", "traded")).toEqual(["SOL", "SOLX"]));

  it("shows everything when nothing is typed, by trading or by name, for each market", () => {
    expect(found("", "all", "traded")).toEqual(["BTC", "BCH", "SOLX", "SOL", "AZ", "PAXG"]);
    expect(found("", "all", "name")).toEqual(["AZ", "BCH", "BTC", "PAXG", "SOL", "SOLX"]);
    expect(found("", "futures", "traded")).toEqual(["BTC", "BCH", "SOL", "PAXG"]);
    expect(found("", "spot", "name")).not.toContain("PAXG");
  });
});

describe("texts", () => {
  it("name the code when Coinbase does not show something", () => {
    expect(problem(new Error("ACCOUNT_NOT_SHOWN_403"))).toContain("403");
    expect(problem(new Error("ACCOUNT_NOT_SHOWN_403"))).not.toBe(problem(new Error("ACCOUNT_NOT_SHOWN_404")));
  });

  it("have the same placeholders in both languages, and are translated", () => {
    const names = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const k of Object.keys(en) as Key[]) {
      expect(names(ro[k]), k).toEqual(names(en[k]));
      expect(ro[k].trim(), k).not.toBe("");
      expect(ro[k], k).not.toMatch(/[şţŞŢ]/); // the letters with a comma below, not a cedilla
    }
  });

  it("have the same manual sections in both languages", () => {
    expect(MANUAL.ro.length).toBe(MANUAL.en.length);
    MANUAL.en.forEach(([, text], i) => expect(MANUAL.ro[i]![1].split("\n").length).toBe(text.split("\n").length));
  });

  it("open the manual at the section a card means", () => {
    const titles = { aside: "Why it says stand aside", signals: "The Signals page", reading: "Reading a signal", recording: "Recording" };
    expect(Object.fromEntries(Object.entries(SECTIONS).map(([k, i]) => [k, MANUAL.en[i]![0]]))).toEqual(titles);
  });

  it("exist for every code the engine can send", () => {
    const has = (prefix: string, list: string[]) => list.forEach((c) => expect(prefix + c in en, prefix + c).toBe(true));
    has("block_", codes(python("risk.py"), /"([A-Z]+(?:_[A-Z]+)+)"/g).filter((c) => c !== "OK"));
    has("block_", codes(python("scene.py"), /= "([A-Z]+(?:_[A-Z]+)+)"/g).filter((c) => c !== "MADE_UP"));
    const java = readFileSync(new URL("../../android/app/src/main/java/ie/cybercorvus/cryptoniansignal/CoinbaseKey.java", import.meta.url), "utf8");
    has("err_", codes(python("account.py") + java, /"((?:KEY|ACCOUNT)_[A-Z_]+[A-Z])"/g).filter((c) => !c.startsWith("ACCOUNT_PLATFORM_")));
    has("flag_", codes(/FLAGS = \((.*)\)/.exec(python("desk.py"))![1]!, /"(\w+)"/g));
    has("status_", codes(python("app.py"), /"(WAITS_FOR_HISTORY|RESEARCH_ONLY|NOT_TESTED|PAUSED|PAPER)"/g));
    has("err_", codes(python("app.py") + python("desk.py"), /Refused\("([A-Z_]+)"\)/g).filter((c) => !["BAD_COIN", "BAD_MOVE", "BAD_NOTE", "NOT_A_SETTING", "NOTHING_TO_REVIEW", "NO_SUCH_VIEW", "NO_SUCH_ENTRY", "ALREADY_CLOSED"].includes(c)));
    has("rule_", codes(/EXITS[^{]*\{([^}]*)\}/.exec(python("spikes.py"))![1]!, /"(\w+)"/g));
    has("risen_", codes(python("spot.py"), /(?:"why": |why=)"([A-Z]+)"/g));
    has("why_", codes(python("app.py"), /"(NO_STRATEGY_PASSED|NO_SETUP|ALL_BLOCKED)"/g));
    for (const idea of codes(/IDEAS = \((.*)\)/.exec(python("app.py"))![1]!, /"([\w-]+)"/g)) has("", ["name_" + idea, "idea_" + idea, "loser_" + idea]);
  });

  it("explain a refused email with its code, and an unknown problem without crashing", () => {
    expect(problem(new Error("EMAIL_REFUSED_403"))).toContain("403");
    expect(problem(new Error("SOMETHING_NEW"))).toContain("SOMETHING_NEW");
    expect(code("block_", "DAILY_LOSS_LIMIT")).toBe(en.block_DAILY_LOSS_LIMIT);
  });

  it("follow the phone's language unless one is chosen", () => {
    setLanguage("auto", "ro-RO");
    expect(t("stand_aside")).toBe(ro.stand_aside);
    setLanguage("en", "ro-RO");
    expect(t("stand_aside")).toBe("Stand aside");
    setLanguage("auto", "de");
    expect(t("stand_aside")).toBe("Stand aside");
  });

  it("find help without accents", () => expect(plainText("Funcționează Închide")).toBe("functioneaza inchide"));
});

describe("numbers", () => {
  it("are read with a comma or a point, and refused when they are not numbers", () => {
    expect([typed("1,5"), typed(" 48 589.5 "), typed("-0.2"), typed("7.")]).toEqual([1.5, 48589.5, -0.2, 7]);
    expect([typed(""), typed("abc"), typed("1.2.3"), typed("1,234.5"), typed("1e5")]).toEqual([null, null, null, null, null]);
  });

  it("never show a missing value as zero, or minus zero", () => {
    expect([eur(null), percent(undefined), price(NaN), plain(null)]).toEqual(["–", "–", "–", "–"]);
    expect(percent(-0.0001, 1)).toBe("0.0%");
    expect(percent(-0.0001, 1, true)).toBe("0.0%");
    expect(price(0.0000123456)).toBe("0.000012346");
    expect(price(48589.94)).toBe("48,589.9");
  });
});

describe("charts", () => {
  it("put round numbers on the axis, inside the range", () => {
    expect(ticks(46_100, 52_400)).toEqual([48_000, 50_000, 52_000]);
    expect(ticks(5, 5)).toEqual([5]);
  });

  it("average only full windows", () => expect(averages([1, 2, 3, 4], 2)).toEqual([null, 1.5, 2.5, 3.5]));

  it("leave the needle level without a signal, and never beyond full long or short", () => {
    expect([lean([]), lean([1, -1]), lean([1, 1]), lean([-1])]).toEqual([0, 0, 1, -1]);
  });

  it("keep ring, dial and orbit apart and inside the panel at every width", () => {
    for (let w = 260; w <= 1000; w += 10) {
      const p = place(w), badge = Math.min(36, p.orbit[2] * 0.35) / 2;
      const gap = (a: readonly number[], b: readonly number[]) => Math.hypot(a[0]! - b[0]!, a[1]! - b[1]!) - a[2]! - b[2]!;
      expect(gap(p.wave, p.dial), "ring " + w).toBeGreaterThan(5);
      expect(gap(p.orbit, p.dial), "orbit " + w).toBeGreaterThan(w < 520 ? 10 : badge);
      expect(p.orbit[0] + p.orbit[2] + badge, "right " + w).toBeLessThanOrEqual(w);
      expect(p.orbit[1] + p.orbit[2] + badge, "bottom " + w).toBeLessThanOrEqual(p.h);
      expect(p.wave[0] - p.wave[2] * 1.49, "left " + w).toBeGreaterThanOrEqual(0);
    }
  });

  it("stop moving on a phone that can't keep up, and only there", () => {
    expect(struggling(Array(180).fill(16.7))).toBe(false);
    expect(struggling([...Array(80).fill(33), 400, 500])).toBe(false);          // a hiccup is not a slow phone
    expect(struggling(Array(20).fill(150))).toBe(true);
    expect(struggling([900, 900])).toBe(false);                                 // too little to judge
  });

  it("keep labels apart, in order and inside the picture", () => {
    const out = spread([100, 101, 102], 26, 0, 120);
    expect(out[1]! - out[0]!).toBeGreaterThanOrEqual(26);
    expect(out[2]).toBeLessThanOrEqual(120);
  });
});

/** Reasons as the strategies write them today, produced by the engine itself: see tests/test_reasons.py. */
describe("reasons", () => {
  const lines = JSON.parse(readFileSync(new URL("./reasons.json", import.meta.url), "utf8")) as string[];
  it("all have a Romanian translation", () => {
    expect(lines.length).toBeGreaterThan(10);
    for (const line of lines) {
      setLanguage("en", "en");
      const english = reason(line);
      setLanguage("ro", "ro");
      expect(reason(line), line).not.toBe(english);
    }
  });
});
