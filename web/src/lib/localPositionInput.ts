/** Explicit user-entered P4 position assumptions. No market-derived defaults. */
import type { LocalPosition, LocalSelection, PositionInput } from "./localApi";

export const EXECUTION_COST_FIELDS = [
  { key: "entry_fee_rate", label: "Phí vào vị thế (bps)" },
  { key: "sl_exit_fee_rate", label: "Phí thoát tại SL (bps)" },
  { key: "tp_exit_fee_rate", label: "Phí thoát tại TP (bps)" },
  { key: "entry_slippage_rate", label: "Trượt giá khi vào (bps)" },
  { key: "sl_exit_slippage_rate", label: "Trượt giá tại SL (bps)" },
  { key: "tp_exit_slippage_rate", label: "Trượt giá tại TP (bps)" },
  { key: "half_spread_rate", label: "Nửa chênh lệch giá mua/bán (bps)" },
  { key: "liquidation_fee_rate", label: "Phí thanh lý giả định (bps)" },
] as const;

export type CostRateKey = typeof EXECUTION_COST_FIELDS[number]["key"];

export interface PositionDraft {
  side: LocalPosition["side"];
  entry: string;
  quantity: string;
  stop: string;
  target: string;
  collateral: string;
  marginModel: "isolated" | "cross" | "portfolio";
  maintenanceMarginBps: string;
  feeReserve: string;
  accountEquity: string;
  markPriceConvention: string;
  costsBps: Partial<Record<CostRateKey, string>>;
}

function strictNumber(raw: string, label: string, min: number, max: number): number {
  if (!raw.trim()) throw new Error("Thiếu " + label + ".");
  const number = Number(raw);
  if (!Number.isFinite(number) || number < min || number > max) {
    throw new Error(label + " phải là số từ " + min + " đến " + max + ".");
  }
  return number;
}

function optionalNumber(raw: string, label: string, min: number, max: number): number | undefined {
  return raw.trim() === "" ? undefined : strictNumber(raw, label, min, max);
}

function optionalBps(raw: string, label: string): number | undefined {
  const value = optionalNumber(raw, label, 0, 10_000);
  return value === undefined ? undefined : value / 10_000;
}

/** Maps only declared assumptions. Zero is explicit; empty is unavailable. */
export function buildPositionPayload(selection: LocalSelection, draft: PositionDraft): PositionInput {
  const entry = strictNumber(draft.entry, "giá vào giả định", Number.MIN_VALUE, 1e15);
  const quantity = strictNumber(draft.quantity, "khối lượng cơ sở", Number.MIN_VALUE, 1e12);
  const position: LocalPosition = {
    side: draft.side,
    entry_price: entry,
    quantity_base: quantity,
    margin_model: selection.instrument_type === "spot" ? "cash_spot" : draft.marginModel,
  };

  const stop = optionalNumber(draft.stop, "giá dừng lỗ", Number.MIN_VALUE, 1e15);
  const target = optionalNumber(draft.target, "giá chốt lời", Number.MIN_VALUE, 1e15);
  const collateral = optionalNumber(draft.collateral, "ký quỹ", 0, 1e15);
  const maintenance = optionalBps(draft.maintenanceMarginBps, "tỷ lệ duy trì ký quỹ (bps)");
  const feeReserve = optionalNumber(draft.feeReserve, "dự phòng phí thanh lý", 0, 1e15);
  const accountEquity = optionalNumber(draft.accountEquity, "tổng tài sản ký quỹ", 0, 1e15);

  if (stop !== undefined) position.stop_loss_price = stop;
  if (target !== undefined) position.take_profit_price = target;
  if (collateral !== undefined) {
    position.collateral_amount = collateral;
    position.collateral_currency = selection.instrument_type === "coin_m_delivery" ? "BTC" : "USDT";
  }
  if (maintenance !== undefined) position.maintenance_margin_rate = maintenance;
  if (feeReserve !== undefined) position.fee_reserve_amount = feeReserve;
  if (accountEquity !== undefined) position.account_equity_total = accountEquity;
  const markConvention = draft.markPriceConvention.trim();
  if (markConvention.length > 128) throw new Error("Quy ước mark price quá dài.");
  if (markConvention) position.mark_price_convention = markConvention;

  const costs: Partial<Record<CostRateKey, number>> = {};
  for (const { key, label } of EXECUTION_COST_FIELDS) {
    const rate = optionalBps(draft.costsBps[key] ?? "", label);
    if (rate !== undefined) costs[key] = rate;
  }
  return {
    ...selection,
    decision_origin: "HYPOTHETICAL_USER_PLAN",
    position,
    ...(Object.keys(costs).length ? { cost_assumptions: costs } : {}),
  };
}
