---
title: "Besttime-Crypto v2 — Native-PIT Forward Collector Spec v1.0.1"
date: "2026-12-03"
status: "SPEC_V1_0_1_CODED_OFFLINE_TESTED__SMOKE_SOAK_NOT_STARTED"
research_cycle: "G0_v2.1a_CLOSED_NO_CANDIDATE_FOR_T1"
implementation_scope: "Phase 1 — Binance BTCUSDT public read-only"
---

# Native-PIT Forward Collector — Spec v1.0.1

## 0. Mục đích, phạm vi và những gì KHÔNG làm

**Mục đích:** lưu *những byte phản hồi API đã được một collector quan sát tại thời gian cụ thể*, cùng timing, trạng thái và bằng chứng toàn vẹn. Cho phép tạo dataset as-observed trong tương lai. **Không** khẳng định thời điểm công bố gốc của sàn chỉ từ một timestamp sự kiện; không tái tạo native-PIT bằng historical backfill.

- Chỉ Binance Spot BTCUSDT và Binance USDⓈ-M BTCUSDT, public REST, không API key, không broker/trade endpoints.
- Phase 1: **1 Python worker**, **SQLite WAL**, **content-addressed blob store** (zstd); có manifest, gap reconciliation, drift alerts, clock observations và daily seal.
- Phase 2 Deribit Options IV/DVOL **ngoài spec triển khai Phase 1**; không dựng schema phái sinh sâu hoặc đặt tài khoản.
- G0 v2.1a giữ `CLOSED / NO_CANDIDATE_FOR_T1`; không train, tune, backtest, G4, paper/live orders.
- Version 1.0.1 là thiết kế triển khai, **không phải bằng chứng collector đã chạy**. Không tự đặt SLO hiệu quả dựa trên phép đo chưa thực hiện.

## 1. API schedule (Phase 1)

Tất cả mốc theo **UTC**, lập lưới slot cố định từ lúc *activation* thực tế; không backdate các slot trước ngày kích hoạt. Mỗi endpoint phải có stream ID ổn định, HTTP method, host, đường dẫn, params, slot cadence, timeout, retries trong source-controlled `streams.yaml` hoặc hằng số config.

| Stream ID | Base host và GET path | Params | Lịch gọi đề xuất | Dữ liệu và lưu ý |
|---|---|---|---|---|
| `um_oi_now` | `https://fapi.binance.com/fapi/v1/openInterest` | `symbol=BTCUSDT` | `*/5` phút, lệch 8 giây | Snapshot hiện tại, `time` của sàn, không phải OI history trong cùng khoảng |
| `um_oi_hist5` | `https://fapi.binance.com/futures/data/openInterestHist` | `symbol=BTCUSDT&period=5m&limit=3` | `*/5` phút, lệch 20 giây | Một số điểm thống kê gần nhất; giữ cả bản trả về lặp lại/chỉnh sửa, đo **first-seen** từng timestamp |
| `um_premium` | `https://fapi.binance.com/fapi/v1/premiumIndex` | `symbol=BTCUSDT` | `*/5` phút, lệch 35 giây | Snapshot mark/index/funding, không phải lịch sử settlement |
| `um_funding_settled` | `https://fapi.binance.com/fapi/v1/fundingRate` | `symbol=BTCUSDT&limit=20` | Mỗi giờ, phút `:03` | Phát hiện settled funding mới (không mặc định mọi thời kỳ đều 8h); raw response ghi mỗi lần |
| `um_funding_config` | `https://fapi.binance.com/fapi/v1/fundingInfo` | Không params | Mỗi giờ, phút `:05` | **Chỉ** thông tin các symbol có điều chỉnh cap/floor/interval; `[]` không suy ra lịch sử chuẩn |
| `um_exchange_info` | `https://fapi.binance.com/fapi/v1/exchangeInfo` | Không params | Mỗi giờ, phút `:07` | Toàn bộ response, chỉ trích BTCUSDT ở derived view; không loại các trường khi lưu raw |
| `spot_kline_5m` | `https://api.binance.com/api/v3/klines` | `symbol=BTCUSDT&interval=5m&limit=15` | Mỗi giờ, phút `:01` | Giữ nguyên 15 nến nhận được; view chỉ công nhận nến **đã đóng** trước khi request bắt đầu |
| `um_kline_5m` | `https://fapi.binance.com/fapi/v1/klines` | `symbol=BTCUSDT&interval=5m&limit=15` | Mỗi giờ, phút `:01` (sau spot) | Tương tự, 12 nến/h + overlap; không gán provenance cho cả cây nến trước khi phản hồi về |
| `um_clock` | `https://fapi.binance.com/fapi/v1/time` | Không params | Mỗi giờ, phút `:00` | Capture raw response **và** ghi `clock_checks` |

**Phân biệt event / publication / observation:** `openInterestHist.timestamp` được tài liệu hiện tại mô tả là end-of-period nhưng lịch sử Vision đã thay đổi semantics; **không** dùng nhãn sàn để làm observation time. Khi một điểm `timestamp=X` lần đầu xuất hiện, `first_seen_received_at` được xác định từ lần response có chứa điểm đó, không từ X. Với chu kỳ 5 phút, publication time thực nằm trong một **khoảng bị chặn bởi các lần poll thành công**, chứ không thể biết chính xác chỉ từ 2 endpoints; nếu thiếu poll thì khoảng rộng hơn. `um_oi_now` và `um_oi_hist5` có thể khác semantics/aggregation nên **không** ép equality value-wise.

**Kline:** gọi `limit=15` mỗi giờ đủ dư ba bar cho schedule bình thường; response có thể chứa bar đang hình thành. Raw giữ nguyên, derived view chỉ lấy bars `close_time_ms < request_started_ms`, đồng thời phải đối chiếu khả năng finalization/revisions bằng các lần trả về kế tiếp. Nếu downtime > 1 giờ, tải bù klines được gắn `BACKFILLED` và first-seen là thời điểm tải; không trình bày như native observation tại giờ gốc.

**Tần suất và rate limit:** cấu hình đề xuất, phải smoke-test theo điều kiện truy cập thực; obey `Retry-After`, `429`, `418`, rate-limit headers. Dừng/throttle thích hợp; tuyệt đối không dùng retry vô hạn. Trong vài phút có thể ưu tiên OI realtime/history hơn các stream khác.

**Nguồn tài liệu sàn (đã xác minh 03/12/2026):**
- USDⓈ-M API reference (OI, OI history, fundingInfo, fundingRate, klines, clock): https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Open-Interest-Statistics
- Spot REST API: https://developers.binance.com/en/docs/products/spot/rest-api
- OI history chỉ truy vấn latest ~1 month theo documentation, không phải lịch sử PIT vô thời hạn.

## 2. Timestamp và capture envelope

Mọi observation event trong `captures` là một **attempt** hoặc một **gap declaration** append-only, không phải một hàng overwritten per scheduled slot.

```json
{
  "capture_id": "uuidv7-or-uuid4-per-attempt",
  "collector_version": "pit-collector-1.0.0",
  "stream_id": "um_oi_now",
  "source": "binance_um",
  "endpoint": "/fapi/v1/openInterest",
  "request_params": {"symbol": "BTCUSDT"},
  "scheduled_slot_utc": "2026-12-03T06:05:00Z",
  "attempt_no": 1,
  "request_started_utc": "2026-12-03T06:05:00.112Z",
  "response_received_utc": "2026-12-03T06:05:00.289Z",
  "rtt_ms": 177,
  "http_date_header": "Thu, 03 Dec 2026 06:05:00 GMT",
  "http_status": 200,
  "exchange_event_time_ms": null,
  "capture_status": "SUCCESS",
  "capture_origin": "NATIVE_REALTIME",
  "payload_bytes": 84,
  "raw_payload_sha256": "hex-sha256",
  "schema_fingerprint": "hex-sha256",
  "schema_drift_detected": false
}
```

**Mốc thời gian bắt buộc:** `scheduled_slot`, `request_started`, `response_received`, `inserted_utc`, clock-check midpoint/rtt. Độ dài RTT dùng monotonic clock; UTC wall time dùng timezone-aware. `http_date_header` (độ phân giải giây) là một chỉ dấu đối chiếu, không được dùng để sửa observation timestamp hay tự nhận native publication lag. Với phản hồi chứa nhiều data points (`openInterestHist`, klines), mỗi point ở view dẫn xuất nhận `observed_at = response_received_utc` của response đó hoặc **earliest successful capture** thật sự chứa nó.

**Raw bytes định nghĩa rõ:** SHA-256 của các **HTTP response-body bytes do HTTP client trả về trước JSON parsing**. Thư viện HTTP thường tự giải nén `Content-Encoding`; đây là `client-decoded response entity`, **không đảm bảo là on-the-wire compressed bytes**. Lưu nguyên byte-array đó, ghi `Content-Encoding`/`Content-Type`/HTTP headers; zstd là *lớp nén kho lưu trữ* có thể đảo ngược và không thay đổi digest gốc. Nếu muốn exact wire capture phải thay giao thức thu thập, **không tuyên bố đang lưu wire bytes**.

## 3. Storage / filesystem layout

```text
pit_evidence/
  manifest.db
  raw/sha256/<first2>/<next2>/<sha256>.body.zst
  seals/YYYY-MM-DD.jsonl            # record seal append-only theo UTC ngày INSERT
  exports/                           # derived PIT views, disposable
  tmp/                               # staging để atomic publish
```

`raw_sha256` tính từ original client-decoded body bytes. Blob không đổi sau khi đã publish. Giữ body cả HTTP `4xx/5xx` khi có bytes, không hash `null` thành empty body. Empty bodies hợp lệ phân biệt zero bytes với không có response.

### 3.1 SQLite DDL — tối giản, hai bảng

```sql
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=5000;
PRAGMA synchronous=FULL;

CREATE TABLE IF NOT EXISTS captures (
  capture_id            TEXT PRIMARY KEY,
  collector_version     TEXT NOT NULL,
  config_sha256         TEXT NOT NULL,
  stream_id             TEXT NOT NULL,
  source                TEXT NOT NULL,
  endpoint              TEXT NOT NULL,
  request_params_json   TEXT NOT NULL,
  scheduled_slot_ms     INTEGER NOT NULL,
  attempt_no            INTEGER NOT NULL CHECK (attempt_no >= 0),
  capture_origin        TEXT NOT NULL CHECK (capture_origin IN
                           ('NATIVE_REALTIME','NATIVE_LATE','BACKFILLED','GAP_RECONCILED')),
  capture_status        TEXT NOT NULL CHECK (capture_status IN
                           ('SUCCESS','HTTP_ERROR','NETWORK_ERROR','TIMEOUT',
                            'DECODE_ERROR','MISSING_CAPTURE')),
  request_started_ms    INTEGER,
  response_received_ms  INTEGER,
  rtt_ms                REAL,
  http_status           INTEGER,
  http_date_header      TEXT,
  response_headers_json TEXT,
  content_encoding      TEXT,
  exchange_event_ms     INTEGER,
  payload_bytes         INTEGER,
  raw_payload_sha256    TEXT,
  raw_blob_path         TEXT,
  schema_fingerprint    TEXT,
  schema_drift_detected INTEGER CHECK(schema_drift_detected IN (0,1)),
  error_class           TEXT,
  inserted_ms           INTEGER NOT NULL,
  UNIQUE(stream_id, scheduled_slot_ms, attempt_no, capture_origin),
  CHECK (
      (capture_status = 'MISSING_CAPTURE' AND capture_origin = 'GAP_RECONCILED'
       AND attempt_no = 0 AND request_started_ms IS NULL
       AND response_received_ms IS NULL AND raw_payload_sha256 IS NULL)
      OR (capture_status <> 'MISSING_CAPTURE' AND attempt_no >= 1)
  ),
  CHECK (raw_payload_sha256 IS NULL OR
         (length(raw_payload_sha256) = 64 AND payload_bytes IS NOT NULL
          AND raw_blob_path IS NOT NULL)),
  CHECK (capture_status <> 'SUCCESS' OR
         (response_received_ms IS NOT NULL AND raw_payload_sha256 IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS idx_capture_stream_slot
  ON captures(stream_id, scheduled_slot_ms);
CREATE INDEX IF NOT EXISTS idx_capture_received
  ON captures(stream_id, response_received_ms);
CREATE INDEX IF NOT EXISTS idx_capture_hash
  ON captures(raw_payload_sha256);
CREATE INDEX IF NOT EXISTS idx_capture_inserted
  ON captures(inserted_ms);

CREATE TABLE IF NOT EXISTS clock_checks (
  clock_check_id       TEXT PRIMARY KEY,
  capture_id          TEXT NOT NULL UNIQUE REFERENCES captures(capture_id),
  request_started_ms  INTEGER NOT NULL,
  response_received_ms INTEGER NOT NULL,
  server_time_ms      INTEGER NOT NULL,
  rtt_ms              REAL NOT NULL,
  offset_midpoint_ms  REAL NOT NULL,
  offset_error_bound_ms REAL NOT NULL,
  inserted_ms         INTEGER NOT NULL
);

CREATE TRIGGER IF NOT EXISTS captures_no_update
BEFORE UPDATE ON captures BEGIN SELECT RAISE(ABORT, 'append-only captures'); END;
CREATE TRIGGER IF NOT EXISTS captures_no_delete
BEFORE DELETE ON captures BEGIN SELECT RAISE(ABORT, 'append-only captures'); END;
CREATE TRIGGER IF NOT EXISTS clock_no_update
BEFORE UPDATE ON clock_checks BEGIN SELECT RAISE(ABORT, 'append-only clock_checks'); END;
CREATE TRIGGER IF NOT EXISTS clock_no_delete
BEFORE DELETE ON clock_checks BEGIN SELECT RAISE(ABORT, 'append-only clock_checks'); END;
```

Clock offset ước lượng: `server_time_ms - (request_started_ms+response_received_ms)/2`; `offset_error_bound_ms >= RTT/2` (nếu local clock có drift thì uncertainty phải lớn hơn). Offset chỉ là monitoring, không được dùng để đặt `observed_at` sớm hơn receipt time. SQLite triggers giúp chống mutate trong code ứng dụng; **không** biến file database thành bất biến mật mã nếu người có quyền FS sửa database.

### 3.2 Atomic persistence, retry và idempotency

1. Gọi API với connect/read timeout hữu hạn, monotonic RTT; ghi response body bytes **trước** JSON decode.
2. SHA-256 body bytes -> ghi `.zst.tmp` vào staging cùng filesystem, `fsync` file; `os.replace` tới content-addressed path nếu chưa tồn tại; `fsync` directory nếu OS hỗ trợ.
3. `BEGIN IMMEDIATE` rồi `INSERT` **capture attempt**, `COMMIT`. Với `/time`, insert `clock_checks` trong **cùng SQLite transaction**.
4. Nếu crash **sau blob, trước DB**, chỉ có orphan blob, được phép giữ nguyên và audit sau; **không** được có DB reference tới blob chưa durable.
5. Retry timeout/429/5xx dưới backoff+jitter, tối đa 2 lần sau attempt đầu (cấu hình); **mỗi attempt được ghi thành row riêng** với `attempt_no` tăng dần. Retry không overwrite attempt trước; một slot có thể có nhiều attempts và nhiều payload.
6. Nếu sau restart có collision `(stream_id,slot,attempt_no,origin)`, đọc lại manifest để lấy next attempt; không xóa row. `capture_id` là unique per attempt, **không dùng deterministic slot ID làm PK**.

**Độ trễ:** `slot` là planned fire time (lưới UTC + offset_s) chứ không phải bare grid boundary; các request phản hồi sau `slot + grace` vẫn được lưu với `NATIVE_LATE`, và data point chỉ được dùng as-of thực tế tại receipt time. Ví dụ grace khởi đầu 120s cho mọi stream, tính từ planned fire slot đã cộng offset (retry budget 45s, timeout 8s); đây là quy ước theo dõi chất lượng, **không** giả định API đã có thông tin trong grace.

## 4. Gap reconciliation, historical backfill và drift

- Reconciler thực thi **on startup và mỗi giờ**. Liệt kê expected slots theo activation config đã versioned. Chỉ kiểm tra slot đã qua `slot + grace + retry_budget`.
- Nếu slot **không có thành công đúng hạn** (có thể có TIMEOUT/HTTP_ERROR), insert một row `MISSING_CAPTURE`, `attempt_no=0`, `capture_origin=GAP_RECONCILED`. Không chạy lại request từ quá khứ dưới cùng origin để làm như đã biết đúng slot.
- `MISSING_CAPTURE` là tuyên bố “không có successful on-time capture” chứ **không** có nghĩa worker chắc chắn chưa từng cố request. Row attempt thất bại vẫn còn.
- Late response có thể xuất hiện sau gap -> lưu attempt thật với `NATIVE_LATE` và không xóa gap; query coverage phải phân loại đúng `on-time success`, `late success`, `failure-only`, `missing`.
- Backfill Spot/Perp historical klines hoặc OIHist trong giới hạn truy cập hiện tại -> `BACKFILLED`, ghi `request_started`/`response_received` thật; **không** coi event timestamp là actual observation time của historical slot.
- `schema_fingerprint = SHA256(canonical JSON-type-tree)`: duyệt object keys+value types (bao gồm nested arrays/objects, `null`/number/string/boolean), không hash giá trị; ở mọi cấp array, gộp đệ quy cây object/type của tất cả phần tử dị thể, không hash array length/order hoặc chỉ phần tử đầu. Khi mảng symbols có thêm altcoin sử dụng tập filter con đã thấy, không gây drift giả. So sánh với fingerprint cuối cùng *đã ghi ở captures cho stream*; nếu khác gắn `schema_drift_detected=1` mà vẫn lưu body. Unparseable JSON -> `DECODE_ERROR` vẫn giữ raw body.
- Raw schema drift là **alert**, không sửa retroactively historical files; `fundingInfo []` và response thiếu symbol **không** chứng minh thông số mặc định hoặc cap/floor historical.

## 5. Daily sealing, backup và health

- Cuối mỗi ngày UTC, xuất **canonical JSONL của rows có `inserted_ms` thuộc ngày đó**, sort bởi `(inserted_ms, capture_id)`; hash SHA-256 bytes cùng count và hash seal trước, cùng `captures_count` và `clock_checks_count`, thành record vào `seals/YYYY-MM-DD.jsonl`. Seal theo **insert day**, không theo scheduled slot, nên gap khai báo muộn không sửa seal cũ.
- Single worker seal ngày D từ **D+1 00:01:00 UTC** trở đi, khi không còn in-flight attempt ghi dữ liệu vào D; chỉ seal khi transaction/worker drain hoàn tất cho khoảng thời gian đó; các bổ sung sau seal được đưa vào ngày insert thật và liên kết tới slot cũ. Không rewrite seal đã publish; nếu cần sửa lỗi sealing, emit **supplemental/correction seal**.
- Backup nguyên DB bằng SQLite backup API cùng blob directory và seals; restore phải kiểm tra từng manifest reference (SHA-256 decompressed == `raw_payload_sha256`) và seal chain. **Bản seal phải sao chép off-host**; hash chỉ lưu trên cùng máy không chống được kẻ có quyền sửa tất cả file.
- Metrics read-only: expected slots, on-time successful %, late %, missing %, malformed %, schema drift count, median/p95 RTT, clock offset and uncertainty, orphan blobs, missing blob references, last receipt age. Kích thước lưu trữ/nhu cầu RAM phải đo trong smoke/soak; không cam kết trước “vài trăm MB/năm” hoặc “<50MB RAM”.

## 6. Kiểm định nghiệm thu tối thiểu trước khi bật collector liên tục

| Case | Điều kiện PASS |
|---|---|
| Raw-byte fidelity | Hash body nhận ban đầu == SHA-256 của bytes giải nén từ blob, dù JSON key order khác |
| Kline in-progress | Row hiện tại trong payload giữ raw nhưng derived `closed` view loại nó |
| Retry + error | 429/timeout tạo rows riêng; backoff hữu hạn, không ghi SUCCESS giả |
| Restart + gaps | Tạo đúng một GAP row cho từng overdue missing slot; chạy reconciler lần 2 không thêm duplicate |
| Late after gap | Native-late stored với actual receipt; gap row giữ nguyên |
| Schema drift | Key/type mới kích hoạt drift flag, payload vẫn lưu được |
| Crash between blob/DB | Không có dangling DB reference, orphan blob không gây mất dữ liệu |
| Blob dedup | Cùng body SHA chỉ 1 blob, có thể nhiều captures rows |
| Clock-check | Offset midpoint/RTT lưu chính xác, không backdate data availability |
| Read-only contract | Chỉ GET public; không key, không user-data, không order paths |
| Smoke API | Chạy có timeout; log thật response schema, HTTP status, rate headers, kích thước blob và RTT |
| 24h soak | Capture slots đúng lịch với network fallback; ghi đầy đủ các slot thất bại hoặc miss; seal & restore verify |

**Deployment gate:** Phase 1 được phép bật liên tục khi tests, smoke và soak PASS; nếu region/network chặn Binance, ghi blocker; không tìm cách che giấu lỗi bằng historical backfill. Đánh dấu `COLLECTOR_RUNNING` riêng với `RESEARCH_CYCLE=CLOSED`. Không tự chuyển sang live/auto-execution hoặc G4.

## 7. Quyết định bị hoãn ngoài v1.0

- Deribit IV/DVOL: chỉ triển khai Phase 2 sau khi kiểm tra `get_book_summary_by_currency` có đúng các trường thực tế, pagination/schema, volume và cả trạng thái expiry/strike; tách book summary snapshots khỏi ATM IV tự tính (và khỏi DVOL).
- Mở rộng multiasset/venue, liquidation stream, advanced feature factory, HAR-CJ/HARQ models, statistical power redesign, research claims, trading đều không thuộc collector v1.0.

## 8. Phán quyết

`SPEC_V1.0.1_CODED_OFFLINE_TESTED` · `COLLECTOR_RUNTIME=NOT_DEPLOYED` · `RESEARCH_G0_V2.1A=CLOSED_NO_CANDIDATE_FOR_T1`.

Không thay đổi frozen contract hoặc bất kỳ artifacts của G2.


## 9. Chốt quy ước triển khai v1.0.1 (bổ sung cho v1.0)

Đây là bản spec cập nhật từ v1.0; bản cũ chỉ dùng để đối chiếu thay đổi. Năm quy ước dưới đây là hợp đồng implementation **không phải** dữ liệu thu thập đã nghiệm thu:

1. **Schema type-tree:** `type_tree(list)` không gắn index hoặc độ dài; hợp nhất tập key/type đệ quy qua mọi phần tử, kể cả object lồng nhau như `symbols[].filters[]`. Mảng dị thể được xử lý bằng union có thứ tự xác định. Một kiểu field mới ở bất kỳ độ sâu nào làm thay đổi fingerprint; thêm item thuộc kiểu/khóa đã biết không làm thay đổi. Do cách union, kiểu riêng của từng phần tử có thể không còn phân biệt được sau khi tổng hợp; dùng raw body để kiểm tra từng sự kiện cụ thể.
2. **Mốc slot:** `scheduled_slot_ms = floor((now_ms-offset_ms)/cadence_ms)*cadence_ms + offset_ms` là planned-fire UTC, đã bao gồm phase offset. `grace_ms` tính từ planned fire; **120 giây** cho mọi stream trong cấu hình mẫu; retry budget **45 giây** và per-attempt timeout **8 giây**. Không tính grace từ bare grid như `:05:00` nếu scheduled fire là `:05:35`.
3. **Activation:** mỗi stream có `active_from_utc` được explicit persisted trong `pit_evidence/streams.json` khi chạy `activate` một lần. Không dùng `MIN(scheduled_slot_ms)` để suy ngược activation. Snapshot chuẩn hóa config được giữ trong `pit_evidence/configs/<sha256>.json`; `config_sha256` lưu vào từng record để xác định phiên bản. Các thay đổi lịch sau này cần migration config có kiểm soát, không sửa ngầm file đã kích hoạt.
4. **Blob và attempt:** `raw_blob_path` là **POSIX relative** tính từ `pit_evidence/`. `attempt_no` bắt đầu 1, tăng đơn điệu qua `NATIVE_REALTIME` → `NATIVE_LATE` trong cùng `stream_id,slot` (và được giữ khi restart); GAP sử dụng `attempt_no=0`. Mọi payload thành công và HTTP errors với body đều được hash/nén; ghi raw blob durable trước DB commit. Trên Windows, không khẳng định hỗ trợ fsync directory nơi OS không cho phép.
5. **Daily seals:** worker tự seal ngày D từ `D+1 00:01:00 UTC` khi không còn in-flight. Seal đặt trên ngày **INSERTED UTC**, không phải ngày scheduled. Xuất `.rows.jsonl` có cả `captures` và `clock_checks` theo thứ tự deterministic; `.jsonl` seal ghi `captures_count`, `clock_checks_count`, `records_sha256`, previous seal và seal hash. Ngày trống cũng được seal trong chuỗi. Reconciler cursor lưu độc lập với DB, được cập nhật sau gap declaration để restart không bỏ sót. Nếu đồng hồ lùi vào ngày đã niêm phong, collector fail closed thay vì âm thầm chèn dữ liệu cũ.

**Implementation mapping:** `pit_collector/config.py`, `schema_fp.py`, `storage.py`, `client.py`, `reconciler.py`, `sealer.py`, `worker.py`, `compression.py`, `views.py`, `tests/test_acceptance.py`. `zstandard` là dependency triển khai; nếu môi trường offline chưa có wheel, CI có thể dùng `zstd` CLI làm fallback. Không dùng fallback này để tuyên bố đã smoke test.

**Trạng thái nghiệm thu tại thời điểm đóng gói:** offline unit/integration **22/22 PASS**; hai acceptance cuối **Smoke API** và **24h soak** = `NOT_STARTED`. Chưa gọi API thật, chưa có native-PIT collector vận hành trên máy Windows, chưa có số liệu performance/reliability measured.

**Single-instance guard:** mutating CLI commands `once/run/reconcile/seal` acquire an OS advisory `worker.lock` (fcntl/flock on Unix, msvcrt.locking on Windows); a second process fails closed. Read-only health/verify remain available.
