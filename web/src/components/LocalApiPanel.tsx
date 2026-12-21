/** P4 opt-in local API controls. P3 manual import remains independent. */
import { useEffect, useRef, useState } from "react";
import type { Horizon } from "../types/riskContract";
import { getLocalMarket, postLocalPosition } from "../lib/localApi";
import type { LocalResponse, LocalSelection } from "../lib/localApi";
import {
  buildPositionPayload, EXECUTION_COST_FIELDS,
} from "../lib/localPositionInput";
import type { CostRateKey, PositionDraft } from "../lib/localPositionInput";

type Selection = { symbol: string; instrumentType: string; horizon: Horizon };

export interface LocalReference {
  referencePrice: number | null;
  freshnessStatus: string;
  asOfUtc: string;
  snapshotDigest: string;
  source: string;
}

type Props = {
  selection: Selection;
  reference?: LocalReference | null;
  onLoaded: (report: LocalResponse) => void;
  onError: (message: string) => void;
};

export function LocalApiPanel({ selection, reference, onLoaded, onError }: Props) {
  const [enabled, setEnabled] = useState(false);
  const [portText, setPortText] = useState("8765");
  const [busy, setBusy] = useState(false);
  const [positionOpen, setPositionOpen] = useState(false);
  const [side, setSide] = useState<"LONG" | "SHORT">("LONG");
  const [entry, setEntry] = useState("");
  const [quantity, setQuantity] = useState("");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [collateral, setCollateral] = useState("");
  const [marginModel, setMarginModel] = useState<PositionDraft["marginModel"]>("isolated");
  const [maintenanceMarginBps, setMaintenanceMarginBps] = useState("");
  const [feeReserve, setFeeReserve] = useState("");
  const [accountEquity, setAccountEquity] = useState("");
  const [markPriceConvention, setMarkPriceConvention] = useState("");
  const [costsBps, setCostsBps] = useState<PositionDraft["costsBps"]>({});
  const generation = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    generation.current += 1;
    abortRef.current?.abort();
    setBusy(false);
  }, [selection.symbol, selection.instrumentType, selection.horizon, portText, enabled]);
  useEffect(() => () => abortRef.current?.abort(), []);

  function marketSelection(): LocalSelection {
    const instrument_type = selection.instrumentType as LocalSelection["instrument_type"];
    const venue = instrument_type === "spot" ? "binance_spot" :
      instrument_type === "coin_m_delivery" ? "binance_coinm" : "binance_um";
    return {
      venue, instrument_type, symbol: selection.symbol,
      horizon: selection.horizon, max_age_seconds: 900,
    };
  }

  async function load(withPosition: boolean): Promise<void> {
    if (!enabled) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const requestId = ++generation.current;
    setBusy(true);
    onError("");
    try {
      const port = Number(portText);
      const market = marketSelection();
      const result = withPosition
        ? await postLocalPosition(port, buildPositionPayload(market, {
            side, entry, quantity, stop, target, collateral,
            marginModel, maintenanceMarginBps, feeReserve, accountEquity,
            markPriceConvention, costsBps,
          }), controller.signal)
        : await getLocalMarket(port, market, controller.signal);
      if (controller.signal.aborted || generation.current !== requestId) return;
      // Never splice observations or digests from different GET/POST calls.
      onLoaded(result);
    } catch (error) {
      if (!controller.signal.aborted && generation.current === requestId) {
        onError("API cục bộ: " + (error instanceof Error ? error.message : "Không thể đọc báo cáo."));
      }
    } finally {
      if (generation.current === requestId) setBusy(false);
    }
  }

  function setCost(key: CostRateKey, value: string) {
    setCostsBps(current => ({ ...current, [key]: value }));
  }

  const observed = reference?.referencePrice;
  const hasObserved = reference?.freshnessStatus === "FRESH" &&
    typeof observed === "number" && Number.isFinite(observed);
  const entered = entry.trim() ? Number(entry) : null;
  const differentEntry = hasObserved && entered !== null && Number.isFinite(entered) &&
    Math.abs(entered - observed) > 0.000001;

  return (
    <section className="toolbar card" aria-label="Kết nối API cục bộ">
      <div className="toolbar-heading">
        <div>
          <strong>API cục bộ (P4)</strong>
          <p>Tùy chọn; không chạy nền, không giao dịch, không truy cập sàn từ trình duyệt.</p>
        </div>
        <label>
          <input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} />
          {" "}Bật API
        </label>
      </div>
      {enabled && <>
        <div className="selector-grid">
          <label>Cổng localhost
            <input aria-label="Cổng API" type="number" min="1" max="65535"
              value={portText} onChange={event => setPortText(event.target.value)} />
          </label>
          <button type="button" disabled={busy} onClick={() => void load(false)}>
            {busy ? "Đang đọc dữ liệu…" : "Làm mới thủ công"}
          </button>
          <button type="button" disabled={busy} onClick={() => setPositionOpen(x => !x)}>
            {positionOpen ? "Ẩn vị thế giả định" : "Đánh giá vị thế giả định"}
          </button>
        </div>
        {positionOpen && <>
          <div className="section-heading">
            <div>
              <strong>Giá tham chiếu ≠ giá vào giả định</strong>
              <p>Giá tham chiếu chỉ được đọc từ báo cáo đã chọn. Entry luôn do bạn tự nhập; API không tự sao chép giá.</p>
            </div>
          </div>
          {reference ? <div className="section-note" role="status">
            Giá tham chiếu trong báo cáo: <strong>{
              hasObserved ? new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 4 }).format(observed) + " USDT"
                : "Không có giá FRESH hợp lệ"
            }</strong>
            {" · "}Snapshot: {new Date(reference.asOfUtc).toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" })}
            {" · "}Nguồn: {reference.source}
            {" · "}Digest: {reference.snapshotDigest.slice(0, 18)}…
          </div> : <p className="section-note">
            Chưa chọn báo cáo tham chiếu. Bấm Làm mới thủ công trước khi đối chiếu Entry.
          </p>}
          {differentEntry && <p className="section-note" role="status">
            Entry bạn nhập khác giá BTC quan sát trong báo cáo. Đây là hai dữ liệu riêng, không phải lỗi tính toán.
          </p>}
          <div className="selector-grid" aria-label="Giả định vị thế">
            <label>Chiều vị thế
              <select value={side} onChange={event => setSide(event.target.value as "LONG" | "SHORT")}>
                <option value="LONG">LONG</option>
                <option value="SHORT">SHORT</option>
              </select>
            </label>
            <label>Giá vào giả định (Entry, không tự cập nhật)
              <input aria-label="Giá vào giả định" type="number" min="0" step="any"
                value={entry} onChange={event => setEntry(event.target.value)} />
            </label>
            <label>Khối lượng cơ sở
              <input aria-label="Khối lượng cơ sở" type="number" min="0" step="any"
                value={quantity} onChange={event => setQuantity(event.target.value)} />
            </label>
            <label>Dừng lỗ (tùy chọn)
              <input aria-label="Dừng lỗ" type="number" min="0" step="any"
                value={stop} onChange={event => setStop(event.target.value)} />
            </label>
            <label>Chốt lời (tùy chọn)
              <input aria-label="Chốt lời" type="number" min="0" step="any"
                value={target} onChange={event => setTarget(event.target.value)} />
            </label>
            <label>Ký quỹ ({selection.instrumentType === "coin_m_delivery" ? "BTC" : "USDT"}, tùy chọn)
              <input aria-label="Ký quỹ" type="number" min="0" step="any"
                value={collateral} onChange={event => setCollateral(event.target.value)} />
            </label>
          </div>

          <details>
            <summary>Chi phí khớp lệnh — khai báo theo bps (không mặc định bằng 0)</summary>
            <p className="section-note">Nhập 4 nghĩa là 4 bps = 0,04%. Để trống là chưa biết; chỉ nhập 0 nếu chủ động giả định bằng 0.</p>
            <div className="selector-grid">
              {EXECUTION_COST_FIELDS.map(({ key, label }) => (
                <label key={key}>{label}
                  <input type="number" aria-label={label} min="0" max="10000" step="any"
                    value={costsBps[key] ?? ""} onChange={event => setCost(key, event.target.value)} />
                </label>
              ))}
            </div>
          </details>

          {selection.instrumentType !== "spot" && <details>
            <summary>Thông số thanh lý và margin — khai báo từ giả định của bạn</summary>
            <p className="section-note">Các tham số này không được suy ra từ sàn. Giá thanh lý chỉ là ước lượng có điều kiện, không thay thế quy tắc tier/mark của exchange.</p>
            <div className="selector-grid">
              <label>Mô hình ký quỹ
                <select aria-label="Mô hình ký quỹ" value={marginModel}
                  onChange={event => setMarginModel(event.target.value as PositionDraft["marginModel"])}>
                  <option value="isolated">Isolated</option>
                  <option value="cross">Cross</option>
                  <option value="portfolio">Portfolio</option>
                </select>
              </label>
              <label>Tỷ lệ duy trì ký quỹ (bps)
                <input aria-label="Tỷ lệ duy trì ký quỹ" type="number" min="0" max="10000"
                  step="any" value={maintenanceMarginBps} onChange={event => setMaintenanceMarginBps(event.target.value)} />
              </label>
              <label>Dự phòng phí thanh lý ({selection.instrumentType === "coin_m_delivery" ? "BTC" : "USDT"}, tùy chọn)
                <input aria-label="Dự phòng phí thanh lý" type="number" min="0" step="any"
                  value={feeReserve} onChange={event => setFeeReserve(event.target.value)} />
              </label>
              <label>Tổng tài sản ký quỹ (tùy chọn, cho Cross)
                <input aria-label="Tổng tài sản ký quỹ" type="number" min="0" step="any"
                  value={accountEquity} onChange={event => setAccountEquity(event.target.value)} />
              </label>
              <label>Quy ước mark price (tự khai báo, tùy chọn)
                <input aria-label="Quy ước mark price" type="text" maxLength={128}
                  placeholder="Ví dụ: MARK_PRICE_HYPOTHETICAL" value={markPriceConvention}
                  onChange={event => setMarkPriceConvention(event.target.value)} />
              </label>
            </div>
          </details>}
          <button type="button" disabled={busy} onClick={() => void load(true)}>
            {busy ? "Đang đánh giá…" : "Tính vị thế giả định"}
          </button>
        </>}
        <p className="section-note">
          Nếu collector cập nhật khoảng mỗi giờ, giá có thể bị đánh dấu STALE sau 900 giây.
          Dữ liệu không tự làm mới; nhập file JSON thủ công luôn độc lập với API.
        </p>
      </>}
    </section>
  );
}
