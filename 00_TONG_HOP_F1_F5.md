# Tổng hợp 2 lượt báo cáo gần nhất — Token Unlock F1–F5

**Ngày đóng gói:** 2026-11-24  
**Phạm vi:** (1) Báo cáo pilot F1–F4 trên ARB/STRK/WLD; (2) script Binance F3 và bộ biểu mẫu đo F4.  
**Mục tiêu:** Tổng hợp và bàn giao **nguyên vẹn** các file đã phát hành, không tự mở rộng sang backtest, data acquisition mới hay triển khai besttime-crypto v2.

## Kết luận hiện tại

```yaml
F1_SOURCE_DISCOVERY: PARTIAL_PASS
F2_HISTORICAL_PIT: PARTIAL_NOT_PIT_CERTIFIED
F3_MARKET_FEASIBILITY: PARTIAL_RAW_DATA_MISSING
F3_SCRIPT_OFFLINE_SELF_TEST: PASS
F3_LIVE_API_RESULTS: NOT_VERIFIED
F4_LOCAL_MANUAL_COST: NOT_MEASURED
F5_FINAL_VERDICT: PENDING
TOKEN_UNLOCK_ECONOMIC_EDGE: NOT_TESTED
V2_PLATFORM_AND_LIVE_TRADING: NOT_AUTHORIZED
```

Đây là **bộ dữ liệu kiểm toán sơ bộ và công cụ kiểm tra**, không phải kết quả chiến lược sinh lời hoặc tập backtest PIT đã chứng nhận.

## Danh mục 6 file gốc (giữ nguyên bytes)

| File | Vai trò | Trạng thái |
|---|---|---|
| `token_unlock_F1_F4_pilot_20261123.md` | Báo cáo kiểm toán nguồn, lịch unlock, listing và các thiếu sót | Pilot, chưa F5 |
| `token_unlock_PIT_evidence_20261123.jsonl` | 5 bản ghi lịch/sửa lịch theo nguồn | PARTIAL/RETROSPECTIVE, không fully PIT |
| `token_unlock_source_register_20261123.csv` | 17 URL nguồn và giới hạn kiểm chứng | Source register |
| `binance_unlock_f3.py` | Trích xuất read-only public Binance USDⓈ-M funding và 1h klines; report funding interval, first perp candle, short MAE | Self-test PASS; chưa tải live API ở đây |
| `F4_local_measurement_guide.md` | Quy trình đo thời gian tái dựng hai token bổ sung tại máy | Sẵn sàng sử dụng |
| `F4_manual_cost_log.csv` | CSV điền kết quả đo thực tế | 0 dòng dữ liệu — chưa đo |

Tất cả file gốc được sao chép nguyên bản. File `MANIFEST.sha256` ghi SHA-256 từng file; bản tổng hợp này là tài liệu mới.

## F1 — Đã biết gì về nguồn miễn phí?

- URL `DefiLlama/emissions-adapters` được báo cáo trả 404; một fork công khai `0xnirmal/emissions-adapters` tồn tại nhưng **chưa xác nhận nguồn còn được cập nhật hoặc đủ lịch sử**.
- Tài liệu Arbitrum, World và báo chí đương thời cung cấp bằng chứng một phần về lịch gốc/sửa lịch.
- Binance có tài liệu public cho USDⓈ-M funding history và klines, nhưng trong pilot ban đầu không tải được raw data.
- 17 URL là **số nguồn dẫn**, không phải 17 bộ dữ liệu PIT đủ điều kiện.

## F2 — Ba trường hợp sự kiện

| Token | Loại | Mốc được audit | Giới hạn |
|---|---|---|---|
| STRK | Lịch ban đầu và sửa lịch | 22/02/2024 sửa lịch; unlock đầu dự kiến 15/04/2024 | Bài báo thứ cấp có thể được cập nhật; chưa có bản snapshot content-as-of bất biến |
| WLD | Gia hạn vesting | 16/07/2024 công bố; bắt đầu unlock 24/07/2024 | Lịch v1 đang dựa một phần vào mô tả hồi cứu; thời gian official ở độ chính xác ngày |
| ARB | Ca lịch thường (đối chứng phương pháp) | Team/investor unlock 16/03/2024 | Chưa chứng minh không có bất kỳ revision trung gian |

**PIT:** Với thông báo chỉ có ngày, script dùng mốc **00:00 UTC ngày kế tiếp** cho *analysis anchor*. Đối với source có timestamp chính xác do người dùng cung cấp, script cộng buffer mặc định 60 phút và căn giờ lên nến tiếp theo. Đây là cutoff bảo thủ, không chứng nhận rằng content-as-of gốc đã được kiểm toán.

## F3 — Thực thi trên Binance (chưa chạy dữ liệu online)

Mốc listing đã ghi trong báo cáo được dẫn từ thông báo Binance:

| Token | Spot listing UTC | USDⓈ-M Perp listing UTC | Mốc kiểm toán |
|---|---|---|---|
| STRK | 20/02/2024 13:00 | 20/02/2024 17:00 | 22/02/2024 sửa lịch; 15/04/2024 unlock |
| WLD | 24/07/2023 09:00 | 24/07/2023 12:00 | 16/07/2024 sửa lịch; 24/07/2024 unlock |
| ARB | 23/03/2023 17:00 | ~23/03/2023 17:15 (tentative) | 16/03/2024 unlock |

**Lưu ý:** Announcement khác `first_perp_1h_candle_utc`; cần đối chiếu script output. STRK chỉ có khoảng hai ngày lịch sử Spot trên Binance tại thời điểm sửa lịch, nên không có trailing 30-day volume hợp lệ trên venue đó.

Script sử dụng `/fapi/v1/exchangeInfo`, `/fapi/v1/klines`, `/fapi/v1/fundingRate`, xuất raw funding/klines, `results.csv`, `results.json` và manifest riêng khi fetch thành công. Nó kiểm tra delta giữa các `fundingTime` thay vì giả định funding 8 giờ và tính funding/MAE *mô tả* trong các cửa sổ 72h và 7 ngày quanh từng mốc.

**Cách chạy trên Windows PowerShell:**

```powershell
py -3 .\binance_unlock_f3.py --self-test
py -3 .\binance_unlock_f3.py --out .\f3_results
```

Không cần API key và không được đặt lệnh. Nếu gặp lỗi mạng/vùng truy cập, ghi lỗi và dừng; không suy ra rằng lịch sử funding bằng 0.

### Giới hạn F3

- `funding_sum_raw_bps` là tổng funding rate thô, **không phải net trade return**.
- `short_funding_fixed_qty_mark_adjusted_bps` ước tính dòng tiền funding theo lượng hợp đồng cố định, không phải kết quả khớp lệnh thật.
- `short_mae_bps` dựa trên HIGH của nến 1h, **không phải liquidation probability**.
- Chưa kiểm toán đầy đủ funding gaps, bid/ask, phí, trượt giá, margin, thanh lý, execution PIT, hay feasibility của chiến lược short.
- Các cửa sổ 72h/7d và mốc T+1 có thể bỏ qua phản ứng intraday khi tin vừa được công bố.

## F4 — Chi phí dựng dữ liệu lịch sử

`F4_local_measurement_guide.md` yêu cầu chọn **hai token ngoài ARB/STRK/WLD** từ một sampling frame có thể kiểm toán, ghi seed, đo **thời gian tại máy** từ đầu đến lúc có chứng cứ lịch gốc/lịch sửa và dữ liệu timestamp. Giới hạn đề xuất 60 phút/token. Điền kết quả vào `F4_manual_cost_log.csv`.

Hiện file CSV có **0 dòng kết quả**. Không được tính giờ làm việc từ thời gian trả lời của AI. Hai token chỉ đủ để kiểm tra chi phí và những điểm nghẽn ban đầu; không đủ để ước lượng chính xác toàn bộ thị trường.

## F5 — Điều kiện quyết định

- `FEASIBLE_FOR_BOUNDED_RESEARCH`: các bằng chứng PIT cho hypothesis đã chọn đủ kiểm toán và chi phí phù hợp với P0; **không đồng nghĩa có edge**.
- `BLOCKED_DATA`: thiếu bằng chứng gốc, không thể xác định time availability hoặc raw market data thiếu theo contract.
- `NOT_WORTH_ENGINEERING`: có thể làm nhưng công sức/giá dữ liệu vượt ngân sách dự kiến.
- Hiện chưa được cấp bất kỳ verdict cuối cùng nào vì F3 raw và F4 manual chưa hoàn tất.

## Thứ tự làm tiếp theo

1. Chạy script `--self-test` trên máy đích; sau đó tải raw public Binance F3 và giữ nguyên file kết quả cùng hash.
2. Kiểm tra first perp candle, funding intervals/gaps, coverage; phân biệt revision event với ngày unlock thực tế.
3. Đo F4 trên hai token khác qua hướng dẫn; không sử dụng hai trường hợp đặc biệt STRK/WLD để suy rộng.
4. Chốt F5 hoặc dừng nếu đã xác định `NOT_WORTH_ENGINEERING`/`BLOCKED_DATA`.
5. Nếu Token Unlock bị dừng, chuyển sang sàng lọc kinh tế H-1 dated futures carry **bằng workstream riêng**, không mặc định có alpha hoặc khởi động v2.

## Tính toàn vẹn / provenance

- Bộ ZIP này **không chứa raw Binance F3 kết quả thật** vì chưa có dữ liệu tải về được xác minh.
- Không có chi phí F4 thực tế đã đo.
- Không có sửa đổi gì vào repo `besttime-crypto` hoặc code strategy.
- Các kết quả trong báo cáo gốc phản ánh các nguồn tại thời điểm kiểm toán 23/11/2026, không được tái kiểm chứng bằng web trong bước đóng gói ngày 24/11.
