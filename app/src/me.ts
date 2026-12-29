/** The phone's state and the owner's settings, needed by most screens. */
import { createContext } from "preact";
import { useContext } from "preact/hooks";
import type { Device } from "./engine";

export interface Values {
  equity_eur: number | null; risk_per_trade: number; max_leverage: number; daily_loss: number; weekly_loss: number; max_drawdown: number; spot_budget_eur: number | null;
  coins: string[]; strategies_off: string[]; quiet: { on: boolean; from: string; to: string }; alert_signals: boolean; alert_warnings: boolean; spikes: boolean; spike_wifi: boolean; spike_rise: number; volume_alerts: boolean; volume_times: number; spike_exit: string;
  language: string; theme: string; motion: boolean; demo: boolean; welcomed: boolean; pending: Record<string, { value: any; at: number }>;
}
export interface Me { device: Device; values: Values; caps: Record<string, number>; coins: string[]; eurusd: { rate: number; ts: number } | null; made_up_eurusd: number; email_problem: string | null }

export const Mine = createContext<Me>(null as unknown as Me);
export const useMe = () => useContext(Mine);
