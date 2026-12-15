# P3.1 — Bộ file hợp đồng Web-first

Bộ source và đặc tả P3.1 đã được đẩy lên nhánh `feat/p3-product-delivery` của `jarm237/besttime-crypto-v2`, dựa trên `main@8fbe6a8f1667b9975e57a248e6c0fdb664f51d14`. Chưa merge vào `main`; giao diện React hoàn chỉnh chưa được triển khai.

## Files

- `P3_PRODUCT_DELIVERY_SPEC.md`: phạm vi, người dùng, 6 acceptance criteria và giới hạn bảo vệ.
- `pit_research/web_export.py`: đóng gói JSON từ P2; không tự tính số liệu và không đọc SQLite/nguồn mạng.
- `web/src/types/riskContract.ts`: TypeScript types và parser cho file bundle tải từ máy người dùng.
- `tests/test_web_export_p3.py`: 6 test contract với P2-like JSON synthetic.
- `web/tsconfig.p3-contract.json`: thiết lập tsc riêng để kiểm tra TypeScript contract trước khi scaffold web.

## Tạo bundle từ dữ liệu P2 đã tính

Ví dụ Python CLI **cần chạy tại repo thật**, dùng `--exports-root` trỏ tới dữ liệu lịch sử đã có:

```bash
python -m pit_research.p2_cli market-brief \
  --venue binance_um --instrument-type usd_m_perpetual \
  --symbol BTCUSDT --horizon 24H --as-of-utc 2026-11-30T00:00:00Z \
  --exports-root ./YOUR_ARCHIVE_ROOT --format json > market.json

python -m pit_research.p2_cli stress-grid \
  --venue binance_um --instrument-type usd_m_perpetual \
  --symbol BTCUSDT --horizon 24H --as-of-utc 2026-11-30T00:00:00Z \
  --exports-root ./YOUR_ARCHIVE_ROOT --format json > stress.json

python -m pit_research.web_export \
  --market-brief-json market.json --stress-grid-json stress.json \
  --output ./web/public/data/btc-24h.json
```

Lưu ý: `YOUR_ARCHIVE_ROOT` chỉ là đường dẫn placeholder. Cả hai lệnh P2 phải dùng **cùng dữ liệu và phiên bản code**, nếu không exporter sẽ từ chối. Không dùng `--forecast-root`.

**Không được để báo cáo vị thế cá nhân thật vào `web/public/data/` hoặc commit lên GitHub** vì các file static đó có thể bị công khai. Chỉ import file cá nhân trực tiếp trong browser sau khi giao diện hỗ trợ.

## Kiểm thử đã chạy tại thư mục gói

```bash
python -m pytest -q tests/test_web_export_p3.py  # 6 passed
cd web && tsc --project tsconfig.p3-contract.json  # PASS
```

Kiểm thử này **chưa phải** P1/P2 regression hoặc full suite trên repo thực. Khi đưa vào repo, phải kiểm tra đúng dữ liệu P2 thật, chạy 31 P1 + 21 P2 + P3 tests, build/test React và các test CI tương ứng.

## Phạm vi chưa làm

React UI, Vite bootstrap, import file qua trình duyệt, lựa chọn các bundle, formatter tiếng Việt, tích hợp trên dữ liệu archive/Native-PIT thực, và form nhập vị thế mới chưa được triển khai ở P3.1.