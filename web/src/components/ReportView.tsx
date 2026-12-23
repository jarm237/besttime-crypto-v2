import { useState } from "react";
import type { ReactNode } from "react";
import type { MetricValue, RiskWebBundle } from "../types/riskContract";
import { HistoricalContextView } from "./HistoricalContextView";
import {
  blockValid, describeDataState, formatDate, formatFraction, formatNumber,
  formatPrice, formatShock, humanReason, marketTypeLabel, summaryReasons, usable,
} from "../lib/viText";

type Props = { bundle: RiskWebBundle; rawText: string; source: string };

function InfoCard({ label, value, detail }: { label: string; value: ReactNode; detail?: string }) {
  return <article className="info-card"><span>{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}</article>;
}
function SectionHeading({ index, title, subtitle }: { index: string; title: string; subtitle: string }) {
  return <div className="section-heading"><span className="section-index">{index}</span><div><h2>{title}</h2><p>{subtitle}</p></div></div>;
}
function Unavailable({ reason }: { reason?: string }) {
  return <div className="unavailable"><span aria-hidden="true">ⓘ</span><span>{reason ?? "Chưa đủ dữ liệu để hiển thị phần này."}</span></div>;
}
function MetricText({ metric, suffix = "" }: { metric?: MetricValue | null; suffix?: string }) {
  return <>{usable(metric) ? formatNumber(metric.value) + suffix : "Chưa có số liệu"}</>;
}


function presentNumber(value: number | null | undefined, maxDigits = 4): string {
  return typeof value === "number" && Number.isFinite(value)
    ? new Intl.NumberFormat("vi-VN", { maximumFractionDigits: maxDigits }).format(value)
    : "Chưa có số liệu";
}
function costStatusText(status: string | undefined): string {
  switch (status) {
    case "COMPLETE_EXPLICIT_COSTS": return "Đã khai báo phí, trượt giá và chênh lệch giá";
    case "COMPLETE_WITH_EXPLICIT_ZERO_SLIPPAGE": return "Người nhập đã xác nhận giả định trượt giá bằng 0";
    case "FEE_ONLY_MISSING_SLIPPAGE_OR_SPREAD": return "Chỉ có một phần giả định chi phí; chưa được coi là tổng chi phí đầy đủ";
    default: return "Chưa đủ giả định chi phí để đánh giá";
  }
}
const declaredRateLabels = [
  ["entry_fee_bps", "Phí vào vị thế"],
  ["sl_exit_fee_bps", "Phí thoát tại SL"],
  ["tp_exit_fee_bps", "Phí thoát tại TP"],
  ["entry_slippage_bps", "Trượt giá khi vào"],
  ["sl_exit_slippage_bps", "Trượt giá tại SL"],
  ["tp_exit_slippage_bps", "Trượt giá tại TP"],
  ["half_spread_bps", "Nửa chênh lệch giá mua / bán"],
] as const;

export function ReportView({ bundle, rawText, source }: Props) {
  const [copyMessage, setCopyMessage] = useState("");
  const state = describeDataState(bundle.display_state);
  const ss = bundle.market_brief.snapshot_summary;
  const brief = bundle.market_brief;
  const stress = bundle.stress_grid;
  const refValid = ss.freshness_status === "FRESH" && brief.overall_validity === "VALID" &&
    typeof ss.reference_price === "number" && Number.isFinite(ss.reference_price);
  const priceUnit = bundle.instrument.instrument_type === "coin_m_delivery" ? "USD" : "USDT";
  const rvd = brief.realized_volatility_block.data;
  const percentContext = rvd.historical_rv_percentile_context;
  const pct = blockValid(brief.realized_volatility_block.status) && percentContext?.status === "VALID"
    ? percentContext.current_rv_percentile_rank : undefined;
  const annVol = blockValid(brief.realized_volatility_block.status) ? rvd.realized_vol_annualized_pct : undefined;
  const excursion = brief.historical_excursion_block;
  const distributions = blockValid(excursion.status) ? excursion.data.distributions : undefined;
  const up = distributions?.max_up_excursion;
  const down = distributions?.max_down_excursion;
  const stressRows = refValid && blockValid(stress.stress_grid_block.status) ? stress.stress_grid_block.data.rows : undefined;
  const derivatives = brief.derivatives_context_block.data;
  const reasons = summaryReasons(bundle);
  const review = bundle.position_review;
  const reviewData = review?.position_risk_review_block.data;
  const positionSummary = reviewData?.position_summary;
  const enteredPrice = positionSummary?.entry_price_quote;
  const loss = reviewData?.modeled_loss_if_filled_at_sl;
  const cost = reviewData?.execution_cost_burden;
  const funding = reviewData?.funding_adjusted_sensitivity;
  const liq = reviewData?.liquidation_before_sl_warning;
  const precision = bundle.instrument.instrument_type === "coin_m_delivery" ? 8 : 4;
  const lossCurrency = bundle.instrument.instrument_type === "coin_m_delivery" ? "BTC" : priceUnit;

  async function copyRaw() {
    try {
      await navigator.clipboard.writeText(rawText);
      setCopyMessage("Đã sao chép báo cáo gốc.");
    } catch {
      setCopyMessage("Không thể sao chép tự động. Hãy dùng nút tải file.");
    }
  }
  function downloadRaw() {
    const url = URL.createObjectURL(new Blob([rawText], { type: "application/json;charset=utf-8" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `besttime-${bundle.instrument.symbol.toLowerCase()}-${bundle.horizon.toLowerCase()}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="report">
      <section className="report-hero card" aria-label="Thông tin giá và nguồn dữ liệu">
        <div className="report-headline">
          <div><span className="eyebrow">{bundle.historical_context ?
              "TRẠNG THÁI NATIVE-PIT TẠI THỜI ĐIỂM BÁO CÁO" : "BẢN TỔNG QUAN"}</span><h2>{bundle.instrument.symbol}</h2>
            <p>{marketTypeLabel(bundle.instrument.instrument_type)} · {bundle.horizon === "4H" ? "4 giờ" : bundle.horizon === "24H" ? "24 giờ" : "72 giờ"}</p>
          </div>
          <span className={`state-pill state-${state.tone}`}>{state.title}</span>
        </div>
        <div className="hero-stats">
          <div><span>Giá tham chiếu trên báo cáo</span>
            <strong>{refValid ? formatPrice(ss.reference_price) + " " + priceUnit : "Không có giá hợp lệ"}</strong>
            <small>{state.detail}</small>
          </div>
          <div className="hero-time"><span>Thời điểm đánh giá</span><strong>{formatDate(bundle.as_of_utc)}</strong>
            <small>File: {source}</small>
          </div>
        </div>
        {reasons.length > 0 && <div className="data-reasons"><strong>Một số lưu ý về dữ liệu</strong>
          {reasons.map(message => <p key={message}>• {message}</p>)}</div>}
      </section>

      {bundle.historical_context && <HistoricalContextView context={bundle.historical_context} />}

      <section className="section-block" aria-labelledby="vol-section">
        <SectionHeading index="01" title="Biến động thị trường" subtitle="So sánh những gì đã xảy ra với các giai đoạn trước." />
        <div className="metrics-grid">
          <InfoCard label="Độ biến động trong dữ liệu đã xem"
            value={usable(annVol) ? formatNumber(annVol.value) + "%" : "Chưa có số liệu"}
            detail="Chỉ số biến động từ giá lịch sử, được quy đổi theo năm." />
          <InfoCard label="So với các giai đoạn lịch sử"
            value={usable(pct) ? `Cao hơn khoảng ${formatNumber(pct.value)}%` : "Chưa đủ dữ liệu"}
            detail="Đây là mức xếp trong lịch sử, không dự báo giá sẽ tăng hay giảm." />
        </div>
        {usable(pct) && <div className="percentile-meter" aria-label={`Mức so sánh lịch sử: ${formatNumber(pct.value)}%`}>
          <div className="meter-track"><div className="meter-progress" style={{ width: `${pct.value}%` }} /></div>
          <div className="meter-captions"><span>Biến động thấp hơn trong lịch sử</span><span>Cao hơn trong lịch sử</span></div>
        </div>}
        <div className="excursion-wrap card">
          <div className="section-subtitle"><h3>Giá từng dao động bao nhiêu?</h3><p>Trong những khoảng thời gian tương đương, mức dao động thường thấy và mức lớn hơn đã ghi nhận.</p></div>
          {usable(up?.p50) && usable(down?.p50) ? <>
            <div className="direction-grid">
              <InfoCard label="Mức tăng thường thấy" value={formatFraction(up.p50.value)} detail="Trong các khoảng lịch sử đã so sánh" />
              <InfoCard label="Mức giảm thường thấy" value={formatFraction(down.p50.value)} detail="Biên độ giảm, không phải khuyến nghị cắt lỗ" />
            </div>
            <div className="extreme-row"><span>Những giai đoạn dao động mạnh hơn từng ghi nhận</span>
              <div><strong>Tăng: {usable(up?.p90) ? formatFraction(up.p90.value) : "Chưa đủ dữ liệu"}</strong>
                <strong>Giảm: {usable(down?.p90) ? formatFraction(down.p90.value) : "Chưa đủ dữ liệu"}</strong></div>
            </div>
            <p className="section-note">Các tỷ lệ chỉ mô tả quá khứ; chúng không phải khả năng thắng hay thua của một giao dịch.</p>
          </> : <Unavailable reason={humanReason(excursion.abstention_reasons?.[0] ?? (typeof excursion.data.reason === "string" ? excursion.data.reason : undefined))} />}
        </div>
      </section>

      <section className="section-block" aria-labelledby="stress-section">
        <SectionHeading index="02" title="Nếu giá thay đổi thì sao?" subtitle="Những tình huống giả định để hình dung mức thay đổi của giá." />
        <div className="card table-card">
          <div className="section-subtitle"><h3>Bảng tình huống tăng / giảm</h3>
            <span className="scenario-chip">Giả định · Không phải dự báo</span></div>
          {stressRows?.length ? <>
            <div className="table-scroll"><table className="stress-table"><thead><tr>
              <th scope="col">Giá thay đổi</th><th scope="col">Giá giả định ({priceUnit})</th><th scope="col">Từng vượt mức này trong lịch sử</th>
            </tr></thead><tbody>
              {stressRows.map((row, index) => {
                const h = row.historical_exceedance;
                const count = h.status === "VALID" && typeof h.numerator === "number" && typeof h.denominator === "number" && h.denominator > 0
                  ? `${formatNumber(h.numerator)} / ${formatNumber(h.denominator)} giai đoạn`
                  : "Chưa đủ dữ liệu";
                return <tr key={index}>
                  <td><span className={`shock-tag ${row.shock_pct < 0 ? "shock-down" : "shock-up"}`}>{formatShock(row.shock_pct)}</span></td>
                  <td className="price-cell">{formatPrice(row.shocked_price)}</td>
                  <td>{count}</td>
                </tr>;
              })}
            </tbody></table></div>
            <p className="table-caption">Con số giai đoạn chỉ đếm những lần trong quá khứ, <strong>không</strong> phải xác suất giá chạm mức đó trong tương lai.</p>
            {stress.stress_grid_block.data.reference_notional_supplied != null && <p className="section-note">
              Báo cáo có thêm tính toán theo quy mô tham chiếu, xem tại “Chi tiết dữ liệu”. Đây không phải lệnh giao dịch.
            </p>}
          </> : <Unavailable reason={ss.freshness_status !== "FRESH" ?
            "Giá quan sát đã cũ hoặc thiếu; không tạo các mức giá giả định từ dữ liệu chưa hợp lệ." :
            humanReason(stress.stress_grid_block.abstention_reasons?.[0] ?? stress.stress_grid_block.data.reason as string | undefined)} />}
        </div>
      </section>

      <section className="section-block">
        <SectionHeading index="03" title="Thông tin bổ sung" subtitle="Chỉ hiển thị những thông tin có đủ dữ liệu." />
        <div className="card supplementary-card">
          <div><strong>Thị trường hợp đồng</strong><p>Thông tin đi kèm có thể thiếu độc lập với lịch sử giá.</p></div>
          <div className="supplementary-items">
            <InfoCard label="Chênh lệch giá tham chiếu" value={<MetricText metric={derivatives.mark_index_basis_bps} suffix=" điểm cơ bản" />} />
            <InfoCard label="Phí định kỳ gần nhất (mỗi 8 giờ)" value={<MetricText metric={derivatives.latest_funding_bps_per_8h} suffix=" điểm cơ bản" />} />
          </div>
          {derivatives.availability_caveats?.includes("MISSING_AVAILABILITY_TIMESTAMP") &&
            <Unavailable reason="Một số dữ liệu thị trường hợp đồng chưa xác định được thời điểm có thể sử dụng." />}
        </div>
      </section>

      <section className="section-block">
        <SectionHeading index="04" title="Kiểm tra vị thế của bạn" subtitle="Sử dụng vị thế do bạn cung cấp; các số liệu được Python P2 tính, không phải khuyến nghị giao dịch." />
        <div className="card position-card">
          {!review ? <><strong>Chưa có thông tin vị thế</strong><p>Bạn vẫn xem được báo cáo thị trường mà không cần tạo vị thế. Để kiểm tra một kế hoạch giả định, dùng biểu mẫu P4 khi bật API cục bộ hoặc nhập JSON Position Review đã xuất.</p></> :
            <>
              <div className="position-head"><strong>Bản kiểm tra vị thế đã tính sẵn</strong>
                <span className="scenario-chip">Tình huống giả định</span></div>
              {typeof enteredPrice === "number" && Number.isFinite(enteredPrice) &&
                <div className="metrics-grid" aria-label="Đối chiếu giá giả định và giá thị trường">
                  <InfoCard label="Giá vào do bạn nhập (Entry)"
                    value={presentNumber(enteredPrice, 4) + " " + priceUnit}
                    detail="USER_SUPPLIED_HYPOTHETICAL — không phải giá khớp thực tế." />
                  <InfoCard label="Giá tham chiếu từ Native-PIT"
                    value={refValid ? formatPrice(ss.reference_price) + " " + priceUnit : "Không có giá FRESH hợp lệ"}
                    detail="Snapshot tại thời điểm đánh giá; không được tự thay thế Entry." />
                </div>}
              {typeof enteredPrice === "number" && refValid &&
                typeof ss.reference_price === "number" &&
                Math.abs(enteredPrice - ss.reference_price) > 0.000001 &&
                <p className="section-note">Entry giả định khác giá tham chiếu của snapshot. Mức lỗ/lãi được P2 tính từ Entry do bạn nhập, không phải giá thị trường.</p>}
              {loss?.status === "VALID" && usable(loss.gross_loss_amount) ?
                <div className="direction-grid">
                  <InfoCard label="Thiệt hại nếu khớp đúng giá dừng lỗ đã nhập"
                    value={presentNumber(loss.gross_loss_amount.value, precision) + " " + lossCurrency}
                    detail="Không bao gồm trượt giá bất ngờ hoặc biến động vượt mức dừng lỗ." />
                  <InfoCard label="Thiệt hại sau chi phí đã đủ giả định"
                    value={usable(loss.net_loss_complete_cost_adjusted_ex_funding) ?
                      presentNumber(loss.net_loss_complete_cost_adjusted_ex_funding.value, precision) + " " + lossCurrency : "Chưa đủ dữ liệu"}
                    detail="Chỉ dùng khi có đầy đủ thông tin phí, chênh lệch giá và trượt giá." />
                </div> : <Unavailable reason="Vị thế chưa đủ thông tin để tính mức thiệt hại đáng tin cậy." />}
              <div className="position-cost-breakdown" aria-label="Chi tiết chi phí vị thế">
                <h3>Chi phí theo giả định đã nhập</h3>
                <p className="section-note">{costStatusText(cost?.cost_completeness)}. Các số bên dưới do Python tính, không phải phí thực tế từ sàn.</p>
                {cost?.status === "VALID" ? <>
                  <div className="metrics-grid">
                    <InfoCard label="Tổng chi phí vào vị thế"
                      value={presentNumber(cost.entry_cost, precision) + " " + lossCurrency}
                      detail="Gồm phí, trượt giá và chênh lệch giá đã khai báo." />
                    <InfoCard label="Chi phí thoát tại SL"
                      value={presentNumber(cost.sl_exit_cost, precision) + " " + lossCurrency}
                      detail="Chi phí thoát riêng, không cộng lại chi phí vào." />
                    <InfoCard label="Tổng chi phí nhánh SL (vào + thoát)"
                      value={presentNumber(cost.sl_branch_total_cost, precision) + " " + lossCurrency}
                      detail="Tổng chi phí đã tính cho tình huống khớp tại SL." />
                    <InfoCard label="Chi phí bằng bao nhiêu phần trăm lỗ gộp tại SL?"
                      value={presentNumber(cost.sl_cost_pct_of_gross_sl_loss, 4) + "%"}
                      detail="Tỷ trọng do Python tính sẵn; không phải xác suất lỗ." />
                  </div>
                </> : <Unavailable reason="Chưa có đủ phí đầu vào hoặc khoảng cách SL để tính tổng chi phí." />}
                {cost?.declared_rates_bps && <div className="assumption-rates">
                  <strong>Các mức phí và trượt giá đã khai báo (bps)</strong>
                  <dl>{declaredRateLabels.map(([key, label]) => (
                    <div key={key}><dt>{label}</dt><dd>{presentNumber(cost.declared_rates_bps?.[key], 6)} bps</dd></div>
                  ))}</dl>
                  <p className="section-note">1 bps = 0,01%. Mục thiếu nghĩa là chưa khai báo, không phải 0 bps.</p>
                </div>}
                {cost?.complete_cost_adjusted_status !== "VALID" && <Unavailable reason={
                  "Chưa đủ giả định để xác nhận tổng chi phí khớp lệnh; kết quả lỗ đã gồm đủ chi phí sẽ không được hiển thị như số hợp lệ."
                } />}
              </div>
              <div className="funding-summary">
                <h3>Ảnh hưởng funding lên mức lỗ</h3>
                {usable(loss?.net_loss_ex_funding_amount) &&
                  <p>Lỗ sau các chi phí đã khai báo, chưa tính funding: <strong>{presentNumber(loss.net_loss_ex_funding_amount.value, precision)} {lossCurrency}</strong></p>}
                {bundle.instrument.instrument_type !== "usd_m_perpetual" || funding?.applicability === "NOT_APPLICABLE" ?
                  <p className="section-note">Funding định kỳ không áp dụng với loại thị trường này.</p> :
                  funding?.status === "VALID" && usable(loss?.net_loss_funding_adjusted_amount) &&
                  usable(loss?.net_loss_complete_cost_adjusted_ex_funding) ? <>
                    <p>Lỗ có điều chỉnh độ nhạy funding theo giả định Python: <strong>{presentNumber(loss.net_loss_funding_adjusted_amount.value, precision)} {lossCurrency}</strong></p>
                    <p className="section-note">Funding là độ nhạy dựa trên giả định hoặc dữ liệu đã quan sát, không phải khoản phí tương lai chắc chắn sẽ phát sinh.</p>
                  </> : <Unavailable reason="Thiếu funding hợp lệ hoặc giả định chi phí chưa đầy đủ. Chỉ xem mức lỗ trước funding; không mặc định funding bằng 0." />}
              </div>
              {liq?.status === "VALID" && liq.warning_triggered === true &&
                <div className="danger-box" role="alert"><strong>Cảnh báo về vị thế</strong><p>Trong các giả định đã nhập, mức giá có thể bị thanh lý trước hoặc cùng lúc chạm điểm dừng lỗ của bạn.</p>
                {typeof liq.estimated_liquidation_price === "number" && Number.isFinite(liq.estimated_liquidation_price) &&
                  <p>Giá thanh lý ước tính theo Python: <strong>{presentNumber(liq.estimated_liquidation_price, 4)} {priceUnit}</strong></p>}
                </div>}
              {liq?.status !== "VALID" || liq.warning_triggered === null ?
                <Unavailable reason="Chưa đủ dữ liệu để so sánh giá thanh lý với điểm dừng lỗ." /> :
                liq.warning_triggered === false ? <p className="section-note">Theo các giả định được cung cấp, chưa phát hiện giá thanh lý nằm trước điểm dừng lỗ.
                {typeof liq.estimated_liquidation_price === "number" && Number.isFinite(liq.estimated_liquidation_price) &&
                  <> Giá thanh lý ước tính: {presentNumber(liq.estimated_liquidation_price, 4)} {priceUnit}.</>}
                Đây không phải bảo đảm từ sàn.</p> : null}
            </>}
        </div>
      </section>

      <section className="card safety-card">
        <span className="safety-icon" aria-hidden="true">◇</span>
        <div><strong>Không có đề xuất mua hoặc bán</strong><p>Thông tin trong báo cáo chỉ để hiểu rủi ro; hệ thống không đặt lệnh và chưa có chiến lược giao dịch đã được xác nhận đủ tin cậy.</p></div>
      </section>

      <details className="technical-details card">
        <summary><span>⌁ &nbsp; Xem chi tiết dữ liệu và nguồn báo cáo</span><span aria-hidden="true">⌄</span></summary>
        <div className="technical-content">
          <p>Bạn có thể kiểm tra thời điểm, nguồn và mã nhận diện báo cáo. Các mã này giúp đối chiếu, nhưng không tự chứng minh file do sàn phát hành.</p>
          <dl className="lineage-list">
            <dt>Thời điểm dữ liệu</dt><dd>{bundle.as_of_utc}</dd>
            <dt>Nguồn</dt><dd>{ss.data_provenance}</dd>
            <dt>Mã dữ liệu</dt><dd>{bundle.snapshot_digest}</dd>
            <dt>Mã yêu cầu thị trường</dt><dd>{bundle.request_digests.market_brief}</dd>
            <dt>Mã yêu cầu tình huống giá</dt><dd>{bundle.request_digests.stress_grid}</dd>
            <dt>Mã yêu cầu vị thế</dt><dd>{bundle.request_digests.position_review ?? "Không có vị thế"}</dd>
            <dt>Phiên bản tính toán</dt><dd>{bundle.code_version}</dd>
          </dl>
          <div className="technical-actions">
            <button type="button" onClick={() => void copyRaw()}>Sao chép JSON gốc</button>
            <button type="button" onClick={downloadRaw}>Tải JSON gốc</button>
          </div>
          {copyMessage && <p role="status">{copyMessage}</p>}
          <details className="raw-data"><summary>Xem toàn bộ báo cáo JSON</summary><pre>{rawText}</pre></details>
        </div>
      </details>
    </div>
  );
}
