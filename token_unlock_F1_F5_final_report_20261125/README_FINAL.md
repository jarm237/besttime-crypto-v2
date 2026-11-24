# Token Unlock F1–F5 — bộ báo cáo hoàn chỉnh

**Ngày tổng hợp:** 2026-11-25  
**Verdict cuối:** `BLOCKED_DATA`

## Đọc theo thứ tự

1. `F5_FINAL_VERDICT_20261124.md` — kết luận cuối sau F3 live và F4.
2. `00_TONG_HOP_F1_F5.md` — bối cảnh và trạng thái trước khi chạy live.
3. `token_unlock_F1_F4_pilot_20261123.md` — báo cáo pilot F1–F4.
4. `f3_results_20261124_live/results.csv` và `results.json` — kết quả Binance live.
5. `f4_measurement_20261124/F4_measurement_notes_20261124.md` và cost log — phép đo F4.

## Cấu trúc

- `token_unlock_PIT_evidence_20261123.jsonl`: evidence lịch gốc/lịch sửa cho STRK, WLD, ARB.
- `token_unlock_source_register_20261123.csv`: source register ban đầu.
- `binance_unlock_f3.py`: script public, read-only cho Binance USDⓈ-M.
- `f3_results_20261124_live/raw/`: funding, klines và metadata đã tải.
- `f3_results_20261124_live/MANIFEST.sha256`: hash đúng bytes thực tế của output F3 trên Windows.
- `f4_measurement_20261124/`: sampling frame, cost log đã đo và ghi chú ENA/W.
- `F4_local_measurement_guide.md`: hướng dẫn đo F4 gốc.
- `F4_manual_cost_log.csv`: template F4 gốc, giữ nguyên.
- `MANIFEST.sha256`: manifest của package gốc trước khi có F3 live/F4/F5.
- `MANIFEST_FINAL.sha256`: manifest bao phủ toàn bộ bộ bàn giao này, trừ chính file manifest.

## Giới hạn

- F3 chứng minh đường lấy dữ liệu và coverage cho các cửa sổ đã định, không chứng minh lợi nhuận.
- Evidence PIT vẫn chưa đủ chứng nhận chuỗi phiên bản content-as-of.
- Thời gian F4 là wall-clock agent-assisted, không phải benchmark chi phí kỹ sư.
- Không có giao dịch thật và không triển khai besttime-crypto v2.
