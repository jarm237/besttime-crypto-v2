# Phản biện độc lập: *Cryptocurrency Factor Data Source Inventory & Feasibility Assessment* — 01/12/2026

## Kết luận điều hành

Bản cập nhật ngày 01/12/2026 tiến bộ rõ rệt so với bản 24/11 và vòng phản biện 25/11 ở ba điểm: nó đã bỏ nhãn “Zero-Cost Stack” như một kết luận tổng quát, chuyển đơn vị đánh giá xuống mức **metric × source × universe × thời gian × độ phân giải × use case**, và lần đầu báo cáo tám kiểm tra dữ liệu thực tế thay vì chỉ dựa vào tài liệu nhà cung cấp. Chính báo cáo cũng giữ giới hạn đúng: chưa chọn factor, chưa kiểm định predictive edge và chưa thiết kế platform. fileciteturn0file0

Tuy vậy, **tôi không thể độc lập tái tạo 8/8 sample tests từ binary/raw responses trong phiên này**. Tôi đã thử tải trực tiếp một file checksum của Binance bằng môi trường thực thi, nhưng DNS không phân giải được `data.binance.vision`; các công cụ web hiện cho phép đối chiếu tài liệu và một số nội dung công khai, nhưng không cho tôi tải/parse lại toàn bộ ZIP/gzip/JSON được báo cáo. Vì vậy, các con số như SHA-256, row count, thứ tự dòng Tardis, 470 stablecoin, 4.210 dòng CFTC... phải được phân loại là **`REPORTED_SAMPLE_VERIFIED`**, chứ chưa phải **`INDEPENDENTLY_REPRODUCED`** trong lần audit này.

Điểm quan trọng hơn: một số claim quan trọng của bản 01/12 được tài liệu chính thức hỗ trợ mạnh, nhưng hai kết luận đang hơi vượt bằng chứng. Thứ nhất, nhãn `COVERAGE_VERIFIED` cho CFTC TFF 2026 quá mạnh nếu “coverage” chỉ có nghĩa là file năm chứa 47 report dates; nó chưa chứng minh completeness của từng market hay expected market-date grid. Thứ hai, câu “dùng current FRED series sẽ tạo look-ahead/revision bias” đúng cho một **use case cần thông tin ex-ante**, nhưng không đúng như một mệnh đề phổ quát cho mọi nghiên cứu sử dụng GDP. ALFRED chứng minh có revision; nó không chứng minh mọi nghiên cứu dùng revised data đều sai. citeturn961738search6turn770547search5

Nhìn tổng thể, bản mới xứng đáng được xem là **một inventory/audit tốt hơn rõ rệt**, nhưng bằng chứng hiện tại chỉ đủ để nói rằng tác giả đã báo cáo tám sample tests hợp lý và nhiều chi tiết của chúng phù hợp với tài liệu chính thức. Nó **chưa đủ để chứng nhận độc lập 8/8**, chưa đủ để nói đã khảo sát thực nghiệm đủ 11 nhóm yếu tố, và tuyệt đối chưa có ý nghĩa gì về predictive edge.

## Đối chiếu độc lập từng sample test

Bảng dưới tách bốn lớp: claim trong báo cáo, phần tôi xác minh độc lập được, mức evidence nên gắn, và rủi ro còn lại.

| Test | Claim được báo cáo | Kiểm chứng độc lập | Mức evidence hợp lý hiện tại | Sai lệch / rủi ro chính | Hành động tối thiểu |
|---|---|---|---|---|---|
| Binance Spot BTCUSDT 1d | 31 rows cho 12/2024 và 01/2025; ms → µs; hai SHA-256 khớp publisher | **Source-supported, hash/rows NOT_INDEPENDENTLY_REPRODUCED.** README chính thức xác nhận Spot từ 01/01/2025 chuyển sang microseconds, file có `.CHECKSUM`, archive có thể bị thay thế khi sửa lỗi. citeturn989192search0turn989192search1 | `REPORTED_SAMPLE_VERIFIED`; semantics `DOC_VERIFIED` | Checksum chỉ chứng minh bytes khớp object publisher tại lúc lấy; không chứng minh historical PIT. Archive có cơ chế update. | Giữ URL đầy đủ, retrieval UTC, publisher checksum text và parser output cho hai tháng. |
| Binance Futures | Funding 93 rows, mark/index 31, dated future 31, metrics 288 unsorted | **Partially source-supported; sample numbers NOT_INDEPENDENTLY_REPRODUCED.** Binance docs xác nhận các họ dữ liệu Futures có schema riêng và COIN-M volume semantics khác USD-M. citeturn989192search1 | `REPORTED_SAMPLE_VERIFIED` | Không có raw URL/request log trong báo cáo; lifecycle contract, units, timestamp meaning và expected grid chưa được chứng minh bằng row count. | Manifest 5 file gồm path, hash, retrieval UTC, header/schema và invariant checks. |
| Tardis BTCUSDT 01/12/2019 | 6,669,039 bytes; 420,562 rows; local timestamp monotonic | **Docs verified; file stats NOT_INDEPENDENTLY_REPRODUCED.** Tardis xác nhận ngày đầu tháng miễn phí, chia file theo `local_timestamp`, row order là capture order. citeturn989192search11turn989192search13 | `REPORTED_SAMPLE_VERIFIED` | Monotonic `local_timestamp` chỉ chứng minh ordering của capture, không chứng minh exchange completeness. `timestamp` và `local_timestamp` có nghĩa khác nhau. | Lưu raw header + 20 dòng đầu/cuối + count/gap checks; không dùng monotonicity như completeness test. |
| DeFiLlama Stablecoins | 470 assets, 217 chains, 3.290 daily rows 29/11/2017–01/12/2026 | **Endpoint existence DOC_VERIFIED; counts NOT independently reproduced.** Tài liệu hiện có public stablecoin endpoints. citeturn989192search14 Khoảng ngày 29/11/2017–01/12/2026 inclusive đúng là **3.290 ngày**, nên arithmetic của báo cáo nhất quán. | `REPORTED_SAMPLE_VERIFIED` | Daily continuity không chứng minh underlying chain completeness. Có thể zero-pad/backfill; current day có thể chưa hoàn tất. Nominal units và USD phải tách riêng. | Lưu exact endpoint + query + retrieval time + một vài inception dates đối chiếu lịch sử chain/token. |
| Coin Metrics BTC | 10 rows 01–10/01/2015; catalog 1.312 entries; coverage 2009–2026 | **Metric semantics source-supported; counts/coverage sample not independently reproduced.** Coin Metrics xác nhận Community Data tồn tại và `AdrActCnt` là proxy cho network users, không phải số người dùng trực tiếp. citeturn961738search0turn961738search2 | `REPORTED_SAMPLE_VERIFIED` | “1.312 catalog entries” không đồng nghĩa 1.312 metric miễn phí. Current catalog/methodology không phải historical vintage. | Lưu catalog response được lọc cho đúng asset/metric/frequency/community flag. |
| FRED/ALFRED GDP | GDP 2023Q3 = 27,623.543 tại vintage 26/10/2023, hiện 28,064.032 | **Partially independently supported.** Current FRED table xác nhận GDP là nominal SAAR, quarterly, và current 2023Q3 = 28,064.032. ALFRED docs xác nhận `realtime_start/end` và vintage semantics. citeturn770547search5turn961738search6 Giá trị 27,623.543 historical vintage chưa được tôi tái-fetch trong phiên này. | Current value `INDEPENDENTLY_SUPPORTED`; historical pair `REPORTED_SAMPLE_VERIFIED` | Revision có thật, nhưng không suy ra mọi use case dùng current GDP đều biased. Official web API cần API key; downloadable public pages là chuyện khác. citeturn770547search6turn770547search7 | Lưu exact ALFRED URL/download và observation/vintage fields; ghi rõ nghiên cứu nào cần first-release value. |
| Wikimedia Bitcoin | `user` 4107, 5206, 3751 vs `automated` 3140, 6587, 3261 | **Semantics DOC_VERIFIED; counts NOT independently reproduced.** Wikimedia xác nhận `user`, `automated`, `spider` là classification khác nhau và redirects không tự cộng vào target page. citeturn961738search9 | `REPORTED_SAMPLE_VERIFIED` | `user` không đồng nghĩa “human investor”; chỉ là traffic không bị classification vào automated/spider theo hệ thống hiện tại. Redirect zero và missing cần phân biệt. | Lưu exact project/access/agent/granularity/title params và response sample. |
| CFTC TFF 2026 | 4.210 rows, 47 report dates 06/01–24/11, 217 BTC-related rows/5 names | **Strongly source-supported but row counts not independently reproduced.** CFTC xác nhận annual TFF files tồn tại, current Futures Only report có positions as of 24/11/2026, và release schedule 2026 vẫn weekly 3:30 p.m. ET. citeturn770547search9turn770547search10turn961738search7 | `REPORTED_FILE_COVERAGE_VERIFIED`, **không nên gọi chung `COVERAGE_VERIFIED`** | 47 report dates không chứng minh completeness từng market. Annual file có report date, không actual release timestamp. Cần tách Futures Only và Futures+Options để tránh double counting. citeturn770547search8 | Expected grid theo market × report type × lifecycle; log actual release timestamp riêng khi cần PIT. |

Điểm đáng ghi nhận là nhiều con số trong báo cáo **không có dấu hiệu tự mâu thuẫn**. Ví dụ, 3.290 ngày của DeFiLlama đúng về mặt lịch; CFTC website hiện thực sự hiển thị report “positions as of November 24, 2026”; và Binance thực sự chuyển Spot timestamps sang microseconds từ 01/01/2025. citeturn989192search1turn770547search10 Nhưng tính nhất quán không thay thế reproduction.

## Những claim mới cần chỉnh mức độ chắc chắn

### Binance: sample tốt, nhưng checksum không nâng PIT

Phần Binance là một trong những phần mạnh nhất của báo cáo. Tài liệu chính thức ghi rõ từng ZIP đi kèm `.CHECKSUM`, đồng thời cũng nói archived files có thể được cập nhật về sau để sửa vấn đề mới phát hiện. citeturn989192search0turn989192search2 Điều này hoàn toàn ủng hộ câu “checksum xác nhận integrity của object đã tải, không chứng minh historical immutability”.

Một điểm nên bổ sung là **parser boundary 2025 phải được test như một invariant**, không chỉ quan sát độ dài timestamp. Binance có tài liệu chính thức rằng Spot archive sau 01/01/2025 dùng microseconds, trong khi Spot API nói chung có các semantics timestamp khác tùy interface/configuration. citeturn989192search1turn989192search10 Vì vậy code nên dựa vào data-source contract cụ thể, không suy đơn vị chỉ bằng “13 chữ số hay 16 chữ số” nếu mở rộng sang nguồn khác.

Đối với Futures, việc 288 rows trong một ngày 5 phút là đúng về arithmetic, nhưng “288 không gap/duplicate” chỉ chứng minh file mẫu đó có expected time buckets nếu timestamps thực sự bao phủ đúng 24 giờ. Nó không chứng minh archive `metrics` nói chung có coverage sạch, cũng không xác nhận meaning của OI units hay contract lifecycle.

### Tardis: `local_timestamp` là capture time, không phải completeness certificate

Báo cáo đã sửa đúng một lỗi phổ biến: Tardis nêu rõ row order phản ánh capture order và daily files được phân theo `local_timestamp`, tức thời điểm message đến hệ thống Tardis. citeturn989192search11turn989192search15 Đây không phải exchange event timestamp.

Vì vậy, claim “không có lần giảm local timestamp” là một **sanity check về ordering**, không phải evidence về completeness. Một feed có thể mất 10% messages mà vẫn monotonic hoàn hảo. Cũng cần tránh suy rằng vendor tick history “khôi phục” sự kiện mà upstream exchange chưa từng phát; tài liệu Tardis mô tả nguồn là real-time exchange feeds, nên upstream censoring vẫn là giới hạn về mặt logic. citeturn989192search16

### DeFiLlama: 3.290 ngày liên tục không chứng minh 3.290 ngày dữ liệu kinh tế hoàn chỉnh

Khoảng 29/11/2017 đến 01/12/2026 inclusive đúng bằng 3.290 ngày. Nhưng đây chỉ xác nhận số lượng lịch, không xác nhận lịch sử stablecoin đó thực sự có observation nguyên bản mỗi ngày từ đầu đến cuối.

Có ít nhất bốn cách một aggregate series có thể vẫn “continuous”: backfill, zero-padding, phương pháp reconstruction, hoặc restatement sau khi thêm chain/source mới. Báo cáo đã nhận ra vấn đề vintage, nhưng nhãn `SAMPLE_VERIFIED` nên ghi rõ đây là **response-shape/sample verification**, không phải historical completeness.

Đặc biệt, Tether/Ethereum có 3.290 rows không có nghĩa USDT Ethereum-native supply đã có cùng semantics từ ngày đầu của global series. Muốn dùng claim đó như coverage evidence phải đối chiếu chronology của asset-chain inception và xem các giá trị trước inception là absent, zero hay reconstructed.

### Coin Metrics: catalog size không phải entitlement size

Coin Metrics chính thức xác nhận có Community Data miễn phí, và tài liệu của họ minh họa API có thể dùng không cần key cho một số community metrics. citeturn961738search0turn961738search4 Nhưng catalog là một inventory khả năng của hệ thống; số lượng catalog entries không thể được diễn giải là “1.312 metric miễn phí cho BTC”.

Ngoài ra, `AdrActCnt` được Coin Metrics gọi là **proxy for users**, một wording quan trọng hơn nhiều so với việc API trả đủ 10 rows. citeturn961738search2 Construct validity vẫn độc lập với data availability.

### ALFRED: revision evidence mạnh, kết luận về bias cần có điều kiện

Current FRED xác nhận series `GDP` là GDP danh nghĩa, đơn vị billions of dollars, seasonally adjusted annual rate, quarterly; current 2023Q3 là 28,064.032. citeturn770547search5 ALFRED/FRED real-time-period documentation cũng xác nhận dữ liệu có thể được truy xuất theo thông tin đã biết ở một historical real-time period. citeturn961738search6

Điều cần chỉnh là câu:

> “Sai khác trực tiếp chứng minh dùng current FRED series sẽ tạo look-ahead/revision bias.”

Phiên bản chính xác hơn là: **nếu nghiên cứu mô phỏng quyết định ex ante tại thời điểm 26/10/2023 hoặc dùng GDP surprise tại release, sử dụng current revised GDP thay cho vintage khả dụng lúc đó sẽ tạo information mismatch và có thể gây look-ahead/revision bias.** Nếu nghiên cứu chỉ mô tả quan hệ dài hạn dùng latest-vintage macro data, revision không nhất thiết là “bias” theo cùng nghĩa.

Ngoài ra, official FRED API yêu cầu API key. Tài liệu endpoint và API-key docs đều ghi rõ điều đó. citeturn770547search6turn770547search7 Nếu sample dùng public ALFRED CSV không key, báo cáo nên ghi exact download route thay vì gọi chung “API”.

### Wikimedia: `user` không phải “human attention”

Wikimedia giải thích rằng traffic tự nhận diện bot được phân loại `spider`, traffic tự động phát hiện bằng heuristics được phân loại `automated`, và redirects không tính vào target page. citeturn961738search9 Vì vậy việc so `user` và `automated` là kiểm tra tốt.

Nhưng `user` chỉ nên được gọi là **user-classified traffic**, không phải “human users” và càng không phải “investor attention” trực tiếp. Đây vẫn là proxy có classification error, language coverage và identity mapping risk.

### CFTC: `COVERAGE_VERIFIED` nên hạ xuống phạm vi file

Đây là chỗ tôi phản biện mạnh nhất về evidence label.

CFTC xác nhận annual compressed TFF Futures Only file có từ 2009 và file 2026 hiện có sẵn. citeturn770547search9 CFTC cũng xác nhận report thường được phát hành lúc 3:30 p.m. ET, theo dữ liệu của Tuesday trước đó, và schedule 2026 hiện vẫn theo weekly cadence. citeturn961738search7turn961738search10

Nhưng 47 report dates trong annual file chỉ có thể chứng minh **date coverage của file ở cấp file**. Nó không trả lời:

- Mỗi market name có đủ tất cả expected dates trong lifecycle của nó hay không.
- Có market được thêm/xóa giữa năm không.
- Futures Only và Futures+Options Combined có bị trộn không.
- Một report date bị thiếu ở một market nhưng vẫn tồn tại ở các market khác hay không.
- File annual có từng được chỉnh sửa sau release hay không.

Do đó nhãn tốt hơn là `FILE_DATE_RANGE_VERIFIED` hoặc `REPORTED_FILE_COVERAGE_VERIFIED`; `COVERAGE_VERIFIED` nên dành cho một declared grid, chẳng hạn “CME Bitcoin Futures Only × 2026 expected report dates”.

Về semiweekly, báo cáo hiện đúng: ngày 27/10/2026 CFTC mới công bố **plan** chuyển từ weekly sang twice weekly “by the end of 2026”, với Monday data → Wednesday và Wednesday data → Friday. citeturn961738search8 Trong khi release schedule hiện tại vẫn là weekly. citeturn961738search7 Vì vậy `ANNOUNCED_NOT_YET_CONFIRMED_ACTIVE` là trạng thái phù hợp tại ngày 01/12/2026.

### Tokenomist: bản 01/12 đã sửa đúng claim cũ, nhưng entitlement vẫn chưa sample-verified

Đây là một thay đổi quan trọng so với báo cáo cũ. Trang pricing hiện thực sự hiển thị **Pro $69/month**, 1.000 API calls/month, historical/future unlock event windows một năm và “Point in Time”. citeturn770547search0turn770547search1 Trang cũng ghi giới hạn license khác nhau, gồm personal/internal use và commercial licensing qua Enterprise tùy gói/context. citeturn770547search1turn770547search2

Điều này bác bỏ claim cũ rằng phải mặc định lên Standard API ~$250/tháng mới có PIT. Nhưng vẫn không đủ để nói Tokenomist giải quyết vấn đề F5 trước đó. “Point in Time” trong pricing chưa tự chứng minh:

- endpoint nào được Pro phép gọi,
- `asOf` semantics là token-version snapshot hay event-window filter,
- lịch sử schedule revision sâu bao nhiêu,
- timezone/precision của từng revision,
- dữ liệu có đủ cho một universe nghiên cứu cụ thể hay không.

Vì thế `DOC_VERIFIED` là đúng; bất kỳ claim nào cao hơn cần một API response thật.

## Evidence model của báo cáo vẫn nên sửa

Thang 0→4 hiện tại hữu ích cho giao tiếp, nhưng nó tạo cảm giác các chiều evidence là tuyến tính, trong khi thực tế **license, PIT, coverage, construct validity và sample execution là các trục độc lập**.

Ví dụ:

- Một dataset có thể `SAMPLE_VERIFIED=yes`, `PIT=no`, `LICENSE=yes`, `COVERAGE=partial`.
- Một official regulatory dataset có thể `PIT=strong`, `SAMPLE_VERIFIED=no` trong môi trường hiện tại.
- Một paid vendor có thể `COVERAGE=excellent`, nhưng `REDISTRIBUTION=no`.
- Một metric có thể data quality tuyệt vời nhưng construct validity yếu.

Không nên hạ evidence chỉ vì tôi không thể tải binary hôm nay; đó là giới hạn của audit environment, không phải evidence rằng tác giả không chạy test. Nhưng cũng không nên chuyển claim của tác giả thành “independently verified”.

Tôi đề xuất ghi evidence dưới dạng vector ngắn thay vì một số duy nhất, ví dụ:

`execution=REPORTED_SAMPLE_VERIFIED | docs=VERIFIED | coverage=PARTIAL | PIT=UNPROVEN | license=DOC_ONLY`

Cách này đặc biệt phù hợp với mục tiêu của báo cáo và tránh việc Level 3 vô tình trông “tốt hơn toàn diện” Level 2.

## So sánh với bản 24/11 và phản biện 25/11

Bản gốc 24/11 có giá trị như một **source inventory rộng**, nhưng nó trộn lẫn public web visibility, free APIs, trial data và historical research-grade access. Nó còn có một số claim hiện đã được sửa hoặc thu hẹp: DeFiLlama Unlocks/Hacks không nên coi như public free structured API; Deribit public trades không đồng nghĩa full historical IV surface; `DTWEXBGS` không phải ICE DXY; 13F không phải flow; FinBERT/CryptoBERT không phải data source; Google Trends scaling không “luôn” tạo look-ahead; và “zero-cost” không phản ánh chi phí PIT, revision, storage hay engineering. fileciteturn0file1

Phản biện 25/11 đã sửa đúng hướng bằng cách nhấn mạnh entitlement, construct mismatch, upstream censoring, schedule drift và PIT. Nó cũng chỉ ra vấn đề lớn của token unlock: historical PIT không thể được suy từ current schedule hoặc smart-contract state, và paid vendors không tự động chữa dữ liệu upstream chưa từng tồn tại. fileciteturn0file2

Bản 01/12 cải thiện thêm ở chỗ **đã có sample execution claims cụ thể** và không còn đánh giá nguyên nhóm dữ liệu bằng một nhãn duy nhất. fileciteturn0file0 Nhưng phạm vi thực nghiệm thực tế hiện vẫn chỉ bao phủ khoảng 11 metric/use-case candidate, không phải 11 nhóm theo nghĩa đầy đủ.

Những mảng vẫn **chưa sample-tested** trong báo cáo gồm historical cross-section có delisted assets, L2/order-book cancellations, options quote surface, actual liquidation completeness, ETF flow provenance, macro consensus forecasts, news/GDELT event timestamps, regulation/hacks event databases, và historical tokenomics PIT. Vì vậy câu “8/8 tests hoàn thành” là đúng cho checklist tám test; nó không được đọc thành “11 nhóm yếu tố đã được kiểm chứng thực nghiệm”.

## Rủi ro còn lại và mức kết luận được phép

Bản 01/12 đã giảm đáng kể rủi ro “source hallucination”, nhưng vẫn còn bốn lớp rủi ro có thể làm một dataset trông sạch mà không research-usable.

Thứ nhất là **reproducibility provenance**. Báo cáo hiện thiếu một package tối thiểu để người khác xác nhận 8 tests: exact raw URL hoặc request parameters, HTTP status, retrieval UTC, parser version/code, publisher checksum text, local hash, row-count/schema checks và license snapshot. Không cần upload toàn bộ dữ liệu có bản quyền; một manifest + script + logs ngắn là đủ để audit hầu hết test.

Thứ hai là **coverage definition**. “Có đủ rows” khác với “đủ expected observations”, và “đủ dates” khác với “đủ universe”. Coverage phải được định nghĩa trước theo grid cụ thể: asset × venue × contract lifecycle × expected timestamps hoặc market × report-date.

Thứ ba là **PIT semantics**. `observation_time`, `event_time`, `report_date`, `capture_time`, `release_time` và `available_time` vẫn cần được giữ riêng. Đây không phải data-engineering embellishment; nó là điều kiện tối thiểu để tránh dùng thông tin trước khi thông tin đó tồn tại.

Thứ tư là **construct validity**. Pageviews, active addresses, funding, OI, stablecoin supply và COT positions đều có thể được tải hoàn hảo nhưng vẫn là proxy, không phải nguyên nhân kinh tế trực tiếp. Việc source feasibility được nâng lên không làm tăng evidence về predictive power.

Vì vậy, kết luận hợp lý nhất tại 01/12/2026 là:

**Khung 11 nhóm được giữ lại và bản inventory đã chuyển từ phần lớn `DOC_VERIFIED` sang một số `REPORTED_SAMPLE_VERIFIED` có cơ sở tốt. Binance timestamp semantics, Tardis capture-order semantics, FRED/ALFRED revision model, Wikimedia agent/redirect semantics, CFTC weekly schedule và Tokenomist pricing hiện đều được nguồn chính thức hỗ trợ.** citeturn989192search1turn989192search11turn961738search6turn961738search9turn961738search7turn770547search0

**Nhưng tôi không xác nhận độc lập được các file hash/row counts của 8/8 tests trong phiên này; CFTC chỉ nên được xem là file-level coverage, không universe-level coverage; và nhiều nhóm quan trọng vẫn chưa có sample test.** Vì vậy chưa nguồn nào nên được coi là `RESEARCH_QUALIFIED`, đúng như chính báo cáo kết luận. fileciteturn0file0

Artifact tối thiểu cần thêm để khóa vòng audit này không phải một collector mới, mà chỉ là **một reproducibility manifest cho tám test hiện có**: exact URL/request, retrieval UTC, HTTP status, file size/hash nếu có, parser command/version, schema/count invariant và một dòng license/source citation. Nếu artifact đó khớp các claim hiện tại, phần “8/8 sample tests” có thể được nâng từ **reported** sang **independently auditable** mà không mở rộng phạm vi nghiên cứu, không mua dữ liệu và không chuyển sang mô hình hay chiến lược.