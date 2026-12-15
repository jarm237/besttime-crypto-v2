import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { ReportView } from "./ReportView";
import { parseRiskWebBundle } from "../types/riskContract";
import type { RiskWebBundle } from "../types/riskContract";

function makeBundle(): RiskWebBundle {
  const instrument = { venue: "binance_um", instrument_type: "usd_m_perpetual", symbol: "BTCUSDT" };
  const summary = {
    snapshot_digest: "snap_test", instrument, as_of_utc: "2026-11-30T00:00:00Z",
    reference_price: 59983.7, freshness_status: "FRESH", data_provenance: "HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
    historical_replay_mode: true, coverage_ratio: 1, missing_bars: 0,
  };
  const governance = {
    product_mode: "RISK_INTELLIGENCE_DESCRIPTIVE_ONLY",
    opportunity_status: "NO_VALIDATED_OPPORTUNITY",
    buy_sell_hold_signal: "DISABLED", live_trading: "DISABLED",
    har_rv_forward_outcomes_accessed: false, db_write_performed: false,
  };
  const metric = (value: number, status = "VALID") => ({
    value, status, unit: "fraction_return", horizon: "24H",
    coverage: "unit_fixture", value_role: "HISTORICAL_DESCRIPTION", caveats: [],
  });
  const block = (data: unknown, status = "VALID") => ({
    status, data, dependencies: {}, caveats: [], abstention_reasons: [],
  });
  const base = {
    schema_version: "besttime-p2-risk-intelligence-v1.0", code_version: "test-revision",
    as_of_utc: summary.as_of_utc, instrument, horizon: "24H", snapshot_digest: "snap_test",
    overall_validity: "VALID", assessment_scope: "MARKET_LINKED",
    opportunity_status: "NO_VALIDATED_OPPORTUNITY", snapshot_summary: summary,
    caveats: [], abstention_reasons: [], governance,
  };
  const brief = {
    ...base, request_digest: "req_mrb",
    realized_volatility_block: block({
      realized_vol_annualized_pct: metric(54.0685),
      historical_rv_percentile_context: { status: "VALID", current_rv_percentile_rank: metric(80.27) },
    }),
    historical_excursion_block: block({
      distributions: {
        max_up_excursion: { p50: metric(0.011), p90: metric(0.0354) },
        max_down_excursion: { p50: metric(0.0132), p90: metric(0.0391) },
      },
    }),
    ewma_reference_block: block({}, "BASELINE_ONLY"),
    derivatives_context_block: block({
      funding_status: "INSUFFICIENT_DATA",
      availability_caveats: ["MISSING_AVAILABILITY_TIMESTAMP"],
      mark_index_basis_bps: metric(0, "INSUFFICIENT_DATA"),
    }, "INSUFFICIENT_DATA"),
  };
  const stress = {
    ...base, request_digest: "req_sg",
    stress_grid_block: block({
      rows: [
        { shock_pct: -10, shocked_price: 53985.33, shock_fraction: -0.1, direction: "DOWNWARD", historical_exceedance: { status: "VALID", numerator: 2, denominator: 365, frequency: .005 } },
        { shock_pct: 10, shocked_price: 65982.07, shock_fraction: 0.1, direction: "UPWARD", historical_exceedance: { status: "VALID", numerator: 1, denominator: 365, frequency: .003 } },
      ],
    }),
    historical_anchors_block: block({}),
  };
  return {
    bundle_schema_version: "besttime-p3-web-bundle-v1",
    as_of_utc: summary.as_of_utc,
    instrument,
    horizon: "24H",
    snapshot_digest: "snap_test",
    code_version: "test-revision",
    request_digests: { market_brief: "req_mrb", stress_grid: "req_sg", position_review: null },
    display_state: "HISTORICAL_REPLAY",
    opportunity_status: "NO_VALIDATED_OPPORTUNITY",
    live_trading: "DISABLED",
    market_brief: brief, stress_grid: stress, position_review: null,
  } as unknown as RiskWebBundle;
}

function markup(bundle: RiskWebBundle): string {
  return renderToStaticMarkup(createElement(ReportView, {
    bundle, rawText: JSON.stringify(bundle), source: "local-test.json",
  }));
}

describe("Web UI đọc số liệu P2 đã tính sẵn", () => {
  it("hiển thị số đã có, trạng thái lịch sử và không tự khuyến nghị giao dịch", () => {
    const bundle = parseRiskWebBundle(makeBundle());
    const html = markup(bundle);
    expect(html).toContain("Dữ liệu lịch sử");
    expect(html).toContain("59.983,70");
    expect(html).toContain("Cao hơn khoảng 80,27%");
    expect(html).toContain("2 / 365 giai đoạn");
    expect(html).toContain("không");
    expect(html).toContain("đề xuất mua hoặc bán");
    expect(html).toContain("Xem chi tiết dữ liệu");
    expect(html).toContain("Chưa có thông tin vị thế");
  });
  it("dữ liệu cũ không hiển thị giá và bảng sốc giá như hợp lệ", () => {
    const bundle = makeBundle();
    const stale = {
      ...bundle, display_state: "STALE",
      market_brief: {
        ...bundle.market_brief, overall_validity: "INSUFFICIENT_DATA",
        snapshot_summary: { ...bundle.market_brief.snapshot_summary, freshness_status: "STALE", reference_price: null },
      },
      stress_grid: {
        ...bundle.stress_grid,
        snapshot_summary: { ...bundle.stress_grid.snapshot_summary, freshness_status: "STALE", reference_price: null },
      },
    } as unknown as RiskWebBundle;
    const html = markup(stale);
    expect(html).toContain("Dữ liệu đã cũ");
    expect(html).toContain("Không có giá hợp lệ");
    expect(html).not.toContain("53.985,33");
    expect(html).not.toContain("59.983,70");
  });
  it("từ chối dữ liệu lạ và các trường khuyến nghị bị cấm", () => {
    const bundle = makeBundle();
    expect(() => parseRiskWebBundle({ ...bundle, live_trading: "ENABLED" })).toThrow();
    expect(() => parseRiskWebBundle({
      ...bundle,
      market_brief: { ...bundle.market_brief, recommended_side: "LONG" },
    })).toThrow();
    expect(() => parseRiskWebBundle({
      ...bundle,
      stress_grid: { ...bundle.stress_grid, snapshot_digest: "another" },
    })).toThrow();
  });
  it("không biến số 0 thiếu dữ liệu thành giá trị hợp lệ", () => {
    const bundle = makeBundle();
    const wrong = {
      ...bundle, market_brief: {
        ...bundle.market_brief, realized_volatility_block: {
          ...bundle.market_brief.realized_volatility_block,
          data: {
            realized_vol_annualized_pct: { value: 0, status: "INSUFFICIENT_DATA" },
            historical_rv_percentile_context: {
              status: "INSUFFICIENT_DATA",
              current_rv_percentile_rank: { value: 0, status: "INSUFFICIENT_DATA" },
            },
          },
        },
      },
    } as unknown as RiskWebBundle;
    const html = markup(wrong);
    expect(html).toContain("Chưa đủ dữ liệu");
    expect(html).not.toContain("Cao hơn khoảng 0%");
  });
});
