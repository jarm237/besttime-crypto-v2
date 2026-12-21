/** P4 opt-in local API controls. P3 manual-file import remains independent. */
import { useEffect, useRef, useState } from "react";
import type { Horizon } from "../types/riskContract";
import { getLocalMarket, postLocalPosition } from "../lib/localApi";
import type { LocalPosition, LocalResponse, LocalSelection } from "../lib/localApi";

type Selection = { symbol: string; instrumentType: string; horizon: Horizon };
type Props = {
  selection: Selection;
  onLoaded: (report: LocalResponse) => void;
  onError: (message: string) => void;
};

export function LocalApiPanel({ selection, onLoaded, onError }: Props) {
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
  const [entryFee, setEntryFee] = useState("");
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

  function positive(text: string, label: string): number {
    const value = Number(text);
    if (!text.trim() || !Number.isFinite(value) || value <= 0) {
      throw new Error("Vui lòng nhập " + label + " là số dương.");
    }
    return value;
  }

  function nonnegativeOptional(text: string, label: string): number | undefined {
    if (!text.trim()) return undefined;
    const value = Number(text);
    if (!Number.isFinite(value) || value < 0) {
      throw new Error("Giả định " + label + " phải là số không âm.");
    }
    return value;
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
      let result: LocalResponse;
      if (withPosition) {
        const position: LocalPosition = {
          side, entry_price: positive(entry, "giá vào"),
          quantity_base: positive(quantity, "khối lượng"),
          margin_model: market.instrument_type === "spot" ? "cash_spot" : "isolated",
        };
        const stopValue = nonnegativeOptional(stop, "dừng lỗ");
        const targetValue = nonnegativeOptional(target, "chốt lời");
        const collateralValue = nonnegativeOptional(collateral, "ký quỹ");
        const feeValue = nonnegativeOptional(entryFee, "phí vào lệnh");
        if (stopValue !== undefined) position.stop_loss_price = positive(stop, "dừng lỗ");
        if (targetValue !== undefined) position.take_profit_price = positive(target, "chốt lời");
        if (collateralValue !== undefined) {
          position.collateral_amount = collateralValue;
          position.collateral_currency = market.instrument_type === "coin_m_delivery" ? "BTC" : "USDT";
        }
        result = await postLocalPosition(port, {
          ...market,
          decision_origin: "HYPOTHETICAL_USER_PLAN",
          position,
          ...(feeValue === undefined ? {} : { cost_assumptions: { entry_fee_rate: feeValue } }),
        }, controller.signal);
      } else {
        result = await getLocalMarket(port, market, controller.signal);
      }
      if (controller.signal.aborted || generation.current !== requestId) return;
      onLoaded(result);
    } catch (error) {
      if (!controller.signal.aborted && generation.current === requestId) {
        onError("API cục bộ: " + (error instanceof Error ? error.message : "Không thể đọc báo cáo."));
      }
    } finally {
      if (generation.current === requestId) setBusy(false);
    }
  }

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
        {positionOpen && <div className="selector-grid" aria-label="Giả định vị thế">
          <label>Chiều vị thế
            <select value={side} onChange={event => setSide(event.target.value as "LONG" | "SHORT")}>
              <option value="LONG">LONG</option>
              <option value="SHORT">SHORT</option>
            </select>
          </label>
          <label>Giá vào giả định
            <input aria-label="Giá vào giả định" type="number" min="0"
              value={entry} onChange={event => setEntry(event.target.value)} />
          </label>
          <label>Khối lượng cơ sở
            <input aria-label="Khối lượng cơ sở" type="number" min="0"
              value={quantity} onChange={event => setQuantity(event.target.value)} />
          </label>
          <label>Dừng lỗ (tùy chọn)
            <input aria-label="Dừng lỗ" type="number" min="0"
              value={stop} onChange={event => setStop(event.target.value)} />
          </label>
          <label>Chốt lời (tùy chọn)
            <input aria-label="Chốt lời" type="number" min="0"
              value={target} onChange={event => setTarget(event.target.value)} />
          </label>
          <label>Ký quỹ (tùy chọn)
            <input aria-label="Ký quỹ" type="number" min="0"
              value={collateral} onChange={event => setCollateral(event.target.value)} />
          </label>
          <label>Phí vào lệnh — tỷ lệ, không mặc định 0
            <input aria-label="Phí vào lệnh" type="number" min="0" step="0.0001"
              value={entryFee} onChange={event => setEntryFee(event.target.value)} />
          </label>
          <button type="button" disabled={busy} onClick={() => void load(true)}>
            Tính vị thế giả định
          </button>
        </div>}
        <p>Nếu collector cập nhật khoảng mỗi giờ, dữ liệu có thể bị đánh dấu đã cũ sau 900 giây. Chế độ nhập file JSON thủ công luôn hoạt động độc lập với API.</p>
      </>}
    </section>
  );
}
