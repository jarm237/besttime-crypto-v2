# Besttime-Crypto v2 — Canonical Research Status & Workflow

Trạng thái chốt đến **14/12/2026**: Historical & Simulation First, Economic-First Data Acquisition, independent OOS; forward chỉ xác nhận thêm độ bền.

> **Trạng thái:** `ACTIVE_OBSERVATION` · `CLOSED_NO_PROMOTABLE_CANDIDATE` · `LIVE_TRADING: DISABLED` · `NO_PEEKING: ENFORCED`.
> **Sơ đồ 1 (compact layout):** Sử dụng cạnh nối trực tiếp tới `subgraph` để hạn chế dây chéo trên GitHub/VS Code; nội dung verdict không đổi.
> Các nhánh đã đóng được giữ nguyên bằng chứng; không tự động mở lại bằng cách đổi tham số.

---

## 1. Sơ đồ tổng quan các chiến lược và trạng thái

```mermaid
flowchart TB
    ROOT["besttime-crypto-v2<br/>ACTIVE_OBSERVATION<br/>LIVE_TRADING: DISABLED<br/>NO_PEEKING: ENFORCED"]

    ROOT --> OPS["AUTONOMOUS OPERATIONS"]
    ROOT --> RES["ALPHA RESEARCH<br/>RESEARCH_ON_DEMAND"]

    subgraph BG["Dịch vụ chạy nền"]
        direction TB
        HAR["HAR-RV B2<br/>Protocol: LOCKED_V1<br/>Economic: HISTORICAL_NO_GO<br/>Forward: ACCUMULATING"]:::running
        NPIT["Native-PIT — 11 streams<br/>Prospective PIT Accumulation"]:::running
        BRIEF["Market Brief<br/>BLINDED / ON_DEMAND"]:::running
    end

    OPS --> BG

    subgraph DONE["Nghiên cứu đã thực hiện"]
        direction TB
        C4["C4: Volatility Applications<br/>NO_GO"]:::rejected
        F1["F1: BTC Spot-Perp Funding Carry<br/>REJECTED"]:::rejected
        F2["F2: Cross-Sectional Funding<br/>PROMOTION_REJECTED"]:::rejected
        O1["O1: Perp Orderflow<br/>REJECTED"]:::rejected
        E1["E1: Deribit Static Arbitrage<br/>CLOSED_NO_GO_SAMPLED<br/>Cross-Venue: NOT_EVALUABLE"]:::rejected
        E2["E2: Aave Long Reversal<br/>CLOSED_REJECTED"]:::rejected
        E2C["E2-C: Causal Short Continuation<br/>Economic: NO_GO_TESTED_CONTRACT<br/>Statistical: INCONCLUSIVE_LOW_SAMPLE"]:::rejected
        E2D["E2-D: Đảo chiều tiếp<br/>NOT_IMPLEMENTED — chống hậu nghiệm"]:::blocked
        TUL["Token Unlock PIT History<br/>DATA_BLOCKED"]:::blocked
    end

    RES --> DONE

    subgraph CLOSED["Vòng dự phòng đã chốt 14/12/2026"]
        direction TB
        XS["Cross-Sectional PIT Universe<br/>PARTIAL_DATA, universe hồi tố<br/>Independent OOS: NONE"]:::blocked
        CARRY["Slow Carry / COIN-M BTC Q2<br/>CLOSED_NO_GO_SAMPLED<br/>Commit 4f465d63"]:::rejected
        CME_DIR["CME directional roll<br/>NO_GO_G3_PAPER"]:::rejected
        CME_CAL["CME calendar spread<br/>DATA_BLOCKED — phạm vi hiện tại"]:::blocked
        ETF["ETF flows sau công bố<br/>DATA_BLOCKED — thiếu PIT published_at"]:::blocked
    end

    RES --> CLOSED
    RES --> GATE["Economic Admission Gate V2<br/>G1–G5 · Economic-First Data"]:::research
    GATE --> FUTURE["Chỉ mở nghiên cứu khi có<br/>cơ chế, PIT hoặc execution edge mới"]:::research

    classDef rejected fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    classDef blocked fill:#fef3c7,stroke:#d97706,color:#78350f
    classDef running fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef research fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
```

**Audit `HAR-RV B2 LOCKED_V1`:** Protocol `HAR_RV_FORWARD_EVAL_V1` được khóa tại commit `38c1bb1658a6cf19b25c1dc53102a7d8cb2fb95a` (2026-12-12T04:42:28Z); lock receipt tại commit `72ed6b3b2e88d34be74b37c4272697e92b9b2330` trên `origin/main`. Cửa sổ đánh giá prospective bắt đầu 2026-12-13T00:02:00Z, kết thúc trước 2027-06-11T00:02:00Z; earliest unblinded final evaluation 2027-06-13T00:30:00Z. Ba forecast pre-lock được loại khỏi primary population.

**Audit đóng vòng 14/12/2026:** Slow Carry Q2 2021–2026: `CLOSED_NO_GO_SAMPLED`, commit `4f465d637114a82c2bd3657c8f2a5186d461793c`; B1 optimistic excess 2024–2026 `+0,45%/năm`, B2 roll reference `+0,94%/năm`, đều dưới ngưỡng `DGS3MO + 2 điểm %/năm`. Phiếu G1–G5 trên giấy ngày 14/12: CME directional roll `NO_GO` về cơ chế; CME calendar spread và ETF flows `DATA_BLOCKED` trong phạm vi hiện tại. Không diễn giải các verdict này thành đánh giá toàn bộ thị trường. 

**Lưu ý về lịch sử nghiên cứu:** C4 là ứng dụng volatility; F1 là BTC spot-perp funding carry; F2 là cross-sectional funding; O1 là perp orderflow; E1 là Deribit static arbitrage. E2-D chưa được backtest. Token Unlock bị chặn bởi dữ liệu PIT, không được gộp vào F1/F2.

---

## 2. Sơ đồ quy trình nghiên cứu mới — Historical & Simulation First

```mermaid
flowchart TB
    START["Giả thuyết chiến lược mới"]:::process

    subgraph GATES["ECONOMIC ADMISSION GATE V2 — xét trên giấy"]
        direction TB
        G1["G1: Signal Lifetime<br/>Tín hiệu tồn tại đủ lâu so với độ trễ?"]:::process
        G2["G2: Edge After Friction<br/>Lợi thế có vượt phí, spread, slippage?"]:::process
        G3["G3: Economic Counterparty<br/>Ai trả phần bù rủi ro / chịu ma sát?"]:::process
        G4["G4: Causal Validity<br/>Kiểm soát look-ahead, bias, tail risk?"]:::process
        G5["G5: Independent Falsification<br/>PIT/OOS độc lập; chi phí nguồn dữ liệu?"]:::process
        G1 --> G2 --> G3 --> G4 --> G5
    end

    START --> G1
    G5 --> D1{"G1–G5 đạt?"}:::decision
    D1 -->|"Không"| R1["REJECT hoặc G5_DATA_UNRESOLVED"]:::stop
    D1 -->|"Có"| DATA["Dữ liệu lịch sử có provenance<br/>Reuse trước, paid khi approved"]:::process

    DATA --> SIM["Realistic Historical Simulation<br/>Fees, spread, slippage, funding,<br/>margin, liquidity, capacity"]:::process
    SIM --> DEV{"DEV Economic Screen<br/>Vượt chi phí và benchmark?"}:::decision
    DEV -->|"Không"| R2["REJECT_TESTED_CONTRACT"]:::stop
    DEV -->|"Có"| OOS["Independent Historical OOS<br/>Một lần, theo hợp đồng khóa trước"]:::process

    OOS --> D2{"OOS đạt yêu cầu?"}:::decision
    D2 -->|"Không"| R3["REJECT hoặc INCONCLUSIVE"]:::stop
    D2 -->|"Có"| PASS["INDEPENDENT_VALIDATION_PASS"]:::success

    PASS --> FWD["Forward Confirmation<br/>Bổ sung xác nhận độ bền;<br/>không chặn nghiên cứu mới"]:::process
    FWD --> D3{"Tổng thể đủ bằng chứng?"}:::decision
    D3 -->|"Không"| R4["NOT_PROMOTED"]:::stop
    D3 -->|"Có"| PROMO["CANDIDATE FOR PROMOTION<br/>LIVE_TRADING vẫn DISABLED"]:::success

    classDef stop fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    classDef process fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef success fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef decision fill:#fef3c7,stroke:#d97706,color:#78350f
```

**Thứ tự bắt buộc:** `G1–G3 trên giấy → G4 Causal Validity → G5 Independent Falsification + Data Economic Feasibility → Historical PIT + realistic simulation → DEV economic screen → independent OOS → forward confirmation`. Chỉ khảo giá vendor khi giả thuyết đã vượt G1–G3; forward không chặn nghiên cứu.

---

## 3. Sơ đồ bài học E2 → E2-C

```mermaid
flowchart TB
    A["E2: Aave Long Reversal<br/>0/9 cấu hình gross dương<br/>CLOSED_REJECTED"]:::failed
    B["Quan sát Short hậu nghiệm trên DEV<br/>Gross +44.18 bps — chưa phải alpha"]:::warning
    C["Audit retrospective clustering<br/>LOOK-AHEAD CONFIRMED<br/>15/22 clusters: sự kiện đầu chưa đủ 10 WETH"]:::warning
    D["Causal Threshold Crossing<br/>Rolling 60 phút, ngưỡng 10 WETH<br/>Cooldown 60 phút, re-arm dưới ngưỡng"]:::checked
    E["DEV: 27 causal triggers<br/>Short gross +26.25 bps<br/>Net 22bps cost: +4.25 bps"]:::checked
    F["Locked historical holdout: 9 triggers<br/>Short net: -55.85 bps<br/>MAE p95: 339.15 bps"]:::failed
    G1["Thống kê:<br/>INCONCLUSIVE_LOW_SAMPLE"]:::warning
    G2["Kinh tế:<br/>NO_GO_TESTED_CONTRACT"]:::failed
    H["E2-C CLOSED<br/>Không đảo chiều E2-D<br/>Không tối ưu threshold hoặc kéo dài OOS để cứu"]:::failed

    A --> B --> C --> D --> E --> F
    F --> G1 --> H
    F --> G2 --> H

    classDef warning fill:#fef3c7,stroke:#d97706,color:#78350f
    classDef failed fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    classDef checked fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
```

**Tham số E2-C đã đối chiếu với code tại commit `d64cdeb987ac37278904f6ec915568945987e998`:** `THRESHOLD_WETH = 10.0`, `ROLLING_WINDOW_S = 3600`, `COOLDOWN_S = 3600`. Original E2 dùng **inter-event gap 60 phút** để gom cụm hậu nghiệm; đó không phải rolling window 60 phút của E2-C.

---

## 4. Nguyên tắc cuối cùng

> **Lịch sử BTC/ETH 2020–2026 đã được nghiên cứu nhiều lần: đủ để loại nhanh một hợp đồng chiến lược không khả thi, nhưng không đủ một mình để promotion.** Dữ liệu OHLCV và giả lập khớp lệnh là proxy nếu chưa chứng minh được khả năng thực thi thực tế.

- **Historical Data First:** ưu tiên dữ liệu lịch sử có PIT và provenance phù hợp.
- **Realistic Simulation First:** tính đầy đủ ma sát giao dịch, vốn, thanh khoản và rủi ro.
- **Economic Screening Before OOS:** không tiêu hao OOS sạch cho ứng viên thất bại trên DEV.
- **Independent OOS:** kiểm chứng theo hợp đồng khóa trước, tránh tối ưu hậu nghiệm.
- **Forward Last:** xác nhận thêm độ bền, **không bắt toàn dự án chờ 3–6 tháng** để khám phá alpha.
- **LIVE_TRADING: DISABLED** · **NO_PEEKING: ENFORCED**.

*Ghi chú kỹ thuật: các diagram là mã Mermaid nguồn, không phải SVG/CSS đã render.*
 
---

## 5. Economic-First Data Acquisition — policy 14/12/2026

**Mục tiêu:** Cho phép nguồn trả phí, nhưng chọn theo **PIT integrity, economic decision value, independent falsification, tổng chi phí sở hữu và tốc độ ra quyết định**. Ưu tiên dữ liệu sẵn có; miễn phí không còn là điều kiện bắt buộc; không mua chỉ vì có vendor.

### Ba rào chắn

1. **G1–G3 trên giấy trước vendor:** signal lifetime đủ dài, edge tiềm năng sau phí và counterparty có cơ chế kinh tế đáng tin cậy. G4 causal validity vẫn bắt buộc trước thử nghiệm. Không khảo giá đồng loạt các nhánh cũ.
2. **Sample/trial thực tế trước full purchase:** kiểm tra `published_at_utc`/`as_of_timestamp`, lịch sử phiên bản/sửa đổi, listing/delisting, hợp đồng bị thay mã, lịch sử availability, độ phủ, bid/ask nếu liên quan và điều kiện license. **Trả phí không mặc nhiên PIT sạch.**
3. **Phê duyệt ngân sách rõ ràng:** đánh giá giá mua, tích hợp, giấy phép, phí định kỳ, thời gian và khả năng ra verdict `GO/NO_GO`; agent không được tự mua dữ liệu.

### G5: Independent Falsification & Acquisition Status

Không mở thêm gate mới: `DATA_ECONOMIC_FEASIBILITY` thuộc G5. Giữ **G5 research verdict** tách khỏi **acquisition status**.

- **Nếu dữ liệu PIT độc lập đã đủ trong kho:** `G5: PASS_EXISTING_DATA`, `acquisition: NOT_REQUIRED`. Không ép vào bốn trạng thái mua dữ liệu. Dữ liệu OOS cũ đã bị xem kết quả chỉ phục vụ falsification, không tự đủ điều kiện promotion.
- **Nếu cần dữ liệu bên ngoài:** gán đúng một trong bốn trạng thái:

| G5 acquisition status | Quy tắc |
| --- | --- |
| `DATA_NOT_AVAILABLE` | Chưa xác minh được nguồn phù hợp; không tự mở collector. |
| `DATA_COMMERCIALLY_AVAILABLE` | Đã thấy vendor/sản phẩm ứng viên, nhưng sample PIT và chi phí **chưa được duyệt**. Không tự động PASS. |
| `DATA_ECONOMICALLY_UNJUSTIFIED` | Chi phí mua/tích hợp/license không xứng giá trị falsification, hoặc G2 không khả thi; không mua. |
| `DATA_ACQUISITION_APPROVED` | Sample đã xác minh PIT/provenance, phạm vi, chi phí và license rõ ràng; **chủ dự án chấp thuận rõ ràng** trước mua. |

Sau mua vẫn cần kiểm tra dataset giao thật, PIT availability và independent OOS. `DATA_COMMERCIALLY_AVAILABLE` không đồng nghĩa `G5: PASS`; `DATA_ACQUISITION_APPROVED` không đồng nghĩa promotion.

### Giữ nguyên closure và vận hành

Các `NO_GO` đã khóa không tự mở lại vì có dữ liệu trả phí. Các `DATA_BLOCKED` trong lịch sử giữ nguyên nhãn đúng bối cảnh; khi có giả thuyết mới vượt G1–G3 mới dùng trạng thái G5 chi tiết. Không khảo giá hàng loạt, không tự mua, không xây pipeline hay chạy backtest mặc định.

`ACTIVE_OBSERVATION` · `CLOSED_NO_PROMOTABLE_CANDIDATE` · `RESEARCH_ON_DEMAND` · `HAR_RV_FORWARD: PROTOCOL_LOCKED` · `NO_PEEKING: ENFORCED` · `LIVE_TRADING: DISABLED`.
