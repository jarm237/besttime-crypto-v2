# Besttime-Crypto v2 — Canonical Research Status & Workflow

Phản ánh trạng thái nghiên cứu đã khóa và quy trình mới: **ưu tiên dữ liệu lịch sử, giả lập thực tế và OOS độc lập; forward chỉ dùng để xác nhận thêm độ bền, không nằm trên critical path khám phá alpha**.

> **Trạng thái:** `ACTIVE_OBSERVATION` · `LIVE_TRADING: DISABLED` · `NO_PEEKING: ENFORCED`.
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
    RES --> GATE["Economic Admission Gate V2<br/>G1–G5"]:::research

    subgraph NEXT["Hướng giả thuyết mới — chưa được phê duyệt"]
        direction TB
        XS["Cross-Sectional<br/>Cần cơ chế mới, khác F2/CARM"]:::research
        CARRY["Slow Carry / Term Structure<br/>Cần cơ chế mới, khác F1"]:::research
        FLOW["Scheduled Institutional Flows<br/>Kiểm tra PIT và khả năng bác bỏ"]:::research
    end

    GATE --> NEXT

    classDef rejected fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    classDef blocked fill:#fef3c7,stroke:#d97706,color:#78350f
    classDef running fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef research fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
```

**Audit `HAR-RV B2 LOCKED_V1`:** Protocol `HAR_RV_FORWARD_EVAL_V1` được khóa tại commit `38c1bb1658a6cf19b25c1dc53102a7d8cb2fb95a` (2026-12-12T04:42:28Z); lock receipt tại commit `72ed6b3b2e88d34be74b37c4272697e92b9b2330` trên `origin/main`. Cửa sổ đánh giá prospective bắt đầu 2026-12-13T00:02:00Z, kết thúc trước 2027-06-11T00:02:00Z; earliest unblinded final evaluation 2027-06-13T00:30:00Z. Ba forecast pre-lock được loại khỏi primary population.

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
        G5["G5: Independent Falsification<br/>Có dữ liệu độc lập để bác bỏ nhanh?"]:::process
        G1 --> G2 --> G3 --> G4 --> G5
    end

    START --> G1
    G5 --> D1{"G1–G5 đạt?"}:::decision
    D1 -->|"Không"| R1["REJECT hoặc DATA_BLOCKED"]:::stop
    D1 -->|"Có"| DATA["Dữ liệu lịch sử<br/>Tải / tái dựng PIT và provenance"]:::process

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

**Thứ tự bắt buộc:** `G1–G5 trên giấy → Historical PIT + realistic simulation → DEV economic screen → independent OOS → forward confirmation`. Forward không phải điều kiện bắt buộc để bắt đầu hoặc tiếp tục nghiên cứu giả thuyết khác.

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