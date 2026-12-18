# P3 — Giao diện web đọc hiểu rủi ro thị trường

**Trạng thái:** `SPEC_PROPOSED_FOR_LOCK` — chưa triển khai hoặc merge vào repository.

**Cơ sở:** `jarm237/besttime-crypto-v2`, `main@8fbe6a8f1667b9975e57a248e6c0fdb664f51d14` (P1/P2 CLOSED / PASS).

**Hướng đã chọn:** Web-first, React + TypeScript, tiếng Việt dễ hiểu, sử dụng kết quả tính toán có sẵn từ Python P1/P2. Đây là thay đổi phạm vi có chủ đích: giao diện web tối giản thuộc P3; P4/backend chạy nền vẫn chưa khởi động.

## 1. Mục tiêu người dùng

Khi mở trang web, người dùng có thể chọn tài sản và khoảng thời gian, rồi đọc trong khoảng một phút:

1. Giá và dữ liệu đang xem thuộc thời điểm nào, là dữ liệu lịch sử hay dữ liệu quan sát được trong vận hành?
2. Biến động giá trong các giai đoạn lịch sử tương đương thường lớn đến đâu, cả chiều tăng và giảm?
3. Khi giá thay đổi một mức giả định, giá có thể thành bao nhiêu? Nếu **đã có kết quả tính sẵn cho một vị thế**, mức thiệt hại giả định và chi phí là bao nhiêu?

Không yêu cầu người dùng tự tạo Long/Short, giá vào, giá cắt lỗ hay giá chốt lời để thấy báo cáo thị trường mặc định.

## 2. Phạm vi và giới hạn

**Trong phạm vi P3:**

- `pit_research/web_export.py`: đóng gói **nguyên vẹn** các báo cáo P2 (`market_brief`, `stress_grid`, `position_review` tùy chọn) thành một file JSON cho web, kiểm tra chúng cùng tài sản, thời điểm, khoảng thời gian, snapshot và phiên bản code.
- `web/`: React + TypeScript, giao diện đọc báo cáo, bộ chọn các bundle có sẵn theo tài sản/khoảng thời gian, tải file JSON từ máy người dùng, bảng stress và phần giải thích đơn giản bằng tiếng Việt.
- Mục **Xem chi tiết dữ liệu** chứa toàn bộ các trường kỹ thuật và cho phép sao chép/xuất JSON gốc mà không chỉnh sửa.
- Bộ kiểm thử Python cho exporter, kiểm thử runtime parser/build/render của web, smoke test với dữ liệu lịch sử và Native-PIT chỉ đọc.
- **Bảo mật file:** bundle chứa kế hoạch/vị thế cá nhân không được đặt trong `web/public/data/` hoặc đẩy lên GitHub. Với file người dùng tải lên, web chỉ xử lý tại trình duyệt, không tự gửi qua mạng.

**Ngoài phạm vi P3:**

- Không sửa công thức, mô hình hoặc các hợp đồng P1/P2 đã được nghiệm thu; không xây lại phép tính tài chính trong TypeScript.
- Không có đề xuất mua/bán, xếp hạng setup, dự báo giá, giao dịch thực, tài khoản sàn hoặc API key.
- Không mở `har_rv_forward.sqlite` để đọc kết quả dự báo bị làm mù (trước `2027-06-13T00:30:00Z`).
- Không tạo background worker, dữ liệu mới giả lập, API dịch vụ công khai hoặc database mới.

## 3. Dòng dữ liệu và hai chế độ vận hành

```text
Local archive / Native-PIT (read-only)
    -> P2 Python computations (already tested)
    -> P2 assessment JSON files
    -> web_export.py (validation + deterministic bundling)
    -> p3-web-bundle-v1 JSON
    -> React (display only)
```

**Chế độ 1: File tĩnh / offline (bắt buộc).** Web chọn trong các bundle đã có hoặc người dùng nạp file JSON. Việc chọn tài sản/horizon **không tự tạo báo cáo mới**. Nếu không có bundle phù hợp, hiện "Chưa có dữ liệu cho lựa chọn này". Browser không đọc SQLite hay gửi yêu cầu tới sàn.

**Chế độ 2: Phân tích vị thế tùy chọn.** Trong phiên bản static-only, web **chỉ hiển thị `position_review` được Python tính và xuất trước**. Nếu nhập thông số mới, web không được tự ước tính số liệu tài chính; cần chạy Python exporter có input tương ứng hoặc một local read-only endpoint được phê duyệt ở pha sau. Không tạo form nhập hoạt động giả.

**Mốc thời gian:** 

- `historical_replay_mode=true` hoặc provenance lịch sử: nhãn **Dữ liệu lịch sử**, kể cả khi snapshot có `freshness_status=FRESH` so với mốc replay.
- `operational` và `FRESH`: **Dữ liệu quan sát được tại thời điểm ghi trên báo cáo** (không tự quảng cáo "thời gian thực").
- `STALE`: **Dữ liệu đã cũ — không sử dụng giá tham chiếu để kết luận**.
- `MISSING` / `INSUFFICIENT_DATA`: **Chưa đủ dữ liệu**.
- UI không được chỉnh `as_of_utc` lùi về nến gần nhất để biến dữ liệu cũ thành dữ liệu mới.

## 4. Hợp đồng P3 Web Bundle v1

**Tên:** `besttime-p3-web-bundle-v1`. `web_export.py` không chuyển đổi cấu trúc dữ liệu P2 thành các field phẳng giả định.

```json
{
  "bundle_schema_version": "besttime-p3-web-bundle-v1",
  "as_of_utc": "<P2 as_of_utc>",
  "instrument": {"venue": "binance_um", "instrument_type": "usd_m_perpetual", "symbol": "BTCUSDT"},
  "horizon": "24H",
  "snapshot_digest": "<P2 snapshot_digest>",
  "code_version": "<P2 code_version>",
  "request_digests": {
    "market_brief": "<P2 request_digest>",
    "stress_grid": "<P2 request_digest>",
    "position_review": null
  },
  "display_state": "HISTORICAL_REPLAY",
  "opportunity_status": "NO_VALIDATED_OPPORTUNITY",
  "live_trading": "DISABLED",
  "market_brief": {"...": "Original P2 MarketRiskBriefAssessment.to_dict()"},
  "stress_grid": {"...": "Original P2 StressGridAssessment.to_dict()"},
  "position_review": null
}
```

Các object P2 phải được giữ nguyên, bao gồm `overall_validity`, `assessment_scope`, `governance`, `caveats`, `abstention_reasons`, `snapshot_summary`, các block và từng metric có `status` + `value` + `unit`. Không tạo lại bất kỳ số liệu tài chính nào trong exporter.

**Đồng nhất dữ liệu:** toàn bộ báo cáo trong bundle phải trùng `instrument`, `as_of_utc`, `horizon`, `snapshot_digest`, `code_version`, `snapshot_summary`; nếu khác → từ chối tạo bundle. `request_digest` được giữ riêng cho mỗi phần vì mỗi yêu cầu tính toán khác nhau.

**Determinism:** không đặt trường `generated_at` thay đổi qua mỗi lần chạy. Cùng input tạo cùng bytes JSON (UTF-8, sort keys, không NaN/Infinity). `code_version` phải lấy từ P2 output gốc, không tự thay bằng một commit khác.

**Cấm đưa lên web:** kết quả HAR-RV forward đang bị làm mù, dữ liệu tài khoản/sàn, credentials, hướng dẫn giao dịch và mọi field gợi ý `recommended_side`, `suggested_entry`, `best_setup`, `optimization_rank`, `calibrated_win_probability`, `stop_hit_probability`.

## 5. Hiển thị tiếng Việt: 4 phần chính

| Phần hiển thị | Nguồn dữ liệu P2 thực tế | Quy tắc |
|---|---|---|
| **Nguồn và thời điểm** | `market_brief.snapshot_summary` (`as_of_utc`, `freshness_status`, `data_provenance`, `historical_replay_mode`, `reference_price`) | Không gọi "mới" với historical replay; ẩn giá khi thiếu / cũ. |
| **Biến động trước đây** | `market_brief.realized_volatility_block.data.historical_rv_percentile_context.current_rv_percentile_rank.value`; `historical_excursion_block.data.distributions.max_up_excursion/max_down_excursion` | Chỉ render khi block/metric `VALID`. Trình bày "cao hơn khoảng X% giai đoạn so sánh", "tăng/giảm điển hình"; không suy ra xác suất giao dịch. |
| **Nếu giá thay đổi** | `stress_grid.stress_grid_block.data.rows[*].shock_pct`, `shocked_price`, `historical_exceedance` | Mọi giá là giả định; nếu trạng thái không `VALID`, hiển thị lời giải thích thay vì 0/NaN. |
| **Vị thế đã có (tùy chọn)** | `position_review.position_risk_review_block.data` | Chỉ khi có file review từ Python. Không tự tính trong JS; nhắc rằng giá thanh lý chỉ là ước tính có điều kiện. |

Dòng cố định ở giao diện: **"Hệ thống không tự mua bán; hiện chưa có chiến lược đủ bằng chứng để đề xuất mua hoặc bán."**

Các mã dài (`snapshot_digest`, `request_digest`, `code_version`) chỉ xuất hiện trong **Xem chi tiết dữ liệu**, nhưng được giữ nguyên đầy đủ và có nút sao chép.

## 6. Workstreams

- **P3.1 — Lock spec + JSON contract:** ba file này và test bundle; không tạo giao diện trước khi thống nhất hợp đồng.
- **P3-A — Web static-first:** React + TypeScript, chọn bundle có sẵn và nạp file JSON trực tiếp; không có API bắt buộc.
- **P3-B — Dễ đọc:** diễn giải tiếng Việt, biểu đồ và bảng; các cảnh báo thiếu dữ liệu được ưu tiên hơn số liệu.
- **P3-C — Vị thế tùy chọn:** chỉ xem review đã được Python tính; muốn tương tác nhập mới phải có phương thức Python riêng, chưa nằm trong P3.1.
- **P3-D — Chạy với dữ liệu thật:** Native-PIT là nguồn chính, archive chỉ bổ sung lịch sử tùy chọn; kiểm thử thiếu/cũ, không đọc HAR-RV outcomes.

## 7. Tiêu chí nghiệm thu (P3-AC1…AC6)

1. **AC1 — Có giá trị khi chưa nhập vị thế:** BTC/ETH + 4H/24H/72H khi có bundle hợp lệ cho phép xem giá/độ mới, biến động lịch sử, mức tăng/giảm và bảng giả định. Nếu thiếu bundle báo thiếu rõ ràng, không bịa dữ liệu.
2. **AC2 — Dễ hiểu mà không sai:** màn hình chính không cần biết RV/P95/SHA; mỗi thống kê chỉ hiện khi `VALID`, phải phân biệt số liệu quá khứ với kịch bản giả định và không có đề xuất mua/bán.
3. **AC3 — Kiểm tra trên dữ liệu thật:** có kết quả chạy Native-PIT (read-only) không bắt buộc archive cho các trường hợp giá hợp lệ, thiếu một phần và quá hạn, kèm lời giải thích phần nào còn dùng được.
4. **AC4 — Truy vết và tái lập:** Text/Markdown/JSON hoặc UI chi tiết lưu nguyên `as_of_utc`, `snapshot_digest`, ba request digests tương ứng, `code_version`; xuất JSON xác định và không thay số liệu P2.
5. **AC5 — Không phá P1/P2:** CI vẫn PASS P1 31/31, P2 21/21, toàn bộ offline Python + build/test web; không có web math, HAR-RV outcome reads, live execution hoặc tài khoản sàn.
6. **AC6 — Kiểm tra trải nghiệm:** một người dùng không biết các thuật ngữ có thể trả lời ba câu hỏi ở §1 bằng bản mẫu trên dữ liệu thật; ghi checklist và ví dụ tốt/xấu, không nhầm shock với điểm cắt lỗ được khuyến nghị.

## 8. Quyết định chưa đưa vào P3.1

- Native-PIT chạy P3.3 lấy UTC hiện tại làm `as_of` mặc định, không tự lùi về capture cuối để làm dữ liệu cũ trông như mới. Kiểm tra giá và khoảng trống dữ liệu thật còn nằm trong nghiệm thu thực địa.
- Local read-only endpoint để tính Position Review khi người dùng nhập mới: **chưa phê duyệt**.
- Tự động gọi Binance, lưu tài khoản cá nhân, đưa ra Entry/SL/TP hoặc giao dịch: **ngoài phạm vi**.

**Giới hạn truy vết:** P3.1 chỉ đối chiếu mã băm và metadata do P2 cung cấp; không xác thực nguồn gốc cryptographic của một file JSON do bên thứ ba gửi. Không tuyên bố một file tự tải lên là dữ liệu sàn đã xác thực.

## 9. P3.3 — Quy tắc Native-PIT-first (đã triển khai trên nhánh P3)

- Lệnh chạy thực địa mặc định: `python -m pit_research.p3_field_validation --pit-root <THU_MUC_CO_MANIFEST_DB>`. `--exports-root` không bắt buộc.
- Nến Native được đọc chỉ bằng SQLite `mode=ro` và blob zstd đã xác thực SHA-256. Mỗi capture phải đúng nguồn, endpoint, symbol, loại thị trường và khung nến `5m`; chỉ dùng lần thu thập gốc đã thành công, không dùng `BACKFILLED` làm Native.
- Nến chưa đóng hoặc được nhận sau mốc `as_of_utc` bị loại; với cùng `open_time_ms`, giữ phiên bản nến đóng có `response_received_ms` sớm nhất. Thời điểm nhận đó cũng được giữ trong `bar_availability_utc` của snapshot.
- Với báo cáo vận hành, `reference_price` **chỉ** đến từ nến Native-PIT đã đóng và còn mới. Không có Native hợp lệ thì không dùng archive để thay giá. Phân phối lịch sử thiếu mẫu vẫn có thể `INSUFFICIENT_DATA` riêng, trong khi bảng stress giá vẫn có thể hợp lệ.
- Nếu có archive, chỉ bổ sung nến kết thúc **trước nến Native đầu tiên**; báo cáo phải ghi `NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE`, tuyệt đối không nâng nến archive thành Native-PIT.
- BTC và ETH phải có stream thu thập tương ứng. Cấu hình collector mặc định chưa thu ETH; khi không có nến ETH thật phải hiển thị thiếu dữ liệu, không thay bằng BTC.
- Native-PIT không cần đọc HAR-RV forward outcomes. Live trading luôn bị tắt. P3.3 chưa nghiệm thu thực địa khi chưa có bằng chứng local và walkthrough trên web.
