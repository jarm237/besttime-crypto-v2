/**
 * P3.1 read-only TypeScript contract for the Python-generated Web Bundle.
 * Field names intentionally mirror actual P2 `.to_dict()` JSON on main@8fbe6a8.
 * Do not calculate price moves, PnL, historical percentiles, or liquidation here.
 * Any undefined, null, stale or INSUFFICIENT_DATA metric must be hidden/explained.
 */
export type Horizon = "4H" | "24H" | "72H";
export type InstrumentType = "spot" | "usd_m_perpetual" | "coin_m_delivery";
export type AssessmentStatus = "VALID" | "INSUFFICIENT_DATA" | "BASELINE_ONLY" | "NOT_AUTHORIZED";
export type DataLabel = "HISTORICAL_REPLAY" | "OBSERVED_AT_AS_OF" | "STALE" | "INSUFFICIENT_DATA";
export type AssessmentScope = "MARKET_LINKED" | "HYPOTHETICAL_SCENARIO_ONLY" | "UNAVAILABLE";
export type ValueRole =
  | "HISTORICAL_DESCRIPTION"
  | "MODEL_REFERENCE"
  | "DETERMINISTIC_SCENARIO"
  | "OBSERVATIONAL_TELEMETRY";

export interface InstrumentIdentity {
  readonly venue: string;
  readonly instrument_type: InstrumentType;
  readonly symbol: string;
}

/** Actual output structure returned by the Python `_metric()` helper. */
export interface MetricValue {
  readonly value: number | null;
  readonly unit: string;
  readonly horizon: string;
  readonly coverage: string;
  readonly value_role: ValueRole;
  readonly status: AssessmentStatus;
  readonly caveats: readonly string[];
}

export interface AssessmentBlock<T extends Record<string, unknown> = Record<string, unknown>> {
  readonly status: AssessmentStatus;
  readonly dependencies: Readonly<Record<string, string>>;
  readonly data: Readonly<T>;
  readonly caveats: readonly string[];
  readonly abstention_reasons: readonly string[];
}

export interface SnapshotSummary {
  readonly snapshot_digest: string;
  readonly instrument: InstrumentIdentity;
  readonly as_of_utc: string;
  readonly last_closed_bar_utc: string | null;
  readonly reference_price: number | null;
  readonly reference_price_provenance: string;
  readonly bar_interval_ms: number | null;
  readonly closed_bars_loaded: number;
  readonly source_identities: readonly string[];
  readonly data_provenance: string;
  readonly coverage_ratio: number;
  readonly missing_bars: number;
  readonly is_stale: boolean;
  readonly max_data_age_seconds: number;
  readonly freshness_status: "FRESH" | "STALE" | "MISSING";
  readonly historical_replay_mode: boolean;
  readonly rejected_future_or_incomplete_bars: number;
  readonly rejected_post_cutoff_bars: number;
}

export interface P2Governance {
  readonly product_mode: string;
  readonly opportunity_status: "NO_VALIDATED_OPPORTUNITY";
  readonly buy_sell_hold_signal: "DISABLED";
  readonly live_trading: "DISABLED";
  readonly har_rv_forward_outcomes_accessed: false;
  readonly db_write_performed: false;
  readonly [key: string]: unknown;
}

export interface P2ReportBase {
  readonly schema_version: "besttime-p2-risk-intelligence-v1.0";
  readonly code_version: string;
  readonly request_digest: string;
  readonly snapshot_digest: string;
  readonly as_of_utc: string;
  readonly instrument: InstrumentIdentity;
  readonly horizon: Horizon;
  readonly overall_validity: AssessmentStatus;
  readonly assessment_scope: AssessmentScope;
  readonly opportunity_status: "NO_VALIDATED_OPPORTUNITY";
  readonly snapshot_summary: SnapshotSummary;
  readonly caveats: readonly string[];
  readonly abstention_reasons: readonly string[];
  readonly governance: P2Governance;
}

export interface Quantiles {
  readonly p50?: MetricValue;
  readonly p75?: MetricValue;
  readonly p90?: MetricValue;
  readonly p95?: MetricValue;
  readonly mean?: MetricValue;
}

export interface RealizedVolatilityData extends Record<string, unknown> {
  readonly realized_vol_annualized_pct?: MetricValue;
  readonly historical_rv_percentile_context?: {
    readonly status: AssessmentStatus;
    readonly effective_non_overlapping_count?: number;
    readonly current_rv_percentile_rank?: MetricValue;
    readonly historical_rv_percentiles?: Readonly<Record<string, MetricValue>>;
    readonly reason?: string;
  };
}

export interface HistoricalExcursionData extends Record<string, unknown> {
  readonly effective_non_overlapping_count?: number;
  readonly historical_period_start_utc?: string;
  readonly historical_period_end_utc?: string;
  readonly distributions?: {
    readonly max_up_excursion?: Quantiles;
    readonly max_down_excursion?: Quantiles;
    readonly abs_terminal_return?: Quantiles;
    readonly max_abs_excursion?: Quantiles;
  };
  readonly reason?: string;
}

export interface DerivativesContextData extends Record<string, unknown> {
  readonly funding_status?: AssessmentStatus;
  readonly latest_funding_bps_per_8h?: MetricValue;
  readonly latest_funding_rate_per_8h?: MetricValue;
  readonly mark_index_basis_bps?: MetricValue;
  readonly open_interest_base?: MetricValue;
  readonly dvol_30d_pct?: MetricValue;
  readonly raw_telemetry_availability_status?: AssessmentStatus;
  readonly availability_caveats?: readonly string[];
}

export interface MarketBriefReport extends P2ReportBase {
  readonly realized_volatility_block: AssessmentBlock<RealizedVolatilityData>;
  readonly historical_excursion_block: AssessmentBlock<HistoricalExcursionData>;
  readonly ewma_reference_block: AssessmentBlock;
  readonly derivatives_context_block: AssessmentBlock<DerivativesContextData>;
}

export interface HistoricalExceedance {
  readonly status: AssessmentStatus;
  readonly semantic_label?: "HISTORICAL_EXCURSION_EXCEEDANCE";
  readonly direction?: "UPWARD" | "DOWNWARD";
  readonly numerator?: number;
  readonly denominator?: number;
  readonly frequency?: number;
  readonly observation_window_start_utc?: string;
  readonly observation_window_end_utc?: string;
  readonly caveats?: readonly string[];
  readonly reason?: string;
}

export interface ShockRow {
  readonly shock_fraction: number;
  readonly shock_pct: number;
  readonly direction: "UPWARD" | "DOWNWARD";
  readonly shocked_price: number;
  readonly historical_exceedance: HistoricalExceedance;
  readonly hypothetical_long: Readonly<Record<string, unknown>> | null;
  readonly hypothetical_short: Readonly<Record<string, unknown>> | null;
}

export interface StressGridData extends Record<string, unknown> {
  readonly direction_neutral?: boolean;
  readonly reference_price?: number;
  readonly reference_notional_supplied?: number | null;
  readonly rows?: readonly ShockRow[];
  readonly liquidation_summary?: Readonly<Record<string, unknown>>;
}

export interface StressGridReport extends P2ReportBase {
  readonly stress_grid_block: AssessmentBlock<StressGridData>;
  readonly historical_anchors_block: AssessmentBlock;
}

export interface ModeledLossAtStop extends Record<string, unknown> {
  readonly status: AssessmentStatus;
  readonly gross_loss_amount?: MetricValue;
  readonly net_loss_ex_funding_amount?: MetricValue;
  readonly net_loss_complete_cost_adjusted_ex_funding?: MetricValue;
  readonly net_loss_funding_adjusted_amount?: MetricValue;
}

export interface ExecutionRatesBps {
  readonly entry_fee_bps?: number | null;
  readonly sl_exit_fee_bps?: number | null;
  readonly tp_exit_fee_bps?: number | null;
  readonly entry_slippage_bps?: number | null;
  readonly sl_exit_slippage_bps?: number | null;
  readonly tp_exit_slippage_bps?: number | null;
  readonly half_spread_bps?: number | null;
}
export interface ExecutionCostBurden {
  readonly status: AssessmentStatus;
  readonly complete_cost_adjusted_status?: AssessmentStatus;
  readonly cost_completeness?: string;
  readonly missing_cost_components?: readonly string[];
  /** P2 Python-calculated values: UI NEVER derives cost from rates or price. */
  readonly entry_cost?: number | null;
  readonly sl_exit_cost?: number | null;
  readonly sl_branch_total_cost?: number | null;
  /** Already in percentage points (not a fractional rate). */
  readonly sl_cost_pct_of_gross_sl_loss?: number | null;
  /** Rates multiplied by 10000 by P2 Python, NOT React. */
  readonly declared_rates_bps?: ExecutionRatesBps;
}
export interface FundingSensitivity {
  readonly status: AssessmentStatus;
  readonly applicability?: string;
  readonly source?: string;
  readonly reason?: string;
  readonly signed_cost_fraction_of_entry_notional?: number | null;
}
export interface PositionReviewData extends Record<string, unknown> {
  readonly decision_origin?: string;
  readonly position_summary?: {
    readonly entry_price_quote?: number;
    readonly quantity_base?: number;
    readonly entry_price_provenance?: string;
    readonly side_for_calculation_only?: string;
    readonly initial_margin_quote?: number | null;
  };
  readonly modeled_loss_if_filled_at_sl?: ModeledLossAtStop;
  readonly risk_budget_utilization?: Readonly<Record<string, unknown>>;
  readonly execution_cost_burden?: ExecutionCostBurden;
  readonly funding_adjusted_sensitivity?: FundingSensitivity;
  readonly liquidation_boundary?: {
    readonly status?: AssessmentStatus;
    readonly estimated_liquidation_price?: MetricValue | null;
    readonly boundary_exists_in_positive_price_space?: boolean | null;
  };
  readonly liquidation_before_sl_warning?: {
    readonly status: AssessmentStatus;
    readonly warning_triggered: boolean | null;
    readonly estimated_liquidation_price?: number | null;
    readonly stop_loss_price?: number | null;
    readonly reason?: string;
  };
}

export interface PositionReviewReport extends P2ReportBase {
  readonly decision_origin: "EXTERNAL_POSITION" | "PENDING_ORDER" | "HYPOTHETICAL_USER_PLAN";
  readonly decision_origin_caveat: string;
  readonly position_risk_review_block: AssessmentBlock<PositionReviewData>;
  readonly side_specific_adverse_excursion_block: AssessmentBlock;
  readonly p1_scenario_geometry_block: AssessmentBlock;
}

/** P5-C2 opt-in separate historical assessment. Never a Native-PIT current price. */
export interface HistoricalArchiveContext {
  readonly schema_version: "besttime-p5-c2-historical-context-v1";
  readonly status: "AVAILABLE" | "PARTIAL" | "UNAVAILABLE" | "INVALID_ARCHIVE";
  readonly reason_code: string;
  readonly assessment_kind: "RETROSPECTIVE_DESCRIPTIVE_NOT_PIT";
  readonly archive_cutoff_ms: number;
  readonly archive_as_of_ms: number | null;
  readonly window_start_ms: number;
  readonly window_end_ms: number;
  readonly native_snapshot_as_of_ms: number | null;
  readonly lag_minutes_vs_native: number | null;
  readonly lag_minutes_vs_request: number | null;
  readonly source_count: number;
  readonly generation_id: string | null;
  readonly provenance_tier: string;
  readonly source_presence_counts: Readonly<Record<string, number>>;
  readonly source_presence_unassessed_count: number;
  readonly verification_status_counts: Readonly<Record<string, number>>;
  readonly archive_integrity_counts: Readonly<Record<string, number>>;
  readonly source_scope_counts: {
    readonly IN_B2_TESTED_DATES: number;
    readonly OUTSIDE_B2_TESTED_DATES: number;
  };
  readonly b2_per_bar_direct_match_count: number | null;
  readonly historical_first_seen_utc: null;
  readonly horizon: Horizon | null;
  readonly metrics: null | {
    readonly archive_input_bar_count: number;
    readonly metric_window_bar_count: number;
    readonly metric_window_missing_bars: number;
    readonly trailing_contiguous_bars: number;
    readonly warmup_bar_count: number;
    readonly pre_window_loaded_bar_count: number;
    readonly unused_initial_5m_return_count: number;
    readonly realized_volatility: { readonly status: string; readonly [key: string]: unknown };
    readonly ewma: {
      readonly status: "BASELINE_ONLY" | "INSUFFICIENT_DATA";
      readonly ewma_annualized_vol_pct_reference?: { readonly value: number | null };
      readonly [key: string]: unknown;
    };
    readonly ewma_input_sensitivity: null | {
      readonly full_input_unrounded_ann_vol_pct: number;
      readonly short_input_unrounded_ann_vol_pct: number;
      readonly unrounded_difference_percentage_points: number;
      readonly shared_trailing_4h_block_mismatch_count: number;
      readonly [key: string]: unknown;
    };
    readonly historical_excursion: {
      readonly status: "VALID" | "INSUFFICIENT_DATA";
      readonly effective_non_overlapping_count: number;
      readonly [key: string]: unknown;
    };
  };
  readonly live_trading: "DISABLED";
}

/** All P2 reports are kept verbatim, not flattened into invented numeric keys. */
export interface RiskWebBundle {
  readonly bundle_schema_version: "besttime-p3-web-bundle-v1";
  readonly as_of_utc: string;
  readonly instrument: InstrumentIdentity;
  readonly horizon: Horizon;
  readonly snapshot_digest: string;
  readonly code_version: string;
  readonly request_digests: {
    readonly market_brief: string;
    readonly stress_grid: string;
    readonly position_review: string | null;
  };
  readonly display_state: DataLabel;
  readonly opportunity_status: "NO_VALIDATED_OPPORTUNITY";
  readonly live_trading: "DISABLED";
  readonly market_brief: MarketBriefReport;
  readonly stress_grid: StressGridReport;
  readonly position_review: PositionReviewReport | null;
  readonly historical_context?: HistoricalArchiveContext;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function requireString(obj: Record<string, unknown>, key: string): string {
  const value = obj[key];
  if (typeof value !== "string" || !value.trim()) throw new Error(`Thiếu thông tin: ${key}`);
  return value;
}

const forbiddenKeys = new Set([
  "recommended_side", "suggested_entry", "suggested_sl", "suggested_tp",
  "best_setup", "optimization_rank", "calibrated_win_probability",
  "stop_hit_probability", "forward_outcomes", "har_rv_forward_outcomes",
]);
function checkUnsafeFields(value: unknown, path = "$", depth = 0): void {
  if (depth > 64) throw new Error("Cấu trúc báo cáo vượt giới hạn đọc an toàn");
  if (typeof value === "number" && !Number.isFinite(value)) {
    throw new Error(`Số không hợp lệ tại ${path}`);
  }
  if (Array.isArray(value)) {
    value.forEach((item, i) => checkUnsafeFields(item, `${path}[${i}]`, depth + 1));
  } else if (isObject(value)) {
    for (const [key, item] of Object.entries(value)) {
      if (forbiddenKeys.has(key)) throw new Error(`Báo cáo có trường không được phép: ${key}`);
      checkUnsafeFields(item, `${path}.${key}`, depth + 1);
    }
  }
}

/**
 * Fail-closed parser for a user-imported JSON file. This verifies structure,
 * provenance consistency, and governance labels, NOT a cryptographic signature.
 * A digest copied from a file does not prove its authenticity.
 */
export function parseRiskWebBundle(value: unknown): RiskWebBundle {
  if (!isObject(value) || value.bundle_schema_version !== "besttime-p3-web-bundle-v1") {
    throw new Error("File không đúng định dạng báo cáo P3");
  }
  checkUnsafeFields(value);
  const bundle = value;
  const brief = bundle.market_brief;
  const stress = bundle.stress_grid;
  const review = bundle.position_review;
  const digests = bundle.request_digests;
  const inst = bundle.instrument;
  const allowedDisplays: DataLabel[] = ["HISTORICAL_REPLAY", "OBSERVED_AT_AS_OF", "STALE", "INSUFFICIENT_DATA"];
  if (!isObject(brief) || !isObject(stress) || !isObject(inst) || !isObject(digests)) {
    throw new Error("Thiếu dữ liệu thị trường hoặc thông tin báo cáo");
  }
  if (!allowedDisplays.includes(bundle.display_state as DataLabel) ||
      bundle.opportunity_status !== "NO_VALIDATED_OPPORTUNITY" || bundle.live_trading !== "DISABLED") {
    throw new Error("Trạng thái an toàn của báo cáo không hợp lệ");
  }
  if (!["4H", "24H", "72H"].includes(requireString(bundle, "horizon"))) {
    throw new Error("Khoảng thời gian không được hỗ trợ");
  }
  for (const key of ["venue", "symbol", "instrument_type"]) requireString(inst, key);
  for (const key of ["as_of_utc", "snapshot_digest", "code_version"]) requireString(bundle, key);
  for (const key of ["market_brief", "stress_grid"]) requireString(digests, key);
  if (review !== null) {
    if (!isObject(review)) throw new Error("Dữ liệu vị thế không hợp lệ");
    requireString(digests, "position_review");
  } else if (digests.position_review !== null) {
    throw new Error("Mã yêu cầu vị thế không khớp dữ liệu");
  }
  const reports: Record<string, unknown>[] = [brief, stress, ...(review === null ? [] : [review as Record<string, unknown>])];
  for (const report of reports) {
    if (report.schema_version !== "besttime-p2-risk-intelligence-v1.0" ||
        report.opportunity_status !== "NO_VALIDATED_OPPORTUNITY") {
      throw new Error("Phiên bản hoặc trạng thái báo cáo P2 không hợp lệ");
    }
    for (const key of ["as_of_utc", "horizon", "snapshot_digest", "code_version"]) {
      if (report[key] !== bundle[key]) throw new Error(`Các báo cáo không cùng ${key}`);
    }
    if (JSON.stringify(report.instrument) !== JSON.stringify(bundle.instrument)) {
      // Python uses deterministic sorted JSON, but browser parser must not rely
      // on object property insertion order for instrument identity.
      const ri = report.instrument;
      if (!isObject(ri) || ["venue", "instrument_type", "symbol"].some(k => ri[k] !== inst[k])) {
        throw new Error("Các báo cáo không cùng tài sản");
      }
    }
    const summary = report.snapshot_summary;
    const governance = report.governance;
    if (!isObject(summary) || summary.snapshot_digest !== bundle.snapshot_digest ||
        !isObject(governance) || governance.live_trading !== "DISABLED" ||
        governance.buy_sell_hold_signal !== "DISABLED" ||
        governance.har_rv_forward_outcomes_accessed !== false ||
        governance.db_write_performed !== false) {
      throw new Error("Báo cáo thiếu nguồn dữ liệu hoặc trạng thái an toàn");
    }
  }
  if (digests.market_brief !== brief.request_digest || digests.stress_grid !== stress.request_digest ||
      (review !== null && digests.position_review !== (review as Record<string, unknown>).request_digest)) {
    throw new Error("Mã yêu cầu báo cáo không khớp");
  }
  // The archive sibling is strictly additive and must never change P2/P3
  // operational fields. Its 50D source counts are *not* Native overlap counts.
  if (bundle.historical_context !== undefined) {
    const c = bundle.historical_context;
    const hasVerifiedArchive = isObject(c) && (c.status === "AVAILABLE" || c.status === "PARTIAL");
    if (!isObject(c) || c.schema_version !== "besttime-p5-c2-historical-context-v1" ||
        !["AVAILABLE", "PARTIAL", "UNAVAILABLE", "INVALID_ARCHIVE"].includes(String(c.status)) ||
        c.assessment_kind !== "RETROSPECTIVE_DESCRIPTIVE_NOT_PIT" ||
        c.live_trading !== "DISABLED" ||
        c.archive_cutoff_ms !== Date.UTC(2026, 11, 21) ||
        c.window_start_ms !== Date.UTC(2026, 10, 1) ||
        c.window_end_ms !== Date.UTC(2026, 11, 21) - 1 ||
        !isObject(c.source_scope_counts) ||
        (hasVerifiedArchive ? (
          c.source_scope_counts.IN_B2_TESTED_DATES !== 3744 ||
          c.source_scope_counts.OUTSIDE_B2_TESTED_DATES !== 10656
        ) : (
          c.source_scope_counts.IN_B2_TESTED_DATES !== 0 ||
          c.source_scope_counts.OUTSIDE_B2_TESTED_DATES !== 0
        )) ||
        c.b2_per_bar_direct_match_count !== null ||
        c.historical_first_seen_utc !== null ||
        c.horizon !== bundle.horizon ||
        !isObject(c.source_presence_counts) ||
        !isObject(c.verification_status_counts) ||
        !isObject(c.archive_integrity_counts)) {
      throw new Error("Ngữ cảnh lịch sử không đúng contract provenance/cutoff P5-C2");
    }
    const available = hasVerifiedArchive;
    if (available) {
      if (c.archive_as_of_ms !== c.archive_cutoff_ms ||
          c.source_count !== 21 || !isObject(c.metrics) ||
          c.metrics.archive_input_bar_count !== 14400 ||
          Object.keys(c.source_presence_counts).length !== 0 ||
          c.source_presence_unassessed_count !== 14400 ||
          c.verification_status_counts.UNVERIFIED !== 14400 ||
          c.archive_integrity_counts.CHECKSUM_VERIFIED !== 14400 ||
          c.metrics.metric_window_bar_count !== 8641 ||
          c.metrics.metric_window_missing_bars !== 0 ||
          !isObject(c.metrics.ewma) || c.metrics.ewma.status !== "BASELINE_ONLY" ||
          !isObject(c.metrics.ewma_input_sensitivity) ||
          c.metrics.ewma_input_sensitivity.shared_trailing_4h_block_mismatch_count !== 0 ||
          !isObject(c.metrics.historical_excursion)) {
        throw new Error("Ngữ cảnh lịch sử chưa đạt cửa sổ 50 ngày cố định");
      }
    } else if (c.metrics !== null || c.archive_as_of_ms !== null) {
      throw new Error("Archive không sẵn sàng không được đưa ra số liệu lịch sử");
    }
  }
  // No financial calculations are performed by the browser.
  return bundle as unknown as RiskWebBundle;
}

/** Use this guard before displaying any metric; missing != zero. */
export function hasUsableMetric(metric: MetricValue | null | undefined): metric is MetricValue & { value: number } {
  return metric?.status === "VALID" &&
    typeof metric.value === "number" && Number.isFinite(metric.value);
}