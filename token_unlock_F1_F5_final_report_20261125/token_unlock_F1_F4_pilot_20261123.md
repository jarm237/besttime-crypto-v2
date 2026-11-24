# F1–F4 Token Unlock Historical PIT Pilot — audit sơ bộ

**Thời điểm kiểm toán:** 2026-11-23 (giờ Việt Nam). **Phạm vi:** STRK, WLD, ARB. **Không chạy giao dịch/backtest, không mua dữ liệu, không sửa v1.**

## Executive verdict

- `F1_SOURCE_DISCOVERY=PARTIAL_PASS`: nguồn lịch và lịch sửa unlock công khai tìm được cho cả 3 token; source version completeness chưa chứng minh.
- `F2_HISTORICAL_RECONSTRUCTION=PARTIAL`: STRK/WLD xác nhận thay đổi lịch; ARB có lịch được thông báo từ 2023; chưa chứng minh chuỗi phiên bản đầy đủ và content-as-of.
- `F3_MARKET_FEASIBILITY=PARTIAL`: biết ngày giờ niêm yết, xác nhận có perp; chưa lấy được bản ghi fundingRate/klines thực tế qua công cụ hiện tại.
- `F4_BUILD_VS_BUY_COST=NOT_MEASURED`: chưa đo thời gian kỹ sư thao tác ngoài phiên; chưa có cơ sở ước lượng phút/token để nhân lên 50–100 token.
- `F5_VERDICT=NOT_REACHED`. Không kết luận có edge kinh tế hoặc PIT fully clean.

## F1: Các nguồn thực sự kiểm tra

- `DefiLlama/emissions-adapters`: GitHub API báo **404** tại thời điểm kiểm tra; bản fork `0xnirmal/emissions-adapters` có quyền public, nhưng **không xác nhận còn cập nhật**. Repo `DefiLlama/DefiLlama-Adapters` vẫn public; đây là repo TVL adapters khác, không được đánh đồng là emissions data source.
- Tokenomics official: Arbitrum blog từ 2023, World official 2024; STRK lịch cũ và cập nhật có báo chí ghi ngày, official StarkWare X được báo lại (chưa chụp xác nhận bài gốc và snapshot tại thời điểm đó).
- Binance: announcement/official docs xác minh listing và funding API scheme; dữ liệu actual funding không lấy được trong môi trường này.
- Source register riêng chứa **17 nguồn URL**. Đây là số lượng URL kiểm toán, không phải số dataset có lịch sử hoàn chỉnh.

## F2: Ba trường hợp và tình trạng PIT

| Token | Lịch và bản sửa | Bằng chứng công bố cũ | PIT status |
|---|---|---|---|
| STRK | Cliff 15/04/2024: dự kiến **1.314–1.34 tỷ** (sources không thống nhất) → **64 triệu** khi sửa ngày 22/02/2024 | The Block 14/02; CoinDesk 22/02 **17:10 EST = 22:10 UTC** nhưng bài CoinDesk cập nhật 08/03 | PARTIAL; thiếu archived original-version của mọi nguồn |
| WLD | Từ ~**3,3 triệu/ngày** xuống ~**2 triệu/ngày** từ 24/07/2024; 80% TFH allocations kéo thời hạn 3 → 5 năm | World official 16/07/2024 (DATE_ONLY), The Block 16/07 **10:03 EDT = 14:03 UTC** | PARTIAL; original 3,3m/ngày có trong bài 2024 dưới dạng hồi cứu, chưa có source original trước 16/07 |
| ARB | Team/investor lần đầu mở 16/03/2024; tháng sau mở định kỳ; media đương thời Aug 2023 ước tính **1,11 tỷ** | Arbitrum Foundation blog **16/03/2023 (DATE_ONLY)**, CoinDesk **16/08/2023** | PARTIAL; chưa chứng minh không từng có revision trung gian |

### Publication timestamp và intraday PIT

- **DATE_ONLY**: đặt thời điểm khả dụng sơ bộ **00:00 UTC ngày kế tiếp**, trừ khi có source snapshot với UTC timestamp cụ thể.
- **SECONDARY_TIMESTAMP**: có thể tham chiếu publication timestamp của bài báo thứ cấp, thêm buffer minh họa 1 giờ; tuy nhiên **bài báo có thể đã sửa nội dung sau publication**. STRK CoinDesk hiện ghi có chỉnh sửa 08/03/2024; do đó cutoff này **không phải bằng chứng full PIT content**.
- `provisional_usable_from` trong JSONL là ***ngưỡng ứng viên để kiểm tra***, không phải thời điểm đã certified cho backtest.
- Ngày dự kiến thực thi cần lấy từ **từng symbol/exchange/instrument**, không suy diễn có dữ liệu trước lúc niêm yết.

## F3: Binance listing và funding readiness

| Token | Spot UTC (announcement) | Perp UTC (announcement) | Event audit | Days since Spot Listing (date based) | Trailing 30d Binance volume at event? |
|---|---|---|---|---:|---|
| STRK | 2024-02-20 13:00 | 2024-02-20 17:00 | 2024-02-22 schedule revision | 2 | **NO**, mới niêm yết |
| WLD | 2023-07-24 09:00 | 2023-07-24 12:00 | 2024-07-16 schedule revision | 358 | **POSSIBLE**, chưa kiểm tra bar coverage |
| ARB | 2023-03-23 17:00 | ~2023-03-23 17:15 (tentative) | 2024-03-16 initial unlock | 359 | **POSSIBLE**, chưa kiểm tra bar coverage |

**Historical funding:** `https://fapi.binance.com/fapi/v1/fundingRate` có các trường `fundingTime`, `fundingRate` theo tài liệu; `fundingIntervalHours` của API fundingInfo phản ánh cấu hình được điều chỉnh, **không thể thay thế lịch sử settlement của từng thời điểm**. Để có interval lịch sử phải lấy các bản ghi settlement thực và tính `diff(fundingTime)`; xác minh missing rows/time anomalies trước khi kết luận có interval 1h, 4h hay 8h. Các raw API/ZIP không tải được trong môi trường hiện tại. **0/3 token** có historical funding intervals thực sự xác minh từ raw rows trong lượt này. Không gán ngầm 8h.

## F4: Độ phủ và chi phí thu thập — số đo có thật

| Chỉ số | Kết quả trong phiên | Giới hạn |
|---|---|---|
| Token được khảo sát | **3** | Phi mẫu ngẫu nhiên, không đại diện toàn thị trường |
| Ca schedule revision có bằng chứng công khai | **2/2** (STRK, WLD) | Không chứng minh full bitemporal version chain |
| Ca lịch có thông báo trước sự kiện | **1/1** (ARB) | Chưa xác nhận 'never revised' |
| Token có official spot listing reference | **3/3** | Announcement, chưa đối chiếu first kline trade |
| Token có official perp listing reference | **3/3** | Announcement, chưa đối chiếu first perp trade |
| Funding histories tải và kiểm tra actual intervals | **0/3** | Endpoint/archive không truy xuất được bằng công cụ hiện tại |
| Historical content snapshots chứng minh full as-of | **0/3** | Chưa trích xuất archived immutable snapshots |
| Giờ kỹ sư thu thập có thể dùng để scale | **UNKNOWN** | Không bịa số đo thời gian từ độ dài phiên công cụ |
| Độ phủ universe cho event study | **NOT_EVALUATED** | Chỉ kiểm tra ba ca được chọn trước |

**Những điều cần làm trước khi ra F5:** có bản snapshot/commit hoặc archive xác nhận nội dung đã tồn tại tại as-of time; lấy raw funding/klines BTC+3 coin và đối chiếu funding intervals thực; đo phút manual và tỷ lệ tự động hóa ở máy thực tế (không suy từ thời gian browsing của AI); xác định v1 data overlap; tính opportunity cost. Không vận hành full platform.

## Research status

```yaml
F1: PARTIAL_PASS
F2: PARTIAL_NOT_PIT_CERTIFIED
F3: PARTIAL_RAW_MARKET_DATA_MISSING
F4: PARTIAL_METRICS_COST_UNKNOWN
F5: DEFERRED_INSUFFICIENT_EVIDENCE
STRATEGY_ECONOMIC_VERDICT: NOT_TESTED
V2_IMPLEMENTATION: NOT_AUTHORIZED
```

## File companions

- `token_unlock_PIT_evidence_20261123.jsonl`: 5 version-oriented observations; không coi `source_published_at` là dữ liệu lịch sử certifiably immutable.
- `token_unlock_source_register_20261123.csv`: 17 nguồn URL và giới hạn kiểm chứng.
