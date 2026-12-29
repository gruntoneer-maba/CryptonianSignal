/** The bridge to the Python engine and to the phone. In a desktop browser it talks to dev/server.py instead. */
import { Capacitor, registerPlugin, type PluginListenerHandle } from "@capacitor/core";

export interface Device {
  recording: boolean;
  last: number;
  coins: number;
  days: number;
  stalled: boolean;
  notifications: boolean;
  background: boolean;
  watchdog: string;
  mailTo: string;
  mailKey: boolean;
  coinbaseKey: boolean;
  weekly?: { name: string; last?: number; problem?: string } | null;
  version: string;
  build: number;
  language: string;
}

interface Native {
  call(o: { view: string; args: string }): Promise<{ json: string }>;
  device(): Promise<Device>;
  opened(): Promise<{ route?: string }>;
  watch(): Promise<void>;
  setLanguage(o: { language: string }): Promise<void>;
  setRecording(o: { on: boolean }): Promise<void>;
  askNotifications(): Promise<void>;
  askBackground(): Promise<void>;
  setWatchdog(o: { url: string }): Promise<{ ok: boolean }>;
  setMail(o: { to: string; key?: string }): Promise<void>;
  testMail(): Promise<{ code: string }>;
  testAlert(): Promise<void>;
  connectAccount(o: { text: string }): Promise<{ code: string }>;
  refreshAccount(): Promise<{ code: string }>;
  checkCoin(o: { coin: string }): Promise<{ code: string }>;
  readVolumes(): Promise<{ code: string }>;
  disconnectAccount(): Promise<void>;
  saveRecording(): Promise<{ saved: boolean }>;
  saveFile(o: { name: string; data: string }): Promise<{ saved: boolean }>;
  /** Asks for the folder and writes the first backup. Nothing changes if the owner chooses none. */
  weeklyOn(o: { key: string; salt: string; rounds: number }): Promise<{ chosen: boolean; code: string }>;
  weeklyNow(): Promise<{ code: string }>;
  weeklyOff(): Promise<void>;
  openFile(): Promise<{ data?: string }>;
  browse(o: { url: string }): Promise<void>;
  addListener(event: "changed", f: () => void): Promise<PluginListenerHandle>;
}

export class EngineError extends Error {}

async function post(name: string, args: unknown): Promise<any> {
  const r = await fetch("/engine/" + name, { method: "POST", body: JSON.stringify(args ?? {}) });
  if (!r.ok) throw new Error("the development server answered " + r.status);
  return r.json();
}

const browser = new Proxy({} as Native, {
  get: (_, name: string) => (name === "addListener" ? async () => ({ remove: async () => {} }) : (args: unknown) => post(name, args)),
});

export const native: Native = Capacitor.isNativePlatform() ? registerPlugin<Native>("Engine") : browser;

/** Ask the engine for a view. A known problem arrives as an EngineError whose message is a code. */
export async function ask<T = any>(view: string, args: Record<string, unknown> = {}): Promise<T> {
  const { json } = await native.call({ view, args: JSON.stringify(args) });
  const reply = JSON.parse(json);
  if (reply && typeof reply === "object" && "error" in reply) throw new EngineError(reply.error);
  return reply as T;
}
