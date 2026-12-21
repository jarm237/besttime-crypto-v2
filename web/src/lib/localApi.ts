/** P4: opt-in browser client for the local-only Python API. No exchange fetches. */
import { parseRiskWebBundle } from "../types/riskContract";
import type { Horizon, RiskWebBundle } from "../types/riskContract";

export interface LocalSelection {
  venue: "binance_spot" | "binance_um" | "binance_coinm";
  instrument_type: "spot" | "usd_m_perpetual" | "coin_m_delivery";
  symbol: string;
  horizon: Horizon;
  max_age_seconds?: number;
}

export interface LocalResponse {
  bundle: RiskWebBundle;
  rawText: string;
  source: string;
}

export interface LocalPosition {
  side: "LONG" | "SHORT";
  entry_price: number;
  quantity_base?: number;
  stop_loss_price?: number;
  take_profit_price?: number;
  margin_model?: "isolated" | "cross" | "cash_spot" | "portfolio";
  collateral_currency?: string;
  collateral_amount?: number;
  maintenance_margin_rate?: number;
  fee_reserve_amount?: number;
  account_equity_total?: number;
  mark_price_convention?: string;
}

export interface PositionInput extends LocalSelection {
  decision_origin: "HYPOTHETICAL_USER_PLAN";
  position: LocalPosition;
  cost_assumptions?: Record<string, number>;
}

export function apiBase(port: number): string {
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error("Cổng API phải là số nguyên từ 1 đến 65535.");
  }
  return "http://127.0.0.1:" + port + "/api/v1";
}

export function marketQuery(input: LocalSelection): string {
  const params = new URLSearchParams({
    venue: input.venue, instrument_type: input.instrument_type,
    symbol: input.symbol, horizon: input.horizon,
    max_age_seconds: String(input.max_age_seconds ?? 900),
  });
  return params.toString();
}

async function parseLocalResponse(response: Response, source: string): Promise<LocalResponse> {
  const rawText = await response.text();
  if (!response.ok) {
    throw new Error(
      response.status === 503
        ? "API cục bộ hoặc dữ liệu Native-PIT hiện không sẵn sàng."
        : "API cục bộ từ chối yêu cầu (HTTP " + response.status + ").",
    );
  }
  return { bundle: parseRiskWebBundle(JSON.parse(rawText) as unknown), rawText, source };
}

export async function getLocalMarket(
  port: number, selection: LocalSelection, signal?: AbortSignal,
): Promise<LocalResponse> {
  const response = await fetch(apiBase(port) + "/market-risk?" + marketQuery(selection), {
    method: "GET", headers: { Accept: "application/json" },
    signal, cache: "no-store",
  });
  return parseLocalResponse(response, "P4 API cục bộ — Market Risk");
}

export async function postLocalPosition(
  port: number, input: PositionInput, signal?: AbortSignal,
): Promise<LocalResponse> {
  const response = await fetch(apiBase(port) + "/position-review", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(input),
    signal, cache: "no-store",
  });
  return parseLocalResponse(response, "P4 API cục bộ — Position Review");
}
