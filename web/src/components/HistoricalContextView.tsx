/** P5-C2: opt-in historical archive context, NEVER operational/current P2 price. */
import type { HistoricalArchiveContext } from "../types/riskContract";

function dateTime(ms: number | null): string {
  if (typeof ms !== "number" || !Number.isFinite(ms)) return "Chưa có";
  return new Date(ms).toLocaleString("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh", year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit",
  }) + " (VN)";
}

function fmt(value: number | null | undefined, digits = 2): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "Chưa có";
  return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: digits }).format(value);
}

function lag(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "Không có mốc Native";
  const amount = fmt(Math.abs(value) / 1440, 2);
  return value >= 0 ? "Archive cũ hơn " + amount + " ngày" :
    "Archive mới hơn Native " + amount + " ngày";
}

function reason(code: string): string {
  switch (code) {
    case "NONE": return "Đã kiểm chứng đủ 50 ngày archive";
    case "INSUFFICIENT_MATURED_WINDOWS": return "Một số khoảng lịch sử chưa đủ mẫu độc lập";
    case "ARCHIVE_ROOT_MISSING": return "Chưa cấu hình hoặc không tìm thấy thư mục archive";
    case "MISSING_ARCHIVE_PERIOD": return "Thiếu một hoặc nhiều tệp ZIP/.CHECKSUM";
    case "ARCHIVE_CHANGED": return "File archive/checksum đã thay đổi sau khi xác minh";
    case "ARCHIVE_CUTOFF_AFTER_REQUEST": return "Cutoff lịch sử nằm sau thời điểm yêu cầu; không dùng dữ liệu tương lai";
    case "CHECKSUM_MISMATCH": return "Checksum ZIP không hợp lệ";
    case "FEED_MISMATCH": return "Sai nguồn, loại thị trường hoặc instrument";
    case "UNSUPPORTED_HISTORICAL_INSTRUMENT_OR_HORIZON":
      return "Chỉ có BTCUSDT USD-M 24H/72H ở cửa sổ lịch sử cố định";
    default: return "Nguồn lịch sử chưa đủ điều kiện xác minh: " + code;
  }
}

export function HistoricalContextView({ context }: { context: HistoricalArchiveContext }) {
  const metrics = context.metrics;
  const sensitivity = metrics?.ewma_input_sensitivity;
  const excursion = metrics?.historical_excursion;
  const available = context.status === "AVAILABLE" || context.status === "PARTIAL";

  return (
    <section className="section-block" aria-label="Ngữ cảnh lịch sử tái dựng độc lập">
      <div className="section-heading">
        <span className="section-index">H</span>
        <div>
          <h2>Ngữ cảnh lịch sử — archive đã kiểm checksum</h2>
          <p>Chỉ mô tả quá khứ. Không thay thế giá hiện tại, trạng thái FRESH hoặc chỉ số Native-PIT.</p>
        </div>
      </div>
      <div className="card" style={{ padding: "1.25rem" }}>
        <div className="section-subtitle">
          <h3>Thống kê tái dựng độc lập</h3>
          <p aria-live="polite">{reason(context.reason_code)} · {context.status}</p>
        </div>
        <div className="metrics-grid">
          <div className="info-card">
            <span>Archive tính đến</span>
            <strong>{dateTime(context.archive_as_of_ms)}</strong>
            <small>Cutoff cố định: {dateTime(context.archive_cutoff_ms)}</small>
          </div>
          <div className="info-card">
            <span>Độ trễ so với thời điểm yêu cầu</span>
            <strong>{context.lag_minutes_vs_request === null ? "Chưa xác định" :
              fmt(context.lag_minutes_vs_request / 1440, 2) + " ngày"}</strong>
            <small>Độ trễ theo ngày được tính từ thời điểm API, không phải hardcode.</small>
          </div>
          <div className="info-card">
            <span>So với nến Native-PIT gần nhất</span>
            <strong>{lag(context.lag_minutes_vs_native)}</strong>
            <small>Độ trễ âm có thể xảy ra nếu Native-PIT dừng trước archive.</small>
          </div>
        </div>
        {available && metrics ? <>
          <p className="section-note">
            Nguồn archive: {fmt(context.source_count, 0)} ZIP đã kiểm checksum · {fmt(metrics.archive_input_bar_count, 0)}
            {" "}nến 5 phút · cửa sổ 30D: {fmt(metrics.metric_window_bar_count, 0)} nến;
            {" "}warmup 4H hiệu lực: {fmt(metrics.warmup_bar_count, 0)} nến.
          </p>
          <div className="metrics-grid">
            <div className="info-card">
              <span>EWMA 50 ngày (lịch sử tái dựng)</span>
              <strong>{sensitivity ? fmt(sensitivity.full_input_unrounded_ann_vol_pct, 2) + "%" : "Chưa có"}</strong>
              <small>BASELINE_ONLY · độ biến động thường niên, chưa hiệu chuẩn</small>
            </div>
            <div className="info-card">
              <span>EWMA đúng 30 ngày</span>
              <strong>{sensitivity ? fmt(sensitivity.short_input_unrounded_ann_vol_pct, 2) + "%" : "Chưa có"}</strong>
              <small>BASELINE_ONLY · cùng 180 block 4H cuối</small>
            </div>
            <div className="info-card">
              <span>Độ nhạy điểm khởi tạo (50D − 30D)</span>
              <strong>{sensitivity ? fmt(sensitivity.unrounded_difference_percentage_points, 2) + " điểm %" : "Chưa có"}</strong>
              <small>Đây là sai lệch mô tả do độ dài input; không phải dự báo.</small>
            </div>
            <div className="info-card">
              <span>Historical Excursion {context.horizon}</span>
              <strong>{excursion ? (
                excursion.status === "INSUFFICIENT_DATA"
                  ? fmt(excursion.effective_non_overlapping_count, 0) + "/20 mẫu tối thiểu"
                  : fmt(excursion.effective_non_overlapping_count, 0) + " mẫu độc lập"
              ) : "Chưa có"}</strong>
              <small>{excursion?.status === "INSUFFICIENT_DATA" ? "Chưa đủ 20 mẫu độc lập — không hiển thị percentile" :
                excursion?.status === "VALID" ? "Đã đủ mẫu không chồng lấp" : "Không khả dụng"}</small>
            </div>
          </div>
          <p className="section-note">
            Provenance: {fmt(context.source_scope_counts.IN_B2_TESTED_DATES, 0)} nến nằm trong
            {" "}ngày B2 (08–20/12); {fmt(context.source_scope_counts.OUTSIDE_B2_TESTED_DATES, 0)}
            {" "}nến nằm ngoài B2 (01/11–07/12). Tất cả là đầu vào archive được kiểm checksum.
            Báo cáo này không đối chiếu receipt Native-PIT theo từng nến và không khẳng định
            mọi nến trong ngày B2 đều đã matched. Biên bản B2 trước đây ghi nhận 908 nến archive-only.
          </p>
          <p className="section-note">
            {fmt(metrics.unused_initial_5m_return_count, 0)} return ở đầu chuỗi 50D không nằm trong
            block 4H hoàn chỉnh; chúng không phải nến thiếu. Không dùng archive để lấp gap Native-PIT.
          </p>
        </> : <div className="unavailable" role="status">
          Không có thống kê lịch sử hợp lệ trong lần đọc này. Báo cáo Native-PIT phía trên vẫn độc lập.
        </div>}
        <small>Gói source cố định 01/11–20/12/2026 · không tự tải daily mới · không giao dịch.</small>
      </div>
    </section>
  );
}
