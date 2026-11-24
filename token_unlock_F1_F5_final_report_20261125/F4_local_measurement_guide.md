# F4 — Chi phí thực tế của Historical PIT reconstruction

**Mục đích:** đo chi phí trên máy/người nghiên cứu thật; không suy diễn thời gian thao tác chatbot thành thời gian kỹ sư.

1. Lập danh sách ứng viên theo tiêu chí đã ghi trước (perpetual trên Binance 2024–2025, cliff unlock đáng kể, không chọn ba ca ARB/STRK/WLD). Ghi nguồn danh sách và một seed chọn ngẫu nhiên cố định. Chỉ chọn 2 token từ danh sách đó; nếu nguồn danh sách không kiểm chứng được thì ghi `POPULATION_FRAME_MISSING`, không nói là chọn ngẫu nhiên.
2. Với mỗi token, bắt đầu đồng hồ **trước khi mở nguồn**. Tìm bằng chứng đương thời của **cả lịch gốc và lịch sửa (nếu có)**; ghi `source_published_at` vs `observed_at`, precision, URL và version hash nếu lấy được.
3. Dừng sau 60 phút/token; ghi `FULL_PIT`, `PARTIAL_PIT`, `UNVERIFIABLE` hoặc `TIMEBOX_EXHAUSTED`. Không biến `PARTIAL_PIT` thành PASS chỉ vì có lịch unlock cập nhật.
4. Ghi tối thiểu: `manual_minutes`, `research_minutes`, `extraction_minutes`, `verification_minutes`, `number_sources_checked`, `number_revisions_found`, `coverage`, `date_precision`, `instrument_listing_availability`, `data_license_constraints`, `cost_usd`.
5. Hai token chỉ dùng để **sàng lọc chi phí, độ khó và quyết định có mở rộng hay không**; không dùng chúng để ước lượng chính xác chi phí toàn thị trường hoặc xác nhận chiến lược sinh lời.

**Chốt F5:** 
- `BLOCKED_DATA` nếu không lấy được bằng chứng PIT đủ cho hypothesis.
- `NOT_WORTH_ENGINEERING` nếu chi phí vượt ngân sách dự kiến dưới mandate P0.
- `FEASIBLE_FOR_BOUNDED_RESEARCH` chỉ khi đạt chất lượng dữ liệu và chi phí phù hợp; kết quả này **không chứng minh economic edge**.

**Quan trọng về F3:** file `binance_unlock_f3.py` phân tích dữ liệu công khai. Với sự kiện `DATE_ONLY` script mặc định bắt đầu hypothetical window sau 00:00 UTC ngày kế tiếp; kết quả bỏ qua price reaction trong ngày và không thể dùng đo lợi nhuận short ngay khi tin xuất hiện. `funding_sum_raw_bps` là tổng rate (không phải cash return thực); `short_funding_fixed_qty_mark_adjusted_bps` là dòng tiền funding xấp xỉ theo vị thế cố định, chưa tính margin, phí, bid-ask, trượt giá, khả năng khớp, hoặc funding ngoài cửa sổ. `short_mae_bps` đo adverse excursion trên HIGH của nến 1h, không phải liquidation probability. Kết quả chỉ là screening, không phải backtest đủ PIT.
