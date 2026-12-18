# Besttime Crypto v2 — Kiến trúc hiện tại (snapshot 18/12/2026)

> **Architecture snapshot:** 2026-12-18 (Asia/Ho_Chi_Minh)  
> **Repository:** [jarm237/besttime-crypto-v2](https://github.com/jarm237/besttime-crypto-v2)  
> **Canonical code baseline được khảo sát:** [`origin/main@2d2b2322efdbac1d4c5282181b523044c8eb7198`](https://github.com/jarm237/besttime-crypto-v2/commit/2d2b2322efdbac1d4c5282181b523044c8eb7198)  
> **P1/P2/P3:** `CLOSED_PASS / MERGED_CI_PASS` · **P4:** `NOT_STARTED`  
> **Scope:** snapshot mã nguồn đã merge, không phải chứng nhận trạng thái vận hành tức thời; không phải hệ thống trading/alpha đang bật.

Bản này cập nhật snapshot kiến trúc ngày 15/12/2026 (được giữ nguyên trong thư viện tài liệu, **không** phải file hiện diện trên `main`). Các trạng thái trước đó như “P2 chưa triển khai”, “P3 chưa bắt đầu”, “P4 chưa có web UI” chỉ đúng tại mốc cũ, không còn là mô tả của `main@2d2b2322`.

## 1. Trạng thái release canonical

| Phạm vi | Mốc merge vào `main` | Chứng cứ release | Trạng thái |
|---|---|---|---|
| P1 — Descriptive-Only Risk Profile | [`d1fad3df4fec30cd86d945cf28b66b4b749cfff0`](https://github.com/jarm237/besttime-crypto-v2/commit/d1fad3df4fec30cd86d945cf28b66b4b749cfff0) | [PR #1](https://github.com/jarm237/besttime-crypto-v2/pull/1), [CI #49370838078](https://github.com/jarm237/besttime-crypto-v2/actions/runs/49370838078) | `CLOSED_PASS` |
| P2 — Market Risk Intelligence | [`8fbe6a8f1667b9975e57a248e6c0fdb664f51d14`](https://github.com/jarm237/besttime-crypto-v2/commit/8fbe6a8f1667b9975e57a248e6c0fdb664f51d14) | [PR #2](https://github.com/jarm237/besttime-crypto-v2/pull/2) | `CLOSED_PASS` |
| P3 — Product Delivery (React / Native-PIT-first) | [`2d2b2322efdbac1d4c5282181b523044c8eb7198`](https://github.com/jarm237/besttime-crypto-v2/commit/2d2b2322efdbac1d4c5282181b523044c8eb7198) | [PR #3](https://github.com/jarm237/besttime-crypto-v2/pull/3), [post-merge CI #50295650129](https://github.com/jarm237/besttime-crypto-v2/actions/runs/50295650129) | `CLOSED_PASS` |
| P4 — Local Read-Only API | Chưa có | Đặc tả/PR riêng dự kiến, chưa có implementation | `NOT_STARTED` |

Mốc P3 xác nhận **MVP đọc file báo cáo JSON thủ công end-to-end**; không ngầm suy ra đã có backend HTTP phục vụ React, cập nhật tự động, predictive alpha hay khả năng giao dịch. `OPPORTUNITY_STATUS=NO_VALIDATED_OPPORTUNITY`; `LIVE_TRADING=DISABLED`.

## 2. Logical architecture — code đang tồn tại và ranh giới tách biệt

```mermaid
flowchart LR
    subgraph PUB["A. Public market sources"]
        BS["Binance Spot / USD-M public GET"]
        DR["Deribit public GET (optional)"]
        AR["Historical ZIP / research archives"]
    end
    subgraph ACQ["B. Native-PIT acquisition (independent writer)"]
        W["pit_collector.worker / client<br/>9 Binance + optional 2 Deribit streams"]
        M[("manifest.db + verified zstd blobs<br/>append-only captures / seals")]
        W --> M
    end
    subgraph RES["C. Historical research (non-product)"]
        DS["dataset / features / targets"]
        R["Experiment / triage evidence<br/>NO_NEW_ALPHA_CANDIDATE"]
        DS --> R
    end
    subgraph FW["D. Frozen HAR-RV forward (separate ledger)"]
        H["forward_har.py<br/>frozen B2 / 1D + 3D"]
        L[("har_rv_forward.sqlite<br/>blinded outcome ledger")]
        H --> L
    end
    subgraph PRODUCT["E. Read-only P1–P3 product (merged on main)"]
        MB["Default operational Market Brief<br/>blinded HAR-RV health only"]
        P1["P1: risk_contract / risk_geometry<br/>descriptive risk & deterministic geometry"]
        P2["P2: p2_contracts / p2_engine<br/>market brief / stress / position review"]
        WB["P3: web_export.py<br/>versioned JSON bundle"]
        UI["P3: React + TypeScript<br/>manual JSON upload / Vietnamese UI"]
        P1 --> P2 --> WB --> UI
    end
    subgraph NEXT["F. Not implemented"]
        API["P4 Local Read-Only API<br/>contract-first only"]
    end
    BS --> W
    DR --> W
    AR --> DS
    M -. "verified PIT read-only" .-> DS
    M -. "operational status RO" .-> MB
    M -. "native closed 5m bars / causal as-of RO" .-> P1
    M -. "native 5m / derivatives RO" .-> P2
    AR -. "optional historical context<br/>never replaces operational price" .-> P2
    BS --> H
    L -. "blinded operational metadata ONLY" .-> MB
    P2 -. "future API adapter, not connected" .-> API

    GOV["GOVERNANCE<br/>NO_VALIDATED_OPPORTUNITY / LIVE_TRADING DISABLED<br/>No outcome peeking, trading or API credentials"]
    GOV -.- PRODUCT
    GOV -.- FW
```

**Chú giải:** Nét liền là pipeline/quan hệ xử lý đã triển khai; nét đứt là cạnh đọc một chiều với chính sách provenance, hoặc một đề xuất tương lai được ghi nhãn rõ. Nhánh `Default operational Market Brief` (blinded monitoring) tách biệt với P1 `--risk-profile`, vốn chủ động **từ chối** `--forecast-root`. Không có đường dữ liệu từ ledger outcome HAR-RV vào tính toán P1/P2/P3, không có đường từ UI tới order execution.

## 3. Cấu trúc repository đã xác minh trên baseline

```text
besttime-crypto-v2/
├── pit_collector/
│   ├── config.py                 # nine Binance streams; optional two Deribit
│   ├── worker.py / client.py    # explicit collector writer / public GET
│   ├── storage.py               # manifest and content-addressed evidence
│   ├── reconciler.py / sealer.py / views.py
│   └── compression.py / schema_fp.py
├── pit_research/
│   ├── dataset.py / historical.py / historical_derivatives.py
│   ├── features.py / targets.py / baselines.py / comparisons.py
│   ├── forward_har.py           # frozen forward research / separate ledger
│   ├── market_brief.py          # operational Market Brief / P1 entrypoint
│   ├── risk_contract.py         # P1 frozen identity/position/assumption types
│   ├── risk_geometry.py         # P1 risk and pure scenario calculations
│   ├── coinm_math.py            # independent inverse COIN-M helpers
│   ├── p2_contracts.py          # P2 requests / assessments
│   ├── p2_engine.py             # P2 snapshot / brief / stress / position
│   ├── p2_cli.py                # optional P2 CLI
│   ├── native_pit_bars.py       # P3.3 exact-symbol native 5m bar reader
│   ├── web_export.py            # P3 deterministic bundle / provenance
│   └── p3_field_validation.py  # FT-01–FT-04 field runner
├── web/
│   ├── src/App.tsx
│   ├── src/components/ReportView.tsx
│   ├── src/types/riskContract.ts
│   ├── src/lib/viText.ts
│   ├── src/styles.css
│   └── package.json / vite.config.ts / README.md
├── tests/
│   ├── test_risk_profile_p1.py / test_p2_risk_intelligence.py
│   ├── test_native_pit_bars_p3.py / test_p3_field_validation.py
│   └── test_web_export_p3.py
├── .github/workflows/ci.yml
├── HAR_RV_FORWARD_EVAL_PROTOCOL_V1.md / HAR_RV_FORWARD_EVAL_PROTOCOL_V1_LOCK.yaml
├── P1_DESCRIPTIVE_RISK_PROFILE_REPORT_20261215.md
├── P3_PRODUCT_DELIVERY_SPEC.md / P3_FIELD_VALIDATION_REPORT.md
└── pyproject.toml
```

Các đường dẫn trên là file thực sự tồn tại tại baseline đã khảo sát (một số module nghiên cứu khác được lược bớt khỏi sơ đồ). Không có source server P4 hay HTTP endpoint P4 trên `main`.

## 4. Native-PIT collector và ranh giới storage

### 4.1. Topology collector

File [`pit_collector/config.py`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/pit_collector/config.py) xác nhận bộ 9 Binance mặc định: `um_oi_now`, `um_oi_hist5`, `um_premium`, `um_funding_settled`, `um_funding_config`, `um_exchange_info`, `spot_kline_5m`, `um_kline_5m` và `um_clock`. Tùy chọn thêm `deribit_dvol_btc` và `deribit_opt_summary_btc` tạo cấu hình 11 streams. Native klines mặc định là **BTCUSDT Spot và USD-M 5m, lấy 15 cây/lượt mỗi 3600 giây**; không có COIN-M native kline stream mặc định, không được xem ETH là đã được thu thập nếu thiếu bản ghi ETH thực.

`pit_collector` là **writer riêng** với `manifest.db`, blob nén xác thực, reconciliation/sealing và lock. Reader `pit_research` chỉ được truy cập qua SQLite URI `mode=ro`, không nâng historical backfill/ZIP thành capture native, không thay đổi capture hay seal.

**Tình trạng vận hành không đồng nghĩa code status.** Operator đã báo cáo `PRAGMA quick_check=ok` cho cả Native-PIT và HAR-RV sau merge P3; đây là **bằng chứng health cục bộ tại thời điểm kiểm tra**, không phải chứng nhận tức thời liên tục hay bằng chứng các stream luôn fresh. Lịch collector theo giờ và ngưỡng giá mới 900 giây có thể khiến UI hiện STALE giữa hai lần thu thập; không che điều này bằng archive.

### 4.2. Native-PIT-first 5m bar reader

[`native_pit_bars.py`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/pit_research/native_pit_bars.py) xác nhận source, endpoint, stream ID, symbol, interval `5m` và capture origin (`NATIVE_REALTIME` / `NATIVE_LATE`); chỉ sử dụng capture thành công với blob có SHA-256 hợp lệ.

- Chấp nhận nến 5 phút **đã đóng**, `close_time_ms < as_of_ms`, `close_time_ms <= response_received_ms <= as_of_ms`.
- Lấy phiên bản nến **đóng** được nhận sớm nhất cho cùng `open_time_ms`; giữ `bar_available_at_ms` theo chính `response_received_ms` từng nến, không sử dụng bản sửa đến muộn để thay quá khứ.
- Nếu thiếu source native đúng instrument hoặc nến cuối đã quá hạn, `reference_price` phải là **unavailable/STALE**; không điền giá archive.
- Cho phép archive lịch sử **tùy chọn** ở phía trước nến Native-PIT đầu tiên, dán nhãn `NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE`. Archive không có quyền nâng trạng thái độ mới vận hành.
- Đọc lại ở `--btc-as-of` cũ chỉ là replay có cutoff rõ ràng, không có nghĩa giá hiện tại tươi.

## 5. Historical research — giữ tách biệt khỏi product

`pit_research/{dataset,features,targets,baselines,comparisons,historical*}.py` và các nghiên cứu G/N/C/F/O/Track A/M1/M2 phục vụ phân tích/quản trị nghiên cứu, **không** tự tạo lệnh hoặc khuyến nghị. Portfolio triage tại giai đoạn này: **18 hướng được rà soát; 16 loại, 2 thiếu dữ liệu**; không có alpha candidate mới được chấp nhận (`NO_NEW_ALPHA_CANDIDATE`).

Kết quả diagnostic/reconstructed historical PIT có provenance riêng; không đổi thành prospective holdout. V1 repo `besttime-crypto` là legacy ngoài v2, không port trực tiếp orchestration/execution vào sản phẩm Risk Intelligence.

## 6. HAR-RV forward — protocol giữ nguyên, không đọc outcome

- Code: [`pit_research/forward_har.py`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/pit_research/forward_har.py).
- Protocol: [`HAR_RV_FORWARD_EVAL_PROTOCOL_V1.md`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/HAR_RV_FORWARD_EVAL_PROTOCOL_V1.md).
- Frozen model: `B2_Pure_HAR_RV_v1.0` (1D/3D volatility targets), 180 daily UTC issuance slots bắt đầu `2026-12-13T00:02:00Z`; lịch issuance độc lập với Native-PIT collector.
- Slot cuối `2027-06-10T00:02:00Z`; outcome 3D cuối dự kiến mature `2027-06-13T00:15:00Z`; **mốc đánh giá unblinded sớm nhất: `2027-06-13T00:30:00Z`**.
- Trước khi mở khóa, chỉ theo dõi dữ liệu vận hành được protocol cho phép (coverage, issuance, integrity), không xem performance/QLIKE hay forecast-vs-outcome calibration; không refit/thay feature theo outcome.
- `har_rv_forward.sqlite` là ledger riêng do HAR-RV writer quản lý. P1/P2/P3 không được đọc outcome bị làm mù; Market Brief có thể cung cấp **blinded status** phù hợp protocol.

## 7. Product P1 — Descriptive-only Risk Profile

P1 đã merge, có `InstrumentIdentity` (venue/type/symbol), `RiskProfileRequest`, optional `HypotheticalPosition` và `CostAssumptions`. `risk_geometry.py` cung cấp realized volatility, historical excursions, EWMA baseline bị giới hạn, geometry giả định, phí/SL/TP/break-even và biên thanh lý ước tính có điều kiện. `coinm_math.py` độc lập cho inverse COIN-M.

- Các block giữ status riêng `VALID`, `BASELINE_ONLY`, `INSUFFICIENT_DATA`, `NOT_AUTHORIZED`; không chuyển thiếu dữ liệu thành 0.
- Scenario calculations không phải xác suất stop-hit, xác suất thắng, khuyến nghị entry/stop, hay lợi nhuận tối đa được bảo đảm.
- Input từ Spot, USD-M perpetual, COIN-M delivery không được proxy lẫn nhau; lịch sử chưa đủ phải phản ánh đúng.
- P1 CLI ở `market_brief.py` là read-only; default operational Market Brief và opt-in descriptive Risk Profile vẫn là đường đọc riêng.

## 8. Product P2 — Market Risk Intelligence (đã merge)

P2 hiện triển khai trong [`p2_contracts.py`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/pit_research/p2_contracts.py) và [`p2_engine.py`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/pit_research/p2_engine.py), **không còn là nhánh Scenario Comparison chưa viết code** như snapshot 15/12.

```text
MarketRiskBriefRequest + instrument + as_of_utc + horizon (4H / 24H / 72H)
    -> load_shared_market_snapshot() (Native-PIT + optional historic context)
    -> build_market_risk_brief()           # default, no position
    -> build_stress_grid()                 # symmetric +/-1,2,5,10%
    -> optional build_position_risk_review() # explicit hypothetical position
    -> assessments: snapshot_digest, request_digest, code_version,
       per-block status, caveats, provenance
```

- Market Risk Brief tách dữ liệu giá, biến động lịch sử, excursion, derivatives, trạng thái thiếu dữ liệu; không yêu cầu người dùng có vị thế.
- Stress grid là biến đổi giá **giả định, không phải dự báo**; phân phối lịch sử chỉ hiển thị khi đủ mẫu.
- Position Risk Review là đánh giá vị thế/giả định nhập sẵn; lỗ SL, phí vào/ra, trượt giá, funding sensitivity và liquidation boundary được tính trong **Python**, không phải trong browser.
- Thiếu TP slippage, funding, liquidation fee hoặc mark-price convention phải hạ cấp chỉ tiêu liên quan (`INSUFFICIENT_DATA`), không tự điền 0 hay quy tắc sàn chưa xác minh.
- Dữ liệu Native PIT vận hành được tách với archive lịch sử: reference price chỉ từ nến Native còn fresh, không lấy giá archive thế vào khi STALE.
- `code_version`, request hashes, snapshot lineage và status/caveat giúp tái lập; `NO_VALIDATED_OPPORTUNITY` tiếp tục là policy sản phẩm.

## 9. Product P3 — Web-first / Native-PIT-first (đã merge)

P3 gồm [`native_pit_bars.py`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/pit_research/native_pit_bars.py), [`p3_field_validation.py`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/pit_research/p3_field_validation.py), [`web_export.py`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/pit_research/web_export.py) và `web/` React + TypeScript.

```mermaid
flowchart LR
    NC[("Native-PIT manifest.db<br/>verified raw zstd")]
    NX["P3 exact 5m native bar reader<br/>first-received close / as-of"]
    AX["Historical archive loader<br/>optional older bars"]
    P2["P2 Python<br/>Market Brief / Stress / Position Review"]
    X["web_export.py<br/>besttime-p3-web-bundle-v1 JSON"]
    F[("Static JSON file<br/>manual import")]
    UI["React TS (offline-first)<br/>Vietnamese report, audit drawer"]

    NC --> NX --> P2 --> X --> F --> UI
    AX -. "earlier historic bars only<br/>explicit mixed provenance" .-> P2
```

### 9.1. Runtime product contract

- `web_export.py` validates matching `instrument`, `as_of_utc`, `horizon`, `snapshot_digest`, `code_version` across reports; preserves the original P2 assessment data and distinct request digests.
- Serialization is deterministic: sorted keys, UTF-8, no non-finite JSON, trailing LF; report file is read from local disk and uploaded **only into browser memory** for viewing. No automatic exchange fetch or P4 HTTP client.
- React labels `OBSERVED_AT_AS_OF` / `HISTORICAL_REPLAY` / `STALE` / `INSUFFICIENT_DATA` honestly; when STALE, hides actionable price and calculated shock prices; independent telemetry can remain available with independent status.
- Four UI sections: observation time and reference; historic volatility/excursion (may be unavailable); hypothetical stress ±1/2/5/10%; optional Python position review (fees, funding sensitivity, conditional liquidation). Detailed drawer exposes as-of, provenance, request digests, code version and raw JSON export/copy.
- Local manual report import still required per refresh. **No auto polling, local read-only HTTP server, position submission API, web math, trading action, broker adapter or login.**

### 9.2. P3 field acceptance summary

[`P3_FIELD_VALIDATION_REPORT.md`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/P3_FIELD_VALIDATION_REPORT.md) records AC1–AC6 as PASS within the declared reviewer-walkthrough scope. Operator tested `fresh` at `2026-12-17T10:12:31Z` with last closed 5m candle `09:59:59.999Z`, then `stale` at `10:15:34Z` (>900 sec) against the same candle. FT-01 FRESH, FT-02 position with explicit assumptions, FT-03 BTC partial/ETH no-proxy, and FT-04 STALE all passed Python checks and core React screenshots.

FT-02 reproduced cost/funding/liquidation amounts from Python rather than computing them in React. FT-04 rendered “Dữ liệu đã cũ / Không có giá hợp lệ” and suppressed stress prices. Original downloaded JSON SHA-256 matched the Python file; copied JSON on Windows had LF→CRLF clipboard normalization with identical content after normalization. **AC6 was a reviewer screenshot walkthrough, not a recruited novice-user usability study**.

## 10. CI, product governance và runtime health

### 10.1. CI/release boundary

[`.github/workflows/ci.yml`](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/.github/workflows/ci.yml) runs offline Python suites (P1/P2 and full tests) and web TS/Vitest/build on PR/push; no live collector DB, archive or exchange credentials required. P3 [post-merge CI #50295650129](https://github.com/jarm237/besttime-crypto-v2/actions/runs/50295650129) completed SUCCESS on the exact merge commit.

### 10.2. Quy tắc an toàn xuyên lớp

| Biên giới | Ràng buộc canonical |
|---|---|
| Public acquisition → Native-PIT | GET-only capture; append-only manifest, raw digest and sealing |
| Native-PIT → product | SQLite `mode=ro`, strict as-of and per-bar `response_received_ms` cutoff |
| Archive → product | Optional historical supplement only; never make operational stale price fresh |
| Instrument | Exact venue/type/symbol; no BTC→ETH, Spot→USD-M, USD-M→COIN-M substitution |
| Research → product | NO_NEW_ALPHA_CANDIDATE, no promotion from historical backtest |
| Frozen HAR-RV → P1/P2/P3 | Blinded health metadata only; no outcome peeking before preregistered date |
| P2 → P3 | Python owns numeric calculations; TS display only, no implied trade recommendation |
| Trading / credentials | `LIVE_TRADING=DISABLED`; no real-order pipeline, API keys or brokerage auth in v2 MVP |
| Local file privacy | No auto-upload of personal position reports; do not commit `manifest.db` or private JSON |

### 10.3. Tách “code readiness” và “runtime health”

| Thông tin | Nguồn và mức xác nhận |
|---|---|
| P1/P2/P3 merge và CI | GitHub canonical, xác minh theo SHA/run |
| P3 FT01–FT04 | Operator terminal + browser screenshots; chi tiết trong P3 field report |
| Native-PIT / HAR-RV DB `PRAGMA quick_check=ok` | Operator reported sau P3 merge; **không** là lần kiểm tra trực tiếp của tài liệu này |
| Stream health/freshness hiện tại | Chỉ xác định bằng collector health / manifest tại thời điểm thực tế, không suy từ GitHub |
| HAR-RV prospective effectiveness | `BLINDED / NOT_ELIGIBLE_FOR_UNBLINDING` trước `2027-06-13T00:30:00Z` |

## 11. P4 — kế hoạch độc lập, chưa triển khai

**Tên đúng:** `P4 Local Read-Only API` (`NOT_STARTED`), không còn gọi P4 là dashboard web đầu tiên. P3 đã có React static report viewer; P4 chỉ dự kiến loại bỏ thao tác chạy Python rồi nhập file JSON thủ công cho những báo cáo cần cập nhật.

Thiết kế dự kiến **chưa được khóa hợp đồng hay commit trong snapshot này**: API Python chỉ bind localhost, health/read-only market risk, optional stateless hypothetical position review, strict input/body/origin limits, no-store caching, and reuse P2 assessments and P3 JSON serialization without rerunning browser math. Existing manual JSON import remains fallback. Tách thành **PR hợp đồng riêng**, không hiện thực API trong PR kiến trúc; không dùng HAR-RV outcome, không mở sàn hay trading API.

## 12. Nguồn baseline và ghi chú phiên bản

- [Main canonical code `2d2b2322`](https://github.com/jarm237/besttime-crypto-v2/commit/2d2b2322efdbac1d4c5282181b523044c8eb7198)
- [P1 PR #1](https://github.com/jarm237/besttime-crypto-v2/pull/1) · [P2 PR #2](https://github.com/jarm237/besttime-crypto-v2/pull/2) · [P3 PR #3](https://github.com/jarm237/besttime-crypto-v2/pull/3)
- [P3 Post-merge CI](https://github.com/jarm237/besttime-crypto-v2/actions/runs/50295650129)
- [P1 report](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/P1_DESCRIPTIVE_RISK_PROFILE_REPORT_20261215.md)
- [P3 product contract](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/P3_PRODUCT_DELIVERY_SPEC.md) · [P3 field verdict](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/P3_FIELD_VALIDATION_REPORT.md)
- [HAR-RV forward governance protocol](https://github.com/jarm237/besttime-crypto-v2/blob/2d2b2322efdbac1d4c5282181b523044c8eb7198/HAR_RV_FORWARD_EVAL_PROTOCOL_V1.md)
- Tài liệu trước: `besttime_crypto_v2_current_architecture_2026-12-15.md` trong thư viện tài liệu người dùng; snapshot 15/12 không bị sửa hay thay thế.
