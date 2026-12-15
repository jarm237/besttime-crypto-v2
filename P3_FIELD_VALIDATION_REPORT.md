# P3.3 — Biên bản kiểm thử giao diện bằng dữ liệu thực

**Trạng thái:** NOT_RUN / PENDING_LOCAL_EVIDENCE  
**PR:** https://github.com/jarm237/besttime-crypto-v2/pull/3  
**Kết luận:** Chưa đủ bằng chứng P3_ACCEPTANCE_PASS.

## Cách chạy tại máy Windows (PowerShell)

Bộ chạy nằm trong pit_research/p3_field_validation.py. Hãy thay đường dẫn bên dưới bằng đường dẫn local thật, và chọn đúng mốc UTC có archive 5 phút tương ứng.

~~~powershell
git fetch origin
git switch feat/p3-product-delivery
python -m pip install -e ".[test]"

$archive = "D:\REPLACE_WITH_ARCHIVE_ROOT"
$btcAsOf = "2026-11-30T00:00:00Z"
$ethAsOf = "2026-11-30T00:00:00Z"

# Phân tích lịch sử. Các con số vị thế là GIẢ ĐỊNH THỬ NGHIỆM, không phải khuyến nghị.
python -m pit_research.p3_field_validation --mode historical `
  --exports-root "$archive" --btc-as-of "$btcAsOf" --eth-as-of "$ethAsOf" `
  --entry-price 60000 --quantity-base 0.1 --stop-loss 58000 --take-profit 64000 `
  --collateral 1000 --maintenance-margin-rate 0.004 `
  --entry-fee-bps 4 --exit-fee-bps 4 `
  --entry-slippage-bps 2 --sl-exit-slippage-bps 2 --half-spread-bps 1
~~~

**Lưu ý:** Các mốc/đường dẫn và số vị thế ở trên chỉ là ví dụ để chạy thử, không phải dữ liệu local đã xác minh. PowerShell cần giữ dấu nối dòng ở cuối mỗi dòng lệnh.

Chế độ Native-PIT vận hành (chỉ khi archive nến 5 phút có dữ liệu khớp mốc kiểm tra):

~~~powershell
$native = "D:\REPLACE_WITH_NATIVE_PIT_ROOT"
python -m pit_research.p3_field_validation --mode operational `
  --exports-root "$archive" --evidence-root "$native" `
  --btc-as-of "REPLACE_WITH_REAL_UTC_AS_OF" --eth-as-of "REPLACE_WITH_REAL_UTC_AS_OF" `
  --stale-as-of "REPLACE_WITH_REAL_LATER_UTC_AS_OF"
~~~

Nếu kết quả không đạt, lệnh trả mã thoát 2, **vẫn xuất JSON và kết quả đối chiếu**. Điều này chủ ý ngăn việc đánh dấu đạt chỉ vì chạy được script.

## File xuất ra (local, không commit)

Thư mục mặc định: p3_field_output/ — đã được Git bỏ qua.

| File | Mục đích |
|---|---|
| FT-01-BTC-full.json | BTC, báo cáo không có vị thế |
| FT-02-BTC-position.json | Dùng cùng BTC snapshot, vị thế giả định được nhập rõ ràng (chỉ local) |
| FT-03-BTC-partial.json | Nến BTC **thật**, chủ động bỏ telemetry trong bộ nhớ để thử trường hợp thiếu một phần |
| FT-03-ETH-no-proxy.json | Kiểm tra ETH không được thay bằng BTC; có thể thiếu nến vì P1 loader hiện chưa hỗ trợ ETH |
| FT-04-BTC-stale.json | Siết giới hạn độ mới; không được dùng giá nếu đã quá hạn |
| P3_FIELD_VALIDATION_RESULTS.json | Kiểm tra đầu ra Python; chưa xác nhận render thực tế |

**Giới hạn dữ liệu:** Loader P1 hiện đọc BTCUSDT Spot, BTCUSDT USD-M và một số COIN-M; chưa đọc ETHUSDT 5m theo đường archive hiện tại. Native-PIT P2 bổ sung dữ liệu hợp đồng, không tự tạo nến 5m lịch sử cho BTC khi archive thiếu. Không thay asset hoặc tạo giá giả.

## Checklist đối chiếu trong web

Khởi chạy: cd web; npm install; npm run dev. Nạp từng file JSON bằng nút Chọn file báo cáo.

| Kịch bản | Kết quả Python | Kết quả UI | Bằng chứng cần lưu |
|---|---|---|---|
| FT-01: đủ nến BTC + nguồn telemetry | NOT_RUN | NOT_RUN | Nhãn nguồn, giá, biến động lịch sử, bảng ±1/2/5/10% |
| FT-02: BTC + vị thế đã tính | NOT_RUN | NOT_RUN | Mức lỗ tại SL, chi phí, cảnh báo thanh lý hoặc thiếu input |
| FT-03: BTC thiếu telemetry một phần | NOT_RUN | NOT_RUN | Dữ liệu hợp đồng thiếu, phần giá/lịch sử vẫn hữu ích |
| FT-03 ETH: không thay bằng BTC | NOT_RUN | NOT_RUN | ETH thiếu nến là thiếu, không hiển thị giá BTC |
| FT-04: giá BTC quá hạn | NOT_RUN | NOT_RUN | Nhãn Cũ; không hiển thị giá tham chiếu và stress như hợp lệ |

Chụp ảnh giao diện và đối chiếu file Python thực tế: as_of_utc, snapshot_digest, request_digests và code_version phải trùng. Tải hoặc sao chép JSON gốc phải giữ đúng dữ liệu. Không cần đưa vị thế cá nhân hoặc snapshot chưa làm sạch lên GitHub.

## Các rủi ro nghiệm thu cần theo dõi

1. FT-03 BTC là **cố ý bỏ dữ liệu hợp đồng**, vẫn dựa trên nến archive thật. Nó không chứng minh nguồn dữ liệu thực tế tự nhiên thiếu telemetry.
2. FT-03 ETH có thể BLOCKED do đường đọc nến ETH chưa hỗ trợ. Không đổi nhãn thành PASS.
3. FT-02 cần **xác nhận tỷ lệ chi phí thực sự hiện trên web**. P2 có tính phần chi phí, nhưng phiên bản giao diện hiện chỉ trình bày một số khoản lỗ đã tính sẵn; nếu thiếu tỷ lệ thì giữ nghiệm thu FT-02 mở.
4. FT-04 chỉ PASS khi snapshot thật sự STALE, không phải MISSING. Việc đặt ngưỡng một giây không tự bảo đảm điều kiện này.
5. Dữ liệu historical được gọi là lịch sử dù FRESH theo mốc replay; chưa có chiến lược giao dịch đã xác nhận; LIVE_TRADING vẫn DISABLED.
6. Không đọc outcome trong har_rv_forward.sqlite; không truy cập API sàn hoặc thông tin tài khoản cá nhân.

## Chốt P3-AC1 đến P3-AC6

| AC | Trạng thái | Bằng chứng cần có |
|---|---|---|
| AC1 — Có giá trị dù không nhập vị thế | PENDING | FT-01 |
| AC2 — Tiếng Việt dễ hiểu, không gợi ý mua/bán | PENDING | FT-01..04 |
| AC3 — Dữ liệu đầy đủ, thiếu một phần, quá hạn | PENDING | FT-01, FT-03, FT-04 |
| AC4 — Khớp nguồn và JSON gốc | PENDING | File + bản chụp + mã kiểm toán |
| AC5 — P1/P2/P3 và web CI xanh | PENDING | Actions trên HEAD PR #3 |
| AC6 — Người dùng đọc hiểu trong thời gian ngắn | PENDING | Checklist xác nhận thủ công |

**Trạng thái mặc định:** P3_FIELD_VALIDATION_PENDING. Chỉ chuyển P3_ACCEPTANCE_PASS khi có kết quả local và bằng chứng UI, tuyệt đối không tự suy ra từ CI xanh.
