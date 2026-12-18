# P3.3 — Native-PIT-first: kiểm thử dữ liệu thật

**Trạng thái:** P3_ACCEPTANCE_PASS (STATIC_READ_ONLY_MVP; reviewer walkthrough; independent novice trial not performed)  
**PR:** https://github.com/jarm237/besttime-crypto-v2/pull/3  
**Đánh giá P3 tổng thể:** đã đạt kiểm tra Native-PIT thực địa, giao diện React và toàn vẹn xuất JSON gốc. AC6 được ký duyệt theo reviewer walkthrough qua ảnh thật, không tuyên bố đã tuyển người dùng mới để thử nghiệm.

## Dữ liệu mặc định

Trực tiếp đọc thư mục Native-PIT chứa \`manifest.db\` và các blob \`raw/sha256/**/**.body.zst\`.

- Bộ đọc nến kiểm tra đúng **nguồn sàn + tên thị trường + symbol + 5m** trong \`request_params_json\`, chỉ nhận các capture gốc \`NATIVE_REALTIME\` hoặc \`NATIVE_LATE\` đã thành công.
- Mỗi blob được giải nén và kiểm tra SHA-256 trước khi sử dụng; không truy cập API, không ghi vào cơ sở dữ liệu.
- Chỉ nhận nến đóng đủ 5 phút, có \`close_time_ms < as_of_ms\` và \`close_time_ms <= response_received_ms <= as_of_ms\`.
- Với nến trùng \`open_time_ms\`, dùng bản ghi có thời điểm nhận đầu tiên; không dùng bản cập nhật về sau để thay đổi quá khứ.
- Nếu không có nến Native-PIT hợp lệ thì **không có giá tham chiếu**. Archive không được thay giá.
- Nếu có \`--exports-root\`, chỉ thêm nến archive có thời điểm kết thúc **trước nến Native-PIT đầu tiên**, giữ nhãn kết hợp \`NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE\`.
- Mốc vận hành mặc định là **UTC hiện tại lúc chạy**, không tự lùi về lần ghi dữ liệu gần nhất để tạo cảm giác dữ liệu mới.
- Collector mặc định chỉ thu thập BTCUSDT. ETH thiếu dữ liệu được hiển thị là thiếu; chỉ đọc ETH nếu có capture ETH thực sự với metadata đúng tài sản.

## Chạy trên Windows PowerShell

Tại repo \`besttime-crypto-v2\`:

~~~powershell
git fetch origin
git switch feat/p3-product-delivery
python -m pip install -e ".[test]"

$pitRoot = "D:\YOUR_NATIVE_PIT_ROOT"  # Thư mục chứa manifest.db, không phải file manifest.db
Test-Path (Join-Path $pitRoot "manifest.db")

# FT-01 đến FT-04, mặc định dùng Native-PIT, không yêu cầu archive.
python -m pit_research.p3_field_validation --pit-root "$pitRoot" `
  --entry-price 60000 --quantity-base 0.1 --stop-loss 58000 `
  --take-profit 64000 --collateral 1000 --maintenance-margin-rate 0.004 `
  --entry-fee-bps 4 --exit-fee-bps 4 --entry-slippage-bps 2 `
  --sl-exit-slippage-bps 2 --half-spread-bps 1
~~~

Các tham số vị thế chỉ là **tình huống giả định do người chạy tự chọn**, không phải khuyến nghị. Nếu muốn kiểm tra đúng một phiên đã ghi nhận, thêm \`--btc-as-of 2026-12-16T08:00:00Z\` và \`--eth-as-of ...\`, thay bằng mốc hợp lệ tại máy bạn.

**Archive là tùy chọn:** thêm \`--exports-root "D:\YOUR_ARCHIVE_ROOT"\` nếu muốn mở rộng mẫu thống kê lịch sử. Thiếu archive không ngăn lưới giá giả định trên nến Native-PIT hợp lệ.

**Chế độ historical riêng:** chỉ khi cần đối chiếu replay cũ, chạy \`--mode historical --exports-root "D:\YOUR_ARCHIVE_ROOT" --btc-as-of 2026-11-30T00:00:00Z\`. Không dùng kết quả này để tuyên bố giá hiện tại.

## Đối chiếu trên web

Chạy \`cd web; npm install; npm run dev\`, sau đó nạp JSON từ thư mục \`p3_field_output/\` bằng nút “Chọn file báo cáo”.

| Kịch bản | Điều kiện đạt | Kết quả thực tế |
|---|---|---|
| FT-01 — BTC đang được thu thập | Giá Native-PIT còn mới, lưới giá ±1/2/5/10% đúng; thông tin lịch sử chỉ hiện nếu đủ nến | PYTHON 6/6 PASS; BROWSER PASS |
| FT-02 — Vị thế giả định | Lỗ tại SL/chi phí/cảnh báo tương ứng đúng các số trong JSON gốc, không tự tính trên web | PYTHON 6/6 PASS (FT-02 remediation); BROWSER PASS |
| FT-03 — Thiếu dữ liệu | Bỏ telemetry trong bộ nhớ không làm thay đổi giá BTC; ETH không được mượn giá BTC nếu chưa có nến ETH | PYTHON BTC 6/6 + ETH 3/3 PASS; BROWSER PASS |
| FT-04 — Dữ liệu quá hạn | Chỉ đạt khi thực sự STALE; giá tham chiếu và bảng giá giả định phải bị ẩn | PYTHON 3/3 PASS; BROWSER PASS (STALE, giá không hợp lệ, stress bị khóa) |

File kết quả \`P3_FIELD_VALIDATION_RESULTS.json\` chỉ ghi **điều kiện nguồn/đầu ra Python**. Trạng thái \`DATA_CHECK_PASS\` không có nghĩa đã quan sát hoặc ký duyệt giao diện web.

## Trạng thái và giới hạn

- FT-01: nếu collector không kịp ghi nến, hệ thống có thể báo STALE/MISSING. Điều này không phải lỗi cần che.
- FT-01: telemetry phái sinh hoặc funding có thể thiếu độc lập với giá; báo cáo phải giữ lý do thiếu.
- FT-02: Position Review cần có tham số rõ ràng; cảnh báo thanh lý chỉ xuất hiện nếu engine đủ điều kiện tính.
- FT-03 ETH: việc thiếu thu thập là tình huống kiểm tra fail-closed **đúng dự kiến**, không phải chứng cứ hệ thống đã theo dõi ETH thành công.
- FT-04: đặt \`max_data_age_seconds=1\` không đảm bảo STALE nếu as-of trùng thời điểm nhận nến; trường hợp MISSING hoặc FRESH được ghi BLOCKED.
- Lưu file vị thế bên ngoài \`web/public/data/\`; mặc định \`p3_field_output/\` đã được \`.gitignore\` loại trừ.
- Nguồn Native-PIT chỉ làm giàu thông tin; không đọc \`har_rv_forward.sqlite\`, không kết nối tài khoản sàn, \`LIVE_TRADING=DISABLED\`.

## FT-02 — kiểm chứng chi phí và thanh lý trước khi ký duyệt

P2 hiện cung cấp `execution_cost_burden` với mức chi phí vào/thoát tại SL và tỷ trọng trên lỗ gộp. Các mức `declared_rates_bps` được Python quy đổi từ **giả định người chạy tự khai báo**, không được tự suy diễn ra phí sàn. Giao diện chỉ định dạng, không tính lại PnL/bps.

Khi chạy FT-02, nếu muốn xác minh ngữ nghĩa chi phí đầy đủ cho cả nhánh TP và SL cùng ước tính thanh lý có điều kiện, phải truyền các tham số riêng (chỉ là giả định thử nghiệm, không phải phí thực tế):

~~~powershell
--tp-exit-slippage-bps 2 --liquidation-fee-bps 4
~~~

Các tham số khác vẫn theo lệnh Native-PIT-first của phần trên. Thiếu `tp_exit_slippage_bps` làm `net_loss_complete_cost_adjusted_ex_funding` ở trạng thái `INSUFFICIENT_DATA`, ngay cả khi đã khai báo trượt giá nhánh SL. Thiếu `liquidation_fee_rate` hoặc quy tắc ký quỹ cần thiết có thể khiến `liquidation_before_sl_warning` không thể đánh giá.

Khi nghiệm thu trực tiếp React, đối chiếu riêng các trường sau với JSON P2 gốc (không lấy số từ giao diện để tái tính):

- `entry_cost`, `sl_exit_cost`, `sl_branch_total_cost` và `sl_cost_pct_of_gross_sl_loss`.
- Bảng `declared_rates_bps` cho phí vào, phí thoát SL/TP, trượt giá vào/SL/TP và một nửa bid-ask spread. `null` phải hiển thị là **chưa có**, không phải 0.
- `net_loss_complete_cost_adjusted_ex_funding` chỉ hiện khi `VALID`; khi thiếu funding vẫn được xem mức lỗ **trước funding**, nhưng không được hiển thị `net_loss_funding_adjusted_amount` như kết quả đã có.
- Khi funding `VALID`, số điều chỉnh chỉ là **độ nhạy funding** dựa trên dữ liệu/giả định, không phải phí tương lai chắc chắn.
- Cảnh báo thanh lý chỉ hiện theo `liquidation_before_sl_warning.status == VALID`; giá thanh lý có điều kiện chỉ hiện khi Python xuất số hợp lệ.

**FT-02 PASS ở tầng Python và giao diện browser**, theo bằng chứng JSON và ảnh từ người vận hành; các giá trị là giả định và không phải cam kết phí/thanh lý của sàn.

## Ký duyệt P3

| Điều kiện | Trạng thái |
|---|---|
| AC1 — Không cần nhập vị thế vẫn xem được | PASS_BROWSER |
| AC2 — Ngôn ngữ dễ hiểu, phân biệt nguồn | PASS_VISIBLE_UI |
| AC3 — 4 kịch bản thực địa | PASS_NATIVE_PIT_AND_BROWSER_CORE |
| AC4 — Khớp JSON gốc và nguồn | PASS_DOWNLOAD_SHA256_AND_CLIPBOARD_LF_NORMALIZED |
| AC5 — Python/Web CI của PR HEAD | PASS_EA16B2F |
| AC6 — Walkthrough & xác nhận đọc hiểu | PASS_REVIEWER_WALKTHROUGH / INDEPENDENT_NOVICE_TEST_NOT_RUN |

**Phán quyết:** P3_ACCEPTANCE_PASS cho phạm vi MVP static/read-only đã khóa. Bằng chứng đủ để chuyển PR #3 sang quy trình review/merge sau khi CI commit biên bản cuối xanh. Không tuyên bố có kiểm thử độc lập với người dùng chưa biết thuật ngữ; không cần chạy lại collector.

## Kết quả thực địa và ảnh React — 17/12/2026

- FRESH: as_of 2026-12-17T10:12:31Z, last_closed_bar_utc 2026-12-17T09:59:59.999Z, tuổi nến ~751 giây dưới ngưỡng 900. FT-01 6/6 PASS; FT-03 BTC partial 6/6 PASS; FT-03 ETH safe no-proxy 3/3 PASS.
- STALE: as_of 2026-12-17T10:15:34Z với cùng last_closed_bar_utc, tuổi ~934 giây vượt 900. FT-04 3/3 PASS; screenshot React xác nhận nạp FT-04-BTC-stale.json, nhãn Dữ liệu đã cũ, Không có giá hợp lệ, và bảng stress cảnh báo không tạo các mức giá giả định từ giá cũ.
- FT-02 remediation trên ea16b2f tái lập đúng mốc FRESH, 6/6 PASS. Cùng snapshot digest snap_e862fe32a2766bc0cd1f3e1f8ae212c6ef26670f0a1238fb1d3c360f7349f671 với FT-01. React: gross SL 200 USDT; entry cost 4.20, SL-exit cost 4.06, total 8.26 (4.13%); loss trước funding 208.26, sensitivity-adjusted 209.527; liquidation estimate 50,263.1579 USDT, cảnh báo trước SL không kích hoạt.
- Audit drawers trong screenshot FT-02 và FT-04 hiện as_of_utc, NATIVE_PIT_OBSERVED, digest và mã yêu cầu, code_version. FT-04 file gốc tạo ở cc7468ad nên code_version cc7468ad là đúng provenance, không phải sai lệch với branch HEAD ea16b2f.
- CI HEAD ea16b2f SUCCESS: https://github.com/jarm237/besttime-crypto-v2/actions/runs/50039901384; 198 Python tests và 10 web tests PASS (theo báo cáo local và CI).
- Bằng chứng thực địa và ảnh do người vận hành cung cấp trong hội thoại; các file local không nằm trong repo. Không được commit manifest.db, raw PIT blobs hay dữ liệu vị thế private.
- Hoàn tất đối chiếu thực địa bổ sung ngày 18/12/2026: download SHA-256 trùng byte; clipboard Windows chuyển LF sang CRLF nhưng trùng chính xác khi chuẩn hóa LF. Đã đánh giá nội dung UX từ ảnh và ba câu hỏi trong §1 của đặc tả. Không còn blocker chức năng trong phạm vi MVP, dù chưa có user study độc lập.

## AC4 — Kiểm thử file tải về và clipboard (18/12/2026)

Bằng chứng PowerShell do người vận hành cung cấp sau khi thao tác thật trên báo cáo `stale/FT-04-BTC-stale.json`:

| Kiểm tra | Kết quả |
|---|---|
| File tải `besttime-btcusdt-24h.json` với JSON Python gốc | PASS, SHA-256 khớp chính xác |
| Clipboard `-ceq` nguyên định dạng | False do Windows chuyển LF sang CRLF |
| Clipboard `-ceq` sau chuẩn hóa CRLF→LF | PASS, toàn bộ chuỗi khớp |
| Thứ tự khóa, số liệu, khoảng trắng và nội dung | Không có khác biệt sau chuẩn hóa |

SHA-256 (hai file): `38C82C90450CA2B514D56DA8A8ADC25298F7E975051856C20413DE822E561A9B`.

Dữ liệu clipboard: bản gốc `11,406` ký tự/byte UTF-8 với `312` LF; clipboard `11,718` ký tự vì thêm `312` CR. Đây là chuyển mã xuống dòng ở clipboard của Windows, không có thay đổi JSON. Không sửa mã nguồn để cưỡng ép clipboard lưu nguyên bytes.

**Phán quyết AC4: PASS.** Lưu ý SHA-256 được xác nhận bằng terminal của người vận hành, không phải từ file local được truy cập trực tiếp trên GitHub.

## AC6 — Reviewer walkthrough cho ba câu hỏi sản phẩm

Đã rà soát ảnh trình duyệt thực tế FT-01 → FT-04 theo các câu hỏi trong `P3_PRODUCT_DELIVERY_SPEC.md §1`; không nhận đây là user study với người dùng độc lập.

| Câu hỏi dành cho người không biết thuật ngữ | Bằng chứng đọc hiểu | Đánh giá |
|---|---|---|
| 1. Dữ liệu thuộc thời điểm nào, có mới không? | Nhãn quan sát / dữ liệu cũ, thời điểm đánh giá 17:12 và 17:15 ICT, trạng thái không có giá hợp lệ khi STALE | PASS |
| 2. Biến động lịch sử lớn đến đâu? | Các mục biến động/phân vị hiện “Chưa có số liệu” / “Chưa đủ dữ liệu” khi thiếu mẫu; không bịa số hay xác suất | PASS (trả lời trung thực: hiện chưa đủ mẫu) |
| 3. Nếu giá thay đổi hoặc có vị thế thì hậu quả? | Bảng stress ±1/2/5/10% ghi rõ “Giả định – Không phải dự báo”; FT-02 nêu thiệt hại SL 200 USDT, chi phí 8,26 USDT, lỗ trước funding 208,26 USDT; không đề xuất mua/bán | PASS |

**Ví dụ tốt:** người đọc nhận biết “Dữ liệu đã cũ / Không có giá hợp lệ” ở FT-04 và không diễn dịch bảng stress cũ thành giá tham chiếu hiện tại; giá sốc là tình huống giả định, không phải điểm cắt lỗ được khuyến nghị.

**Ví dụ xấu phải tránh:** diễn dịch 10% stress như dự báo hoặc tín hiệu mua bán; coi “Chưa đủ dữ liệu” bằng biến động bằng 0; gọi `209,527 USDT` là phí funding chắc chắn hoặc giá thanh lý có điều kiện là số chính thức từ sàn. Các ảnh đã quan sát không thể hiện lỗi này.

**Giới hạn UX không chặn MVP:** thuật ngữ `funding`, `basis`, `bps` trong thông tin phái sinh có thể cần tooltip/giải thích ở bản sau; chưa có thử nghiệm độc lập với người dùng chưa hiểu thuật ngữ. Do đó **AC6: PASS qua reviewer walkthrough có ghi giới hạn**, không tuyên bố số liệu nghiên cứu khả dụng với người dùng bên ngoài.

## Release governance

- Phạm vi nghiệm thu: React đọc JSON tĩnh; Python tính toàn bộ số liệu; Native-PIT chỉ đọc và giữ thời điểm nhận; archive chỉ tùy chọn; không có API tự động.
- Không commit local `manifest.db`, raw captures, tư liệu vị thế hay dữ liệu HAR-RV forward.
- Giữ `LIVE_TRADING=DISABLED`, không truy cập kết quả forward bị làm mù trước `2027-06-13T00:30:00Z`.
- Sửa đổi commit này chỉ cập nhật biên bản; mọi merge vẫn phải qua CI xanh và quy trình PR.
