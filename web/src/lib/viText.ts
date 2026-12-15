import type { DataLabel, MetricValue, RiskWebBundle } from "../types/riskContract";

const numberFormatter = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
const priceFormatter = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const percentFormatter = new Intl.NumberFormat("vi-VN", { style: "percent", maximumFractionDigits: 2 });
const shockFormatter = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 0, maximumFractionDigits: 2, signDisplay: "always" });

export function formatNumber(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? numberFormatter.format(value) : "Chưa có số liệu";
}
export function formatPrice(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? priceFormatter.format(value) : "Chưa có số liệu";
}
/** This only formats the fractional unit already supplied by Python. */
export function formatFraction(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? percentFormatter.format(value) : "Chưa có số liệu";
}
/** Shock values arrive from Python in percent units already. */
export function formatShock(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? shockFormatter.format(value) + "%" : "Chưa có số liệu";
}
export function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return "Không rõ thời điểm";
  return new Intl.DateTimeFormat("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh",
    hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit", year: "numeric",
    hourCycle: "h23",
  }).format(date) + " (giờ Việt Nam)";
}
export function usable(metric: MetricValue | null | undefined): metric is MetricValue & { value: number } {
  return metric?.status === "VALID" && typeof metric.value === "number" && Number.isFinite(metric.value);
}
export function blockValid(status: string | null | undefined): boolean {
  return status === "VALID";
}
export function describeDataState(label: DataLabel): { title: string; detail: string; tone: "ok" | "muted" | "warning" } {
  switch (label) {
    case "HISTORICAL_REPLAY":
      return { title: "Dữ liệu lịch sử", detail: "Đây là ảnh chụp một thời điểm trong quá khứ, không phải giá hiện tại.", tone: "muted" };
    case "OBSERVED_AT_AS_OF":
      return { title: "Dữ liệu đã ghi nhận", detail: "Giá và thông tin được ghi nhận tại thời điểm trên báo cáo; không phải cập nhật trực tiếp.", tone: "ok" };
    case "STALE":
      return { title: "Dữ liệu đã cũ", detail: "Không dùng mức giá tham chiếu để kết luận về thị trường hiện tại.", tone: "warning" };
    case "INSUFFICIENT_DATA":
      return { title: "Chưa đủ dữ liệu", detail: "Một số chỉ số không thể tính được. Các mục còn đủ dữ liệu vẫn được hiển thị riêng.", tone: "warning" };
  }
}
const reasonMap: Readonly<Record<string, string>> = {
  MISSING_AVAILABILITY_TIMESTAMP: "Thiếu thời điểm dữ liệu có thể được sử dụng.",
  MISSING_CLOSED_HISTORICAL_BARS: "Không có đủ dữ liệu giá đã đóng.",
  INSUFFICIENT_MATURED_EXCURSION_WINDOWS: "Chưa có đủ giai đoạn lịch sử để so sánh.",
  DERIVATIVES_CONTEXT_UNAVAILABLE_OR_STALE: "Dữ liệu về thị trường hợp đồng đang thiếu hoặc đã cũ.",
  SPOT_CASH_SHORT_UNSUPPORTED_WITHOUT_EXPLICIT_BORROW_OR_MARGIN_CONTRACT: "Không hỗ trợ tính bán khống với tài khoản mua bán thông thường.",
  MISSING_OR_STALE_OBSERVED_MARKET_PRICE_HYPOTHETICAL_SCENARIO_ONLY: "Chỉ có thể xem tình huống giả định, không có giá thị trường đủ mới.",
};
export function humanReason(value: string | undefined | null): string {
  if (!value) return "Dữ liệu hiện chưa đủ để đưa ra kết quả đáng tin cậy.";
  return reasonMap[value] ?? "Thông tin này chưa đủ dữ liệu hoặc điều kiện tính toán.";
}
export function summaryReasons(bundle: RiskWebBundle): string[] {
  const ss = bundle.market_brief.snapshot_summary;
  const reasons: string[] = [];
  if (bundle.display_state === "STALE") reasons.push("Giá quan sát đã quá hạn.");
  if (bundle.display_state === "INSUFFICIENT_DATA") reasons.push("Chưa có đủ giá quan sát phù hợp.");
  const d = bundle.market_brief.derivatives_context_block.data;
  if (d.availability_caveats?.includes("MISSING_AVAILABILITY_TIMESTAMP")) {
    reasons.push("Một số số liệu thị trường hợp đồng thiếu thời điểm ghi nhận hợp lệ.");
  }
  if (ss.missing_bars > 0) reasons.push("Lịch sử giá còn thiếu một số khoảng thời gian.");
  return reasons;
}
export function marketTypeLabel(value: string): string {
  return value === "spot" ? "Mua bán thông thường" :
    value === "usd_m_perpetual" ? "Hợp đồng USD-M" :
    value === "coin_m_delivery" ? "Hợp đồng COIN-M" : value;
}
export const safetyNotice = "Hệ thống không tự mua bán. Chưa có chiến lược được kiểm chứng đủ tin cậy để đề xuất mua hoặc bán.";
