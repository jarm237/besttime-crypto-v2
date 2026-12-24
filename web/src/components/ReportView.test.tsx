import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { ReportView } from "./ReportView";
import { parseRiskWebBundle } from "../types/riskContract";
import type { RiskWebBundle, HistoricalArchiveContext } from "../types/riskContract";
import { HistoricalContextView } from "./HistoricalContextView";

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

function withPositionReview(options: { funding: "valid" | "missing"; costs: "complete" | "partial"; liq: "warning" | "unknown" }): RiskWebBundle {
  const base = makeBundle();
  const metric = (value: number | null, status: "VALID" | "INSUFFICIENT_DATA" = "VALID") => ({
    value, status, unit: "quote_currency", horizon: "24H", coverage: "unit_fixture",
    value_role: "DETERMINISTIC_SCENARIO", caveats: [],
  });
  const netComplete = options.costs === "complete";
  const fundingValid = options.funding === "valid";
  const details = {
    status: "VALID",
    dependencies: {},
    caveats: [],
    abstention_reasons: [],
    data: {
      modeled_loss_if_filled_at_sl: {
        status: "VALID",
        gross_loss_amount: metric(2000),
        net_loss_ex_funding_amount: metric(2088.4),
        net_loss_complete_cost_adjusted_ex_funding: metric(
          netComplete ? 2088.4 : null,
          netComplete ? "VALID" : "INSUFFICIENT_DATA",
        ),
        net_loss_funding_adjusted_amount: metric(
          fundingValid ? 2090.2 : null,
          fundingValid ? "VALID" : "INSUFFICIENT_DATA",
        ),
      },
      execution_cost_burden: {
        status: "VALID",
        complete_cost_adjusted_status: netComplete ? "VALID" : "INSUFFICIENT_DATA",
        cost_completeness: netComplete ? "COMPLETE_EXPLICIT_COSTS" : "FEE_ONLY_MISSING_SLIPPAGE_OR_SPREAD",
        entry_cost: 42,
        sl_exit_cost: 46.4,
        sl_branch_total_cost: 88.4,
        sl_cost_pct_of_gross_sl_loss: 4.42,
        declared_rates_bps: {
          entry_fee_bps: 4,
          sl_exit_fee_bps: 4,
          tp_exit_fee_bps: 4,
          entry_slippage_bps: netComplete ? 2 : null,
          sl_exit_slippage_bps: netComplete ? 3 : null,
          tp_exit_slippage_bps: netComplete ? 1 : null,
          half_spread_bps: netComplete ? 1 : null,
        },
      },
      funding_adjusted_sensitivity: {
        status: fundingValid ? "VALID" : "INSUFFICIENT_DATA",
        source: fundingValid ? "OBSERVED_RECENT_FUNDING_SENSITIVITY_ONLY" : undefined,
      },
      liquidation_before_sl_warning: {
        status: options.liq === "warning" ? "VALID" : "INSUFFICIENT_DATA",
        warning_triggered: options.liq === "warning" ? true : null,
        estimated_liquidation_price: options.liq === "warning" ? 59_000 : null,
        stop_loss_price: 58_000,
      },
    },
  };
  const positionReview = {
    ...base.market_brief,
    request_digest: "req_pos",
    decision_origin: "HYPOTHETICAL_USER_PLAN",
    decision_origin_caveat: "USER_DECLARED_DECISION_ORIGIN_NOT_VERIFIED_ALPHA",
    position_risk_review_block: details,
    side_specific_adverse_excursion_block: { status: "INSUFFICIENT_DATA", dependencies: {}, data: {}, caveats: [], abstention_reasons: [] },
    p1_scenario_geometry_block: { status: "VALID", dependencies: {}, data: {}, caveats: [], abstention_reasons: [] },
  };
  return {
    ...base,
    display_state: "OBSERVED_AT_AS_OF",
    request_digests: { ...base.request_digests, position_review: "req_pos" },
    position_review: positionReview,
  } as RiskWebBundle;
}

describe("FT-02: chi phí và funding chỉ được đọc từ Python", () => {
  it("hiển thị phí vào/ra, tổng chi phí, bps, tỷ trọng và cảnh báo thanh lý đúng JSON", () => {
    const bundle = parseRiskWebBundle(withPositionReview({funding:"valid", costs:"complete", liq:"warning"}));
    const html = markup(bundle);
    expect(html).toContain("Chi phí thoát tại SL");
    expect(html).toContain("42 USDT");
    expect(html).toContain("46,4 USDT");
    expect(html).toContain("88,4 USDT");
    expect(html).toContain("4,42%");
    expect(html).toContain("2 bps");
    expect(html).toContain("Phí vào vị thế");
    expect(html).toContain("Trượt giá tại TP");
    expect(html).toContain("2.088,4 USDT");
    expect(html).toContain("2.090,2 USDT");
    expect(html).toContain("59.000 USDT");
    expect(html).toContain("Cảnh báo về vị thế");
  });
  it("thiếu funding: hiển thị lỗ trước funding, không ngầm thay funding bằng 0", () => {
    const html = markup(withPositionReview({funding:"missing", costs:"complete", liq:"unknown"}));
    expect(html).toContain("2.088,4 USDT");
    expect(html).toContain("Thiếu funding hợp lệ");
    expect(html).toContain("không mặc định funding bằng 0");
    expect(html).not.toContain("2.090,2 USDT");
    expect(html).toContain("Chưa đủ dữ liệu để so sánh giá thanh lý");
  });
  it("thiếu trượt giá: giữ trạng thái chi phí chưa đầy đủ, không dùng net-loss như đầy đủ", () => {
    const html = markup(withPositionReview({funding:"valid", costs:"partial", liq:"unknown"}));
    expect(html).toContain("Chỉ có một phần giả định chi phí");
    expect(html).toContain("Chưa đủ giả định để xác nhận tổng chi phí");
    expect(html).not.toContain("2.090,2 USDT");
    expect(html).toContain("Chưa có số liệu");
  });
});

describe("P4 giá tham chiếu và Entry là hai giá trị độc lập", () => {
  it("hiển thị đúng Entry 45957.3 và giá Native-PIT 45101.1 thay vì dùng lẫn", () => {
    const base = withPositionReview({ funding: "valid", costs: "complete", liq: "unknown" });
    const review = base.position_review!;
    const bundle = {
      ...base,
      market_brief: {
        ...base.market_brief,
        snapshot_summary: {
          ...base.market_brief.snapshot_summary,
          reference_price: 45101.1,
          freshness_status: "FRESH",
        },
      },
      position_review: {
        ...review,
        position_risk_review_block: {
          ...review.position_risk_review_block,
          data: {
            ...review.position_risk_review_block.data,
            position_summary: {
              entry_price_quote: 45957.3,
              quantity_base: 0.01,
              side_for_calculation_only: "LONG",
              entry_price_provenance: "USER_SUPPLIED_HYPOTHETICAL_NOT_OBSERVED_MARKET_PRICE",
            },
          },
        },
      },
    } as RiskWebBundle;
    const html = markup(bundle);
    expect(html).toContain("Giá vào do bạn nhập (Entry)");
    expect(html).toContain("Giá tham chiếu từ Native-PIT");
    expect(html).toContain("45.957,3");
    expect(html).toContain("45.101,10");
    expect(html).toContain("Entry giả định khác giá tham chiếu");
  });
});


function withPinnedHistoricalContext() {
  const b = makeBundle();
  return {
    ...b,
    historical_context: {
      schema_version: "besttime-p5-c2-historical-context-v1",
      status: "AVAILABLE", reason_code: "NONE",
      assessment_kind: "RETROSPECTIVE_DESCRIPTIVE_NOT_PIT",
      archive_cutoff_ms: Date.UTC(2026, 11, 21),
      window_start_ms: Date.UTC(2026, 10, 1),
      window_end_ms: Date.UTC(2026, 11, 21) - 1,
      archive_as_of_ms: Date.UTC(2026, 11, 21),
      native_snapshot_as_of_ms: Date.UTC(2026, 11, 23, 18, 2),
      native_last_closed_end_exclusive_ms: null,
      lag_minutes_vs_native: null,
      lag_minutes_vs_request: 3962,
      source_count: 21,
      generation_id: "fixture-seal",
      provenance_tier: "ARCHIVE_CHECKSUM_VERIFIED_RECONSTRUCTED",
      source_presence_counts: {},
      source_presence_unassessed_count: 14400,
      verification_status_counts: { UNVERIFIED: 14400 },
      archive_integrity_counts: { CHECKSUM_VERIFIED: 14400 },
      source_scope_counts: { IN_B2_TESTED_DATES: 3744, OUTSIDE_B2_TESTED_DATES: 10656 },
      b2_per_bar_direct_match_count: null,
      historical_first_seen_utc: null,
      horizon: "24H",
      metrics: {
        archive_input_bar_count: 14400,
        metric_window_bar_count: 8641,
        metric_window_missing_bars: 0,
        trailing_contiguous_bars: 14400,
        warmup_bar_count: 5712,
        pre_window_loaded_bar_count: 5759,
        unused_initial_5m_return_count: 47,
        realized_volatility: { status: "VALID" },
        ewma: { status: "BASELINE_ONLY" },
        ewma_input_sensitivity: {
          full_input_unrounded_ann_vol_pct: 79.22023876310014,
          short_input_unrounded_ann_vol_pct: 90.6915747922682,
          unrounded_difference_percentage_points: -11.471336029168057,
          shared_trailing_4h_block_mismatch_count: 0,
        },
        historical_excursion: {
          status: "VALID", effective_non_overlapping_count: 49,
        },
      },
      live_trading: "DISABLED",
    },
  };
}

describe("P5-C2: lịch sử archive phải tách khỏi Native-PIT hiện tại", () => {
  it("render 50D vs 30D, thời điểm archive, lag và provenance bảo thủ", () => {
    const bundle = parseRiskWebBundle(withPinnedHistoricalContext());
    const html = markup(bundle);
    expect(html).toContain("Ngữ cảnh lịch sử");
    expect(html).toContain("21/12/2026");
    expect(html).toContain("79,22%");
    expect(html).toContain("90,69%");
    expect(html).toContain("-11,47 điểm %");
    expect(html).toContain("BASELINE_ONLY");
    expect(html).toContain("49 mẫu độc lập");
    expect(html).not.toContain("49/20");
    expect(html).toContain("3.744");
    expect(html).toContain("10.656");
    expect(html).toContain("908 nến archive-only");
    expect(html).toContain("không đối chiếu receipt Native-PIT");
  });

  it("không nâng 72H lịch sử từ 16 lên đủ mẫu", () => {
    const base = withPinnedHistoricalContext();
    const c = base.historical_context;
    const report = {
      ...c, status: "PARTIAL", reason_code: "INSUFFICIENT_MATURED_WINDOWS",
      horizon: "72H",
      metrics: {
        ...c.metrics,
        historical_excursion: { status: "INSUFFICIENT_DATA", effective_non_overlapping_count: 16 },
      },
    };
    // Direct component test: the synthetic P3 bundle is fixed to 24H.
    const html = renderToStaticMarkup(
      createElement(HistoricalContextView, { context: report as unknown as HistoricalArchiveContext }),
    );
    expect(html).toContain("16/20");
    expect(html).toContain("Chưa đủ 20 mẫu độc lập");
  });

  it("từ chối archive không sẵn sàng nhưng vẫn chèn số và direct Native claim", () => {
    const base = withPinnedHistoricalContext();
    expect(() => parseRiskWebBundle({
      ...base,
      historical_context: {
        ...base.historical_context, status: "INVALID_ARCHIVE",
      },
    })).toThrow();
    expect(() => parseRiskWebBundle({
      ...base, historical_context: {
        ...base.historical_context, b2_per_bar_direct_match_count: 2836,
      },
    })).toThrow();
    expect(() => parseRiskWebBundle({
      ...base, historical_context: {
        ...base.historical_context, archive_as_of_ms: Date.UTC(2026, 11, 23),
      },
    })).toThrow();
  });
});
