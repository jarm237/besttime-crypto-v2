import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, DragEvent } from "react";
import { parseRiskWebBundle } from "./types/riskContract";
import type { Horizon, RiskWebBundle } from "./types/riskContract";
import { marketTypeLabel, safetyNotice } from "./lib/viText";
import { ReportView } from "./components/ReportView";
import { LocalApiPanel } from "./components/LocalApiPanel";
import type { LocalResponse } from "./lib/localApi";

type LoadedReport = { bundle: RiskWebBundle; rawText: string; source: string };
type Choice = { symbol: string; instrumentType: string; horizon: Horizon };

const MAX_FILE_BYTES = 8 * 1024 * 1024;
const ALLOWED_SYMBOLS = ["BTCUSDT", "ETHUSDT", "BTCUSD_260626"];
const MARKETS = [
  { value: "usd_m_perpetual", label: "Hợp đồng USD-M" },
  { value: "spot", label: "Mua bán thông thường" },
  { value: "coin_m_delivery", label: "Hợp đồng COIN-M" },
];

function reportKey(bundle: RiskWebBundle): string {
  const i = bundle.instrument;
  return [i.venue, i.instrument_type, i.symbol, bundle.horizon, bundle.snapshot_digest].join("|");
}

function uniqueChoices(reports: readonly LoadedReport[]): Choice[] {
  const choices = reports.map(({ bundle }) => ({
    symbol: bundle.instrument.symbol,
    instrumentType: bundle.instrument.instrument_type,
    horizon: bundle.horizon,
  }));
  return choices.filter((item, index) => choices.findIndex(other =>
    other.symbol === item.symbol && other.instrumentType === item.instrumentType && other.horizon === item.horizon) === index);
}

async function importReportFile(file: File): Promise<LoadedReport> {
  if (file.size > MAX_FILE_BYTES) throw new Error("File quá lớn (giới hạn 8 MB).");
  if (!file.name.toLowerCase().endsWith(".json")) throw new Error("Vui lòng chọn file báo cáo .json.");
  const rawText = await file.text();
  const bundle = parseRiskWebBundle(JSON.parse(rawText) as unknown);
  return { bundle, rawText, source: file.name };
}

export default function App() {
  const [reports, setReports] = useState<LoadedReport[]>([]);
  const [selection, setSelection] = useState<Choice>({ symbol: "BTCUSDT", instrumentType: "usd_m_perpetual", horizon: "24H" });
  const [error, setError] = useState("");
  const [isDragging, setDragging] = useState(false);
  const [isLoading, setLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let cancelled = false;
    // Local static index only. No market API, accounts, or HAR-RV network calls.
    async function loadPublicSamples() {
      try {
        const response = await fetch(`${import.meta.env.BASE_URL}data/index.json`);
        if (!response.ok) return;
        const list: unknown = await response.json();
        if (!Array.isArray(list)) return;
        const paths = list.filter((name): name is string =>
          typeof name === "string" && /^[a-zA-Z0-9_./-]+\.json$/.test(name) &&
          !name.includes("..") && !name.startsWith("/") && !name.includes("://")).slice(0, 24);
        const loaded = await Promise.all(paths.map(async name => {
          try {
            const res = await fetch(`${import.meta.env.BASE_URL}data/${name}`);
            if (!res.ok) return null;
            const rawText = await res.text();
            return { bundle: parseRiskWebBundle(JSON.parse(rawText) as unknown), rawText, source: "Báo cáo mẫu: " + name };
          } catch { return null; }
        }));
        if (!cancelled) setReports(prev => {
          const next = [...prev];
          for (const report of loaded) {
            if (report && !next.some(p => reportKey(p.bundle) === reportKey(report.bundle))) next.push(report);
          }
          return next;
        });
      } catch {
        // Offline mode without index is valid; never fabricate market data.
      }
    }
    void loadPublicSamples();
    return () => { cancelled = true; };
  }, []);

  const availableChoices = uniqueChoices(reports);
  const selected = reports.find(({ bundle }) =>
    bundle.instrument.symbol === selection.symbol &&
    bundle.instrument.instrument_type === selection.instrumentType &&
    bundle.horizon === selection.horizon
  ) ?? null;

  async function handleFiles(files: FileList | File[]) {
    setError("");
    setLoading(true);
    const accepted: LoadedReport[] = [];
    const errors: string[] = [];
    for (const file of Array.from(files).slice(0, 12)) {
      try { accepted.push(await importReportFile(file)); }
      catch (problem) {
        errors.push(`${file.name}: ${problem instanceof Error ? problem.message : "File không hợp lệ"}`);
      }
    }
    if (accepted.length) {
      setReports(prev => {
        // A manual import is an explicit user choice and must take precedence
        // over older API snapshots of the same instrument and horizon.
        const keys = new Set(accepted.map(item => reportKey(item.bundle)));
        const uniqueAccepted = accepted.filter((item, index) =>
          accepted.findIndex(other => reportKey(other.bundle) === reportKey(item.bundle)) === index
        );
        return [...uniqueAccepted, ...prev.filter(item => !keys.has(reportKey(item.bundle)))].slice(0, 50);
      });
      const first = accepted[0].bundle;
      setSelection({ symbol: first.instrument.symbol, instrumentType: first.instrument.instrument_type, horizon: first.horizon });
    }
    if (errors.length) setError(errors.join(" • "));
    setLoading(false);
  }

  function onLocalReport(loaded: LocalResponse) {
    // Do not splice GET/POST across different as_of_utc or snapshot digests.
    setReports(prev => [loaded, ...prev.filter(report =>
      report.bundle.snapshot_digest !== loaded.bundle.snapshot_digest ||
      report.bundle.instrument.symbol !== loaded.bundle.instrument.symbol ||
      report.bundle.instrument.instrument_type !== loaded.bundle.instrument.instrument_type ||
      report.bundle.horizon !== loaded.bundle.horizon ||
      (report.bundle.position_review !== null) !== (loaded.bundle.position_review !== null)
    )].slice(0, 50));
    setError("");
  }

  function handleDrop(event: DragEvent<HTMLElement>) {
    event.preventDefault();
    setDragging(false);
    if (event.dataTransfer.files.length) void handleFiles(event.dataTransfer.files);
  }
  function handleInputChange(event: ChangeEvent<HTMLInputElement>) {
    if (event.target.files?.length) void handleFiles(event.target.files);
    event.target.value = "";
  }

  return (
    <div className="page-shell">
      <header className="site-header">
        <div className="brand" aria-label="Besttime">
          <span className="brand-mark" aria-hidden="true">▥</span>
          <span><strong>besttime</strong><small>Đọc hiểu rủi ro thị trường</small></span>
        </div>
        <div className="header-tag"><span className="live-dot" /> Chỉ xem thông tin · Không giao dịch</div>
      </header>

      <main className="main-content">
        <section className="intro">
          <span className="eyebrow">GÓC NHÌN THỊ TRƯỜNG</span>
          <h1>Hiểu biến động, <span>trước khi quyết định.</span></h1>
          <p>Xem lịch sử giá, những mức dao động đã từng xảy ra và các tình huống giả định — trên một màn hình dễ đọc.</p>
        </section>

        <section className="toolbar card" aria-label="Bộ chọn báo cáo">
          <div className="toolbar-heading">
            <div><strong>Chọn báo cáo</strong><p>Chỉ hiển thị những file đã có dữ liệu.</p></div>
            <span className="library-count">{reports.length} file đã nạp</span>
          </div>
          <div className="selector-grid">
            <label>Đồng tiền
              <select value={selection.symbol} onChange={e => setSelection(p => ({ ...p, symbol: e.target.value }))}>
                {Array.from(new Set([...ALLOWED_SYMBOLS, ...reports.map(r => r.bundle.instrument.symbol)])).map(symbol =>
                  <option value={symbol} key={symbol}>{symbol.startsWith("BTC") ? "Bitcoin" : symbol.startsWith("ETH") ? "Ethereum" : symbol} · {symbol}</option>)}
              </select>
            </label>
            <label>Loại thị trường
              <select value={selection.instrumentType} onChange={e => setSelection(p => ({ ...p, instrumentType: e.target.value }))}>
                {MARKETS.map(market => <option key={market.value} value={market.value}>{market.label}</option>)}
              </select>
            </label>
            <label>Khoảng thời gian
              <select value={selection.horizon} onChange={e => setSelection(p => ({ ...p, horizon: e.target.value as Horizon }))}>
                <option value="4H">4 giờ</option><option value="24H">24 giờ</option><option value="72H">72 giờ</option>
              </select>
            </label>
          </div>
          <div className="toolbar-foot">
            <label className="upload-button">
              <input ref={inputRef} type="file" multiple accept=".json,application/json" onChange={handleInputChange} />
              <span aria-hidden="true">↥</span> Chọn file báo cáo
            </label>
            <span>File chỉ được đọc trên trình duyệt của bạn.</span>
          </div>
        </section>

        <LocalApiPanel selection={selection}
          reference={selected ? {
            referencePrice: selected.bundle.market_brief.snapshot_summary.reference_price ?? null,
            freshnessStatus: selected.bundle.market_brief.snapshot_summary.freshness_status,
            asOfUtc: selected.bundle.as_of_utc,
            snapshotDigest: selected.bundle.snapshot_digest,
            source: selected.source,
          } : null}
          onLoaded={onLocalReport} onError={setError} />

        <div className={`import-zone ${isDragging ? "is-dragging" : ""}`}
          onDragOver={event => { event.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={handleDrop}>
          {isLoading ? "Đang kiểm tra file…" : "Kéo và thả file báo cáo .json vào đây"}
        </div>
        {error && <div role="alert" className="message-error"><strong>Không thể tải báo cáo:</strong> {error}</div>}

        {selected ? <ReportView bundle={selected.bundle} rawText={selected.rawText} source={selected.source} /> :
          <section className="empty card">
            <div className="empty-icon" aria-hidden="true">▤</div>
            <h2>Chưa có dữ liệu cho lựa chọn này</h2>
            <p>Chọn một báo cáo đã nạp hoặc tải file JSON được xuất từ công cụ Python. Trang web không tự lấy giá từ sàn và không tạo số liệu minh họa.</p>
            {availableChoices.length > 0 && <div className="available-reports">
              <strong>Báo cáo đang có</strong>
              {availableChoices.map(choice =>
                <button key={choice.symbol + choice.instrumentType + choice.horizon}
                  type="button" onClick={() => setSelection(choice)}>
                  {choice.symbol} · {marketTypeLabel(choice.instrumentType)} · {choice.horizon}
                </button>)}
            </div>}
          </section>}
      </main>

      <footer className="site-footer">
        <p>{safetyNotice}</p>
        <p>Dữ liệu được xem tại thời điểm ghi trên báo cáo; không phải lời khuyên đầu tư hoặc giá trực tiếp.</p>
      </footer>
    </div>
  );
}
