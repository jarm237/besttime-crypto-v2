import { describe, expect, it } from "vitest";
import { buildPositionPayload, EXECUTION_COST_FIELDS } from "./localPositionInput";
import type { PositionDraft } from "./localPositionInput";

const market = {
  venue: "binance_um" as const, instrument_type: "usd_m_perpetual" as const,
  symbol: "BTCUSDT", horizon: "24H" as const, max_age_seconds: 900,
};

function draft(extra: Partial<PositionDraft> = {}): PositionDraft {
  return {
    side: "LONG", entry: "45957.3", quantity: "0.01", stop: "44800",
    target: "48300", collateral: "100", marginModel: "isolated",
    maintenanceMarginBps: "", feeReserve: "", accountEquity: "",
    markPriceConvention: "", costsBps: {}, ...extra,
  };
}

describe("P4 explicit hypothetical position contract", () => {
  it("preserves Entry from the user rather than the BTC snapshot", () => {
    const request = buildPositionPayload(market, draft());
    expect(request.position.entry_price).toBe(45957.3);
    expect(request.position.stop_loss_price).toBe(44800);
    expect(request.position.quantity_base).toBe(0.01);
    expect(request.position.collateral_amount).toBe(100);
    expect(request.position.collateral_currency).toBe("USDT");
    expect(request).not.toHaveProperty("as_of_utc");
    expect(request).not.toHaveProperty("cost_assumptions");
    expect(request.position).not.toHaveProperty("maintenance_margin_rate");
    expect(request.position).not.toHaveProperty("mark_price_convention");
  });

  it("converts 4 bps to 0.0004 and keeps missing fields unavailable", () => {
    const req = buildPositionPayload(market, draft({
      costsBps: { entry_fee_rate: "4" },
    }));
    expect(req.cost_assumptions).toEqual({ entry_fee_rate: 0.0004 });
    expect(req.cost_assumptions).not.toHaveProperty("sl_exit_fee_rate");
    expect(req.cost_assumptions).not.toHaveProperty("half_spread_rate");
  });

  it("passes complete SL/TP execution assumptions without fabricated defaults", () => {
    const costsBps = Object.fromEntries(
      EXECUTION_COST_FIELDS.map(({ key }, index) => [key, String(index + 1)]),
    );
    const req = buildPositionPayload(market, draft({
      costsBps,
      maintenanceMarginBps: "40",
      feeReserve: "1.5",
      markPriceConvention: "USER_SUPPLIED_MARK_PRICE",
      accountEquity: "150",
    }));
    expect(req.cost_assumptions).toEqual({
      entry_fee_rate: 0.0001,
      sl_exit_fee_rate: 0.0002,
      tp_exit_fee_rate: 0.0003,
      entry_slippage_rate: 0.0004,
      sl_exit_slippage_rate: 0.0005,
      tp_exit_slippage_rate: 0.0006,
      half_spread_rate: 0.0007,
      liquidation_fee_rate: 0.0008,
    });
    expect(req.position.maintenance_margin_rate).toBe(0.004);
    expect(req.position.fee_reserve_amount).toBe(1.5);
    expect(req.position.account_equity_total).toBe(150);
    expect(req.position.mark_price_convention).toBe("USER_SUPPLIED_MARK_PRICE");
  });

  it("recognizes explicit 0 but never treats a blank string as zero", () => {
    const req = buildPositionPayload(market, draft({
      maintenanceMarginBps: "0",
      costsBps: {
        entry_fee_rate: "0", sl_exit_fee_rate: "", tp_exit_fee_rate: "0",
        entry_slippage_rate: "0", sl_exit_slippage_rate: "0",
        tp_exit_slippage_rate: "0", half_spread_rate: "0",
      },
    }));
    expect(req.position.maintenance_margin_rate).toBe(0);
    expect(req.cost_assumptions?.entry_fee_rate).toBe(0);
    expect(req.cost_assumptions?.tp_exit_fee_rate).toBe(0);
    expect(req.cost_assumptions).not.toHaveProperty("sl_exit_fee_rate");
  });

  it("rejects invalid Entry, size and out-of-range bps without a POST", () => {
    expect(() => buildPositionPayload(market, draft({ entry: "" }))).toThrow();
    expect(() => buildPositionPayload(market, draft({ quantity: "0" }))).toThrow();
    expect(() => buildPositionPayload(market, draft({ stop: "-1" }))).toThrow();
    expect(() => buildPositionPayload(market, draft({
      costsBps: { entry_fee_rate: "10001" },
    }))).toThrow();
    expect(() => buildPositionPayload(market, draft({
      costsBps: { entry_fee_rate: "NaN" },
    }))).toThrow();
  });

  it("spot uses cash_spot and inverse COIN-M collateral keeps BTC units", () => {
    const spot = buildPositionPayload({
      ...market, venue: "binance_spot", instrument_type: "spot",
    }, draft());
    expect(spot.position.margin_model).toBe("cash_spot");
    expect(spot.position.collateral_currency).toBe("USDT");
    const inverse = buildPositionPayload({
      ...market, venue: "binance_coinm", instrument_type: "coin_m_delivery",
    }, draft({ collateral: "0.01" }));
    expect(inverse.position.collateral_currency).toBe("BTC");
  });
});
