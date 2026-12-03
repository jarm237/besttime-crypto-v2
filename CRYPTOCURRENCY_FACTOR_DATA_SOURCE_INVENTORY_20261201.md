# Cryptocurrency Factor Data Source Inventory & Feasibility Assessment

**Phiên bản:** 01/12/2026

**Phạm vi:** khảo sát khả năng đo lường và tái hiện dữ liệu; không lựa chọn factor, không xây feature set, không kiểm định predictive edge và không thiết kế platform v2.

**Revision:** đã tích hợp phản biện độc lập và thêm manifest tái lập lúc 08:46 UTC ngày 01/12/2026.

## Kết luận điều hành

Khung 11 nhóm yếu tố của literature review được giữ lại, nhưng **giá trị nghiên cứu của một yếu tố** và **khả năng thu thập dữ liệu để đo yếu tố đó** được đánh giá riêng. Đơn vị đánh giá trong tài liệu này là:

> **metric × nguồn × asset/universe × khoảng thời gian × độ phân giải × use case**

Không còn xếp toàn bộ một nhóm yếu tố vào ba tầng cố định. Cụm từ phù hợp cho các archive công khai là **Public Historical Data — Conditionally PIT Usable**: tải được lịch sử và kiểm tra được checksum không đồng nghĩa tái hiện được đúng tập thông tin từng khả dụng trong quá khứ.

Tám phép thử nhỏ trong checklist đã được chạy lại bằng script một lần, không dựng data pipeline. Exact URL, retrieval UTC, HTTP status, hash, schema/count invariants và diễn giải giới hạn nằm trong [reproducibility manifest](data-source-sample-verification-manifest-20261201.json); [script tái lập](verify-data-source-samples.ps1) không lưu raw data vào repo. Đây là **local reproduction có provenance**, chưa phải independent third-party reproduction. CFTC mới đạt `FILE_DATE_RANGE_VERIFIED`, không phải universe-level coverage. **Chưa nguồn/metric nào được gắn `RESEARCH_QUALIFIED`.**

## 1. Hai trục nghiên cứu phải tách biệt

| Trục | Câu hỏi | Kết quả thuộc trục này |
|---|---|---|
| Economic/research relevance | Metric có quan hệ gì với price formation, return, volatility, liquidity hay risk premium? | Literature review, identification, endogeneity, horizon |
| Measurement/data feasibility | Có đo đúng construct, đủ lịch sử, đúng PIT, đủ quyền sử dụng và chi phí chấp nhận được không? | Báo cáo này |

Một yếu tố có bằng chứng kinh tế mạnh vẫn có thể không đo được đáng tin cậy. Ngược lại, một chuỗi dễ tải không tự động có construct validity hoặc predictive value.

## 2. Khung 11 nhóm yếu tố được giữ lại

| # | Nhóm | Metric đại diện cần đánh giá riêng | Nguồn gốc ưu tiên |
|---:|---|---|---|
| 1 | Giao dịch, thanh khoản và microstructure | signed order flow, spread, depth, volume, toxicity | feed giao dịch/order book gốc |
| 2 | Giá quá khứ và market-wide factors | momentum, reversal, size, market return, realized volatility, jumps | spot trades/klines, universe metadata |
| 3 | Derivatives và leverage | funding, basis, OI, liquidation, options IV/skew | exchange feed, vendor tick data |
| 4 | Network/on-chain | active addresses, transactions, fees, hashrate | node/blockchain, metric provider |
| 5 | Supply/tokenomics | issuance, halving, unlock, vesting, burn | blockchain, governance/Git, vendor unlock |
| 6 | Stablecoins | supply, mint/burn, transfers, peg dislocation | blockchain, issuer, aggregator |
| 7 | Macro | FOMC, CPI, NFP, yields, liquidity conditions | release/vintage chính thức |
| 8 | Liên thị trường | equity, rates, FX, commodities, risk-off shocks | venue/official macro-market data |
| 9 | Tổ chức và dòng vốn | ETF/ETP flows, holdings, creations/redemptions | issuer, exchange, regulatory filings |
| 10 | Attention, sentiment và news | pageviews/search, social/news sentiment | platform/API/archive cụ thể |
| 11 | Regulation, security và events | bans, enforcement, classifications, hacks | văn bản và timestamp công bố chính thức |

Việc gộp các metric vào cùng một nhóm chỉ để tổ chức literature; nó không tạo ra kết luận chung về chất lượng dữ liệu của nhóm.

## 3. Khung đánh giá nguồn

Mỗi bản ghi nguồn phải trả lời độc lập chín chiều sau:

| Chiều | Tiêu chí tối thiểu |
|---|---|
| Construct validity | Field đo trực tiếp construct hay chỉ là proxy? Định nghĩa có ổn định không? |
| Accessibility | Public, trial, paid, account/API key hay manual? |
| Historical coverage | Ngày đầu/cuối, asset/universe và lifecycle/delisting |
| Temporal resolution | Tick, event, minute, hourly, daily, weekly; timestamp biểu diễn điều gì? |
| PIT integrity | Có availability/release timestamp và vintage/as-of không? Có backfill/revision không? |
| Completeness | Gap, duplicate, censoring, survivorship, chain reorg và coverage change |
| Licensing | Quyền truy cập, lưu, xử lý, dẫn xuất và redistribution |
| Economic cost | Subscription, API quota, storage, compute và công sức kiểm tra |
| Empirical verification | Đã tải file thật, kiểm tra schema/timestamp/unit/coverage chưa? |

### Vector bằng chứng

Không gộp các chiều evidence thành một điểm 0–4 vì sample execution, coverage, PIT, license và construct validity không phải một thang tuyến tính. Mỗi kết luận dùng vector:

| Trục | Giá trị ví dụ | Ý nghĩa |
|---|---|---|
| `execution` | `UNVERIFIED`, `DOC_ONLY`, `LOCAL_REPRODUCED_WITH_MANIFEST`, `INDEPENDENTLY_REPRODUCED` | Dữ liệu thật đã được chạy và có provenance đến đâu |
| `docs` | `UNVERIFIED`, `VERIFIED`, `CONFLICTING` | Tài liệu chính thức có hỗ trợ semantics/entitlement không |
| `coverage` | `NOT_TESTED`, `SAMPLE_ONLY`, `FILE_DATE_RANGE_VERIFIED`, `DECLARED_GRID_VERIFIED` | Độ phủ nào thực sự đã kiểm tra |
| `PIT` | `UNPROVEN`, `REPORT_DATE_ONLY`, `CAPTURE_TIME_ONLY`, `DATE_LEVEL_VINTAGE`, `QUALIFIED` | Có tái hiện information set ex ante không |
| `license` | `UNREVIEWED`, `DOC_ONLY`, `USE_CASE_CLEARED` | Quyền truy cập/lưu/xử lý/redistribution |
| `construct` | `DIRECT`, `PROXY`, `MIXED`, `UNRESOLVED` | Quan hệ giữa field và khái niệm kinh tế |

`RESEARCH_QUALIFIED` chỉ là kết luận cuối cho **một use case cụ thể** khi các trục bắt buộc đều đạt yêu cầu. Nó không có nghĩa đã chứng minh predictive edge, lợi nhuận hoặc khả năng triển khai production.

## 4. Kết quả kiểm chứng thực nghiệm

### 4.1. Tóm tắt 8/8 phép thử

| Nguồn/phạm vi thử | Kết quả thực nghiệm | Evidence vector rút gọn | Chặn research qualification |
|---|---|---|---|
| Binance Spot, BTCUSDT 1d, 12/2024 và 01/2025 | Hai ZIP và checksum đều khớp; source contract đổi ms → µs tại 01/01/2025 | `execution=LOCAL_REPRODUCED_WITH_MANIFEST; coverage=TWO_MONTH_SAMPLE; PIT=UNPROVEN` | Coverage rộng, delisting, revision/PIT và license theo use case |
| Binance Futures, BTCUSDT/BTCUSD dated, 01/2025 | Funding, mark, index, dated futures và metrics tải được; checksum đều khớp | `execution=LOCAL_REPRODUCED_WITH_MANIFEST; coverage=FIVE_FILE_SAMPLE; PIT=UNPROVEN` | Semantics/lifecycle và coverage đa asset; archive không phải vintage |
| Tardis.dev, Binance BTCUSDT trades, 01/12/2019 | 420.562 rows; schema microsecond hợp lệ; capture time không giảm | `execution=LOCAL_REPRODUCED_WITH_MANIFEST; coverage=ONE_DAY_SAMPLE; PIT=CAPTURE_TIME_ONLY` | Monotonicity không chứng minh completeness; license/incident coverage chưa audit |
| DeFiLlama Stablecoins | 470 stablecoin, 217 chain; response có daily date grid liên tục | `execution=LOCAL_REPRODUCED_WITH_MANIFEST; coverage=RESPONSE_DATE_GRID_ONLY; PIT=UNPROVEN` | Backfill/zero-padding/restatement và chain inception chưa audit |
| Coin Metrics Community, BTC `AdrActCnt`,`TxCnt` | API trả 10 rows; catalog xác nhận hai metric daily có community flag | `execution=LOCAL_REPRODUCED_WITH_MANIFEST; coverage=TWO_METRIC_SAMPLE; PIT=UNPROVEN` | Catalog size không phải entitlement size; methodology/revision/universe chưa khóa |
| FRED/ALFRED, GDP 2023Q3 | Hai public ALFRED CSV xác nhận revision 27.623,543 → 28.064,032 | `execution=LOCAL_REPRODUCED_WITH_MANIFEST; coverage=ONE_OBSERVATION_TWO_VINTAGES; PIT=DATE_LEVEL_VINTAGE` | Không đủ cho event study intraday; bias tùy use case ex ante |
| Wikimedia Pageviews, trang Bitcoin | `user` và `automated` khác lớn; redirect phải xử lý riêng | `execution=LOCAL_REPRODUCED_WITH_MANIFEST; coverage=TWO_WINDOWS_ONE_TITLE; construct=PROXY` | `user` chỉ là user-classified traffic, không phải human/investor attention |
| CFTC TFF Futures Only 2026 | File năm có 4.210 rows, 47 report dates; BTC-related có 217 rows/5 market names | `execution=LOCAL_REPRODUCED_WITH_MANIFEST; coverage=FILE_DATE_RANGE_VERIFIED; PIT=REPORT_DATE_ONLY` | Chưa có expected market × date × lifecycle grid hoặc actual release timestamp |

### 4.2. Binance Public Data — Spot

Hai archive được tải trực tiếp từ [Binance Data Collection](https://data.binance.vision/) và đối chiếu `.CHECKSUM`:

| File | Rows | Open time đầu tiên | Đơn vị | SHA-256 |
|---|---:|---:|---|---|
| `BTCUSDT-1d-2024-12.zip` | 31 | `1733011200000` | millisecond | `82ec90210f492694b9d01722f97f579108ee787968b8485b53d736ea735700da` |
| `BTCUSDT-1d-2025-01.zip` | 31 | `1735689600000000` | microsecond | `3a3eb1b723d944deb4dbef5ae361bbe39340a17fe987fe22e397ef03dca268d2` |

Kết quả khớp với [README chính thức của Binance public data](https://github.com/binance/binance-public-data/): Spot chuyển sang microsecond từ 01/01/2025, mỗi ZIP có checksum, và archive có thể được cập nhật khi phát hiện lỗi. Parser phải áp dụng source contract này như một invariant; không nên suy đơn vị chỉ từ 13 hay 16 chữ số khi mở rộng sang interface khác. Checksum chỉ chứng minh integrity của phiên bản tải ngày 01/12/2026; nó không chứng minh file giống phiên bản từng được thị trường nhìn thấy.

### 4.3. Binance Futures — không đánh đồng năm metric

Mẫu 01/2025 cho thấy từng metric có schema và đặc tính khác nhau:

| Metric/file | Rows | Quan sát chính |
|---|---:|---|
| BTCUSDT funding | 93 | `calc_time`, `funding_interval_hours`, `last_funding_rate`; 3 mốc/ngày trong mẫu |
| BTCUSDT mark-price 1d | 31 | OHLC mark price; volume bằng 0 theo semantics của archive |
| BTCUSDT index-price 1d | 31 | OHLC index price, khác mark price |
| BTCUSD_250328 dated-future 1d | 31 | Contract lifecycle riêng; volume/quote-volume theo COIN-M semantics |
| BTCUSDT metrics 01/01/2025 | 288 | Đủ 288 timestamp 5 phút, không duplicate/gap, nhưng **thứ tự dòng không tăng theo thời gian** |

Tất cả năm ZIP khớp checksum của publisher. Đây là sample execution có provenance, không đủ để tuyên bố derivatives nói chung có coverage sạch. Funding tương đối khả dụng; basis cần đồng bộ spot/futures và lifecycle; OI phụ thuộc unit/retention; liquidation vẫn chịu upstream censoring; options IV cần quote/strike history.

### 4.4. Tardis.dev

File mẫu public `binance/trades/2019/12/01/BTCUSDT.csv.gz` có:

- 6.669.039 bytes nén, SHA-256 `6a6a2bf2cb8a609f8f2ba4b264d6f3bb31dd3c8b39f93644a87f53e83202e258`;
- 420.562 rows với schema `exchange,symbol,timestamp,local_timestamp,id,side,price,amount`;
- khoảng thời gian local capture từ `1575158403820370` đến `1575244799991952` microseconds;
- không có lần giảm `local_timestamp` trong file.

[Tài liệu Tardis downloadable CSV](https://docs.tardis.dev/downloadable-csv-files/overview) nói rõ file ngày đầu mỗi tháng được tải miễn phí, dữ liệu chia theo `local_timestamp`, row order phản ánh capture order và nguồn là WebSocket feed. Việc `local_timestamp` không giảm chỉ là **ordering sanity check**, không phải completeness certificate: feed có thể mất message mà vẫn monotonic. Đây là lợi thế cho microstructure, nhưng không loại bỏ upstream censoring; nếu exchange chỉ phát một phần liquidation hoặc feed không lưu thông tin gốc, trả tiền không thể khôi phục phần chưa từng phát.

### 4.5. DeFiLlama Stablecoins

Các endpoint public được thử gồm `stablecoins`, `stablecoinchains`, `stablecoincharts/all` và `stablecoin/1`:

- 470 stablecoin và 217 chain trong response ngày 01/12/2026;
- `stablecoincharts/all` có date grid 3.290 ngày liên tục từ 29/11/2017 đến 01/12/2026;
- Tether/Ethereum cũng có 3.290 rows trong response, nhưng con số này không chứng minh từng ngày chứa observation kinh tế nguyên bản;
- schema phân biệt `totalCirculating` theo đơn vị peg và `totalCirculatingUSD` quy đổi USD; không được trộn hai khái niệm.

[Tài liệu API chính thức](https://api-docs.defillama.com/) xác nhận các stablecoin endpoint public. Daily continuity có thể xuất hiện do backfill, zero-padding, reconstruction hoặc restatement sau khi thêm chain/source; nó chỉ xác nhận response shape/date grid. Response hiện tại không cung cấp revision vintage hay availability timestamp lịch sử, vì vậy chuỗi chỉ **conditionally PIT usable**. Cần đối chiếu asset-chain inception và snapshot hoặc nguồn on-chain tái dựng nếu use case nhạy với backfill/phương pháp tổng hợp.

### 4.6. Coin Metrics Community

Request mẫu cho BTC từ 01–10/01/2015 trả đủ 10 daily observations cho `AdrActCnt` và `TxCnt`. Catalog hiện có 1.312 metric entries cho BTC, nhưng **catalog size không phải Community entitlement size**; phép thử chỉ xác nhận riêng hai metric này có frequency `1d` và community flag, với catalog coverage 03/01/2009–30/11/2026. [Định nghĩa chính thức](https://docs.coinmetrics.io/network-data/network-data-overview/addresses) cũng nêu active addresses là proxy cho users, không phải số người dùng thực.

API v4 và schema đã được kiểm chứng, nhưng chuỗi trả về là phiên bản phương pháp hiện tại. Sample execution có provenance không chứng minh từng observation có vintage/as-of; trục `PIT` vẫn là `UNPROVEN`.

### 4.7. FRED/ALFRED

Public ALFRED CSV cho GDP 2023Q3 trả:

| Vintage | GDP, tỷ USD annualized |
|---|---:|
| 26/10/2023 | 27.623,543 |
| 01/12/2026 | 28.064,032 |

Sai khác chứng minh series có revision. **Nếu use case mô phỏng quyết định ex ante tại vintage 26/10/2023 hoặc dùng release surprise, thay vintage khả dụng lúc đó bằng current revised value tạo information mismatch và có thể gây look-ahead/revision bias.** Với nghiên cứu mô tả dài hạn dùng latest-vintage data, revision không mặc nhiên là bias theo cùng nghĩa. [FRED real-time periods](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html) mô tả `realtime_start`/`realtime_end`; endpoint observations còn hỗ trợ output “initial release only” và vintage dates. [Official API yêu cầu key](https://fred.stlouisfed.org/docs/api/api_key.html); phép thử này dùng exact public `alfredgraph.csv` routes ghi trong manifest. Vintage theo **ngày** không cho biết phút/giây mà release trở nên khả dụng, nên nghiên cứu intraday quanh CPI/FOMC/NFP phải dùng timestamp công bố thực tế.

### 4.8. Wikimedia Pageviews

API trả daily `user` views của trang `Bitcoin` ngay từ 01/07/2015. Trong ba ngày 01–03/11/2026, `user` views lần lượt là 4.107, 5.206, 3.751 trong khi `automated` là 3.140, 6.587, 3.261. `user` chỉ có nghĩa **user-classified traffic** theo classifier hiện hành; nó không chứng minh human users và càng không trực tiếp đo investor attention.

MediaWiki Action API xác nhận `Bitcoin (cryptocurrency)` hiện redirect tới `Bitcoin`, nhưng Pageviews API tính theo title; request redirect trả zero/missing rows thay vì tự cộng vào target. [Wikimedia giải thích](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/concepts/page-views.html) rằng redirect không được tính cho trang đích và bot/automated là các category riêng. Vì thế asset-page mapping phải version hóa title, redirect và page move; `user` vẫn có rủi ro automated traffic bị phân loại sai.

### 4.9. CFTC Commitments of Traders

File `fut_fin_txt_2026.zip` tái tải lúc 08:46 UTC ngày 01/12/2026 có SHA-256 ghi trong manifest, 4.210 rows và 47 report dates từ 06/01 đến 24/11/2026. Có 217 BTC-related rows qua năm market names, gồm CME Bitcoin, CME Micro Bitcoin và các contract Coinbase liên quan. Đây chỉ là `FILE_DATE_RANGE_VERIFIED`: số date toàn file không chứng minh từng market có đủ expected dates trong lifecycle, và phép thử chỉ dùng **Futures Only**, không trộn Futures+Options Combined.

Điểm PIT quan trọng: file có `Report_Date_as_YYYY-MM-DD`, không có actual release timestamp. [CFTC release schedule](https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm) vẫn mô tả weekly Friday 3:30 p.m. ET và lịch 2026 theo tuần. Thông báo 27/10/2026 chỉ nói [kế hoạch chuyển sang semiweekly vào cuối năm 2026](https://www.cftc.gov/PressRoom/PressReleases/9316-26). Trạng thái đúng tại 01/12/2026 là:

`ANNOUNCED_NOT_YET_CONFIRMED_ACTIVE`

[Thông báo đặc biệt COT](https://www.cftc.gov/MarketReports/CommitmentsofTraders/HistoricalSpecialAnnouncements/index.htm) còn ghi nhận việc xử lý/công bố bị gián đoạn 01/10–12/11/2025 do lapse in appropriations. Vì vậy lịch dự kiến không được dùng thay actual availability timestamp.

## 5. Tokenomist: xác nhận tài liệu, chưa xác nhận endpoint

[Trang giá Tokenomist](https://tokenomist.ai/pricing) ngày 01/12/2026 hiển thị Pro $69/tháng, 1.000 API calls/tháng, Point in Time và phạm vi supply/unlock khác nhau. Trang cũng phân biệt internal use của Pro với commercial licensing qua Enterprise; vì vậy không gắn kết luận `No Commercial License` cho mọi gói.

Vector hiện tại là `execution=DOC_ONLY | docs=VERIFIED | coverage=NOT_TESTED | PIT=UNPROVEN | license=DOC_ONLY`. Trước khi dùng phải kiểm tra bằng response thật:

- endpoint nào thực sự hỗ trợ PIT và trường `asOf` mang nghĩa gì;
- độ sâu lịch sử của supply so với historical unlock events;
- cửa sổ ngày unlock, timezone và cách xử lý schedule revision;
- quota, quyền lưu trữ, derived data, attribution và commercial use của gói cụ thể.

## 6. Inventory metric-level ưu tiên

| Use case | Metric | Nguồn ứng viên | Trạng thái | Rủi ro quyết định |
|---|---|---|---|---|
| Daily spot controls | BTCUSDT OHLCV | Binance Spot | Local two-month sample | timestamp unit boundary; delisting/survivorship; archive revisions |
| Perp leverage state | funding rate | Binance Futures/Tardis | Local file sample | settlement semantics, caps, venue coverage |
| Futures carry | dated futures basis | Binance COIN-M + spot/index | Local one-contract sample | lifecycle, roll rule, đồng bộ timestamp |
| Open interest | `sum_open_interest(_value)` | Binance metrics/Tardis | Local one-day sample | units, unsorted rows, gaps/duplicates ngoài mẫu |
| Liquidation stress | liquidation feed | Tardis/vendor | Docs/sample tùy feed | upstream censoring; không thể suy total market liquidation |
| Stablecoin supply | chain/asset circulating | DeFiLlama/on-chain | Response date-grid sample | backfill, chain coverage, nominal vs USD units |
| Network activity | `AdrActCnt`, `TxCnt` | Coin Metrics/on-chain | Local two-metric sample | proxy validity, methodology revisions, chain semantics |
| Macro level | GDP/CPI/yields | FRED/ALFRED | One observation, two vintages | vintage date không phải intraday release timestamp |
| Public attention | Bitcoin pageviews | Wikimedia | Two windows, one title | redirects/page moves, bot classification, language coverage |
| Institutional positioning | CFTC TFF BTC | CFTC | File date range only | market-date grid chưa audit; report date ≠ release time |
| Token unlock schedule | unlock/as-of | Tokenomist + chain/governance/Git | Docs only | endpoint entitlement, revision history, licensing |

## 7. Quy tắc PIT và checksum

1. `observation_time` hoặc `report_date` không được coi là `available_time`.
2. `scheduled_release_time` không thay thế `actual_release_time`.
3. Checksum xác nhận integrity của object đã tải; nó không chứng minh object không từng bị thay thế.
4. Với nguồn không có native vintage, snapshot tự thu thập chỉ tạo PIT **từ ngày bắt đầu snapshot**, không sửa được lịch sử trước đó.
5. Backfill, reorg, methodology change và symbol/page identity phải là first-class metadata.
6. `RESEARCH_QUALIFIED` chỉ được gắn kèm use case; không có nhãn chung cho toàn vendor.

## 8. Trạng thái nghiên cứu sau vòng kiểm chứng

| Hạng mục | Trạng thái 01/12/2026 |
|---|---|
| Phân loại yếu tố ảnh hưởng giá | Có khung 11 nhóm; giữ nguyên |
| Danh mục nguồn free/trial/paid | Có bản inventory ban đầu |
| Kiểm chứng tài liệu nguồn | Một phần; Binance/Tardis/DeFiLlama/Coin Metrics/FRED/Wikimedia/CFTC/Tokenomist đã kiểm tra |
| Kiểm chứng dữ liệu thật | 8/8 phép thử nhỏ đã tái chạy local; có manifest, chưa có independent reproduction |
| Coverage theo universe nghiên cứu | Chưa hoàn thành; CFTC mới file-date-range verified |
| PIT toàn bộ phạm vi | Chưa xác nhận |
| Licensing theo use case | Chưa hoàn thành |
| Lựa chọn/loại bỏ yếu tố | Chưa thực hiện |
| Giá trị dự báo và giá trị kinh tế | Chưa kiểm định |
| Xây platform v2 | Chưa đủ cơ sở |

## 9. Bước tiếp theo có giá trị cao nhất

Không mở rộng ngay sang hàng chục vendor. Chọn trước 2–3 use case nghiên cứu cụ thể, khai báo asset, horizon và thời kỳ; sau đó nâng đúng các trục evidence cần dùng:

1. audit full object grid, gap, duplicate, delisting và contract lifecycle;
2. chốt semantics/unit và mapping observation/report/availability time;
3. đối chiếu revision/vintage hoặc thiết kế giới hạn nghiên cứu trung thực;
4. ghi nhận điều khoản license và tổng economic cost;
5. chỉ sau đó mới quyết định factor nào đủ điều kiện bước vào empirical study.

Mục tiêu vẫn là hiểu thông tin nào thực sự thu thập được, chất lượng và giới hạn của nó; chưa phải xây một hệ thống thu thập toàn bộ dữ liệu.
