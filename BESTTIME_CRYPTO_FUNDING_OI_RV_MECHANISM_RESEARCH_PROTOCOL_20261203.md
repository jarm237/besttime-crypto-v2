---
title: "Besttime-Crypto v2 — Funding/OI → Future Realized Variance: Mechanism Research Protocol"
date: "2026-12-03"
status: "LITERATURE_ONLY — NOT_A_NEW_G0 — NO_MODEL_EXECUTION"
linked_research: "G0_v2.1a_CLOSED / NO_CANDIDATE_FOR_T1"
provenance: "Synthesis of user-provided mechanism analysis, v2.1a archive and explicitly identified external public sources"
revision: "v1.1 — clarification for Evidence Matrix; does not modify G0/G2"
---

# Funding / Open Interest → Future Realized Variance
## Mechanism Research Protocol — literature-only

### 0. Mục đích và ranh giới

**Câu hỏi:** Tín hiệu dự báo variance từ funding/OI phản ánh (i) fragility và forced deleveraging, (ii) kỳ vọng rủi ro đã có trước, (iii) thanh khoản và arbitrage, (iv) biến bị bỏ sót trong baseline volatility, hay (v) vấn đề đo lường/PIT?

**Dữ kiện lịch sử cần giải thích, không được promote:** G0 v2.1a, BTCUSDT Binance Spot/USDⓈ-M, WF 2024–2025 quasi-OOS: `B0+D0` cải thiện QLIKE khoảng **2,17% (RV 1d, C4)** và **2,32% (RV 3d, C5)**; chưa có confirmatory G4, không có candidate T1, chưa đánh giá kinh tế. Điểm này chỉ tạo *động lực đặt câu hỏi*, không cung cấp bằng chứng nhân quả.

**Phạm vi:** đọc và đối chiếu full text, exchange specifications, phương pháp, đo lường và kết quả công bố. **Không** chạy backtest/inference/feature search; **không** dùng lại WF 2024–2025 để xác nhận giả thuyết mới; **không** đổi C1–C6, sửa G0, hoặc mở G4/LIVE.

### 1. Những điểm cần hiệu chỉnh trước khi diễn giải cơ chế

**1A — Funding không có công thức bất biến trên toàn lịch sử.** Một dạng lịch sử đơn giản là `F = P̄ + clamp(I − P̄, −c, +c)`, với `P̄` là premium index bình quân trong *funding interval*. **Từ 2025-09-18 08:01 UTC**, thông báo Binance thay công thức thành dạng `[P̄ + clamp(I − P̄, −c, +c)] / (8/N)` với `N` là số giờ trong funding interval, và lãi suất chuẩn mặc định `I=0.01%` trong công thức mới (có ngoại lệ theo hợp đồng). Funding interval và cap/floor có thể thay đổi. Vì vậy không nên viết chung rằng mọi thời kỳ đều TWAP 8h hoặc funding mặc định luôn 0.01%/8h. Cần lưu `venue × symbol × effective date × settlement interval × formula version`. [Binance Announcement, 2025-09-16](https://www.binance.com/en-TR/support/announcement/detail/c00588a7e8504b3eb28d02a2da00530b).

**1A.1 — Phạm vi thực sự của phép chia `8/N`.** Nếu `BTCUSDT` có `N = 8h`, thừa số `1 / (8/N) = 1`: chỉ riêng phép chia này **không** đổi funding rate, miễn `P̄`, interest `I`, damper `c`, cap/floor và phương pháp đo không đổi. Với hợp đồng `N = 4h` hoặc `1h`, phải phân biệt **funding rate mỗi kỳ**, tỷ lệ trên cùng đơn vị thời gian và các quy tắc interest/caps. Không suy rằng BTCUSDT đã đổi giá trị funding vì mốc 2025-09-18; cần lịch sử hợp đồng và thông báo riêng. `0.05%` trong hàm `clamp(I-P̄)` là **damper band**, không phải funding cap/floor của hợp đồng. API `GET /fapi/v1/fundingInfo` mô tả **các điều chỉnh hiện được truy vấn**, không phải chứng cứ lịch sử snapshot đầy đủ. Nguồn: [Binance formula announcement](https://www.binance.com/en-TR/support/announcement/detail/c00588a7e8504b3eb28d02a2da00530b), [Funding FAQ](https://www.binance.com/en-NZ/support/faq/detail/360033525031), [USDⓈ-M REST API](https://developers.binance.info/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data).

**1B — Funding, impact premium, snapshot basis không đồng nhất.** Premium index có thể dựa trên **impact bid/ask** và spot index đa nguồn; basis trong v2.1a là `ln(perp_close / Binance_spot_close)`. Không gọi funding là phép trung bình chính xác của v2.1a basis hoặc khẳng định residual funding có nội dung riêng trước khi dựng đúng `P̄` và phiên bản quy tắc. [Binance Funding FAQ](https://www.binance.com/en/support/faq/detail/360033525031).

**1C — Baseline B0 cần mô tả đúng.** Tóm tắt phê duyệt v2.1a mô tả `B0 = causal HAR-RV + leverage term`; bản lưu trữ mới gọi ngắn là HAR-RV benchmark. Chỉ được khẳng định B0 “bỏ sót leverage” nếu kiểm tra source code thấy đúng; giả thuyết H4 nên hỏi *còn thiếu loại asymmetry, semivariance, jump hay measurement component nào*, không giả định baseline hoàn toàn không có leverage controls.

**1D — Quy tắc phân biệt:** tương quan dự báo, Granger-predictive content, hiệu ứng cấu trúc nhân quả và lợi ích kinh tế là **bốn cấp độ khác nhau**. Việc một proxy làm loss giảm không xác định được kênh cơ chế.

### 2. Ma trận giả thuyết cạnh tranh

| Mã | Cơ chế | Quan sát sẽ *phù hợp hơn* (không đủ để chứng minh) | Quan sát làm giả thuyết yếu đi | Confounders / điều kiện |
|---|---|---|---|---|
| **H1** | Leverage fragility / liquidations | Derivatives stress trước **jump/tail events**; tương tác rõ với ngoại sinh shock, cường độ liquidations và collateral stress; không nhất thiết tăng phương sai diffusive mỗi ngày | Hiệu ứng biến mất khi kiểm soát IV và không liên hệ jump/liquidation stress; OI chủ yếu là hedged/cash-and-carry | OI tổng không đo leverage distribution, forced liquidations có thể là *hậu quả* của shock |
| **H2** | Risk expectation / common information | Funding/OI phản ánh **IV/DVOL và kỳ vọng sự kiện** cùng horizon; incremental content suy giảm đáng kể sau khi kiểm soát IV tại t | Tín hiệu còn mạnh sau IV và gắn với shock amplification ngoài dự báo rủi ro có sẵn | IV chứa risk premium, khác realized expectation; options và perp cùng phản ứng tin tức |
| **H3** | Liquidity / arbitrage / funding cash-flow | Hiệu ứng quanh funding boundaries, spread, depth, impact premium, spot/perp order flow; không đòi liquidation spike | Không liên hệ lịch funding, spreads hoặc các biến liquidity độc lập | Boundary trùng chu kỳ giao dịch và sự kiện; không thể loại H1 chỉ dựa giờ thanh toán |
| **H4** | Baseline misspecification / omitted state | Incremental funding/OI mờ đi khi đối chiếu **strong price-only baseline** có leverage, semivariance, jumps, range/volume hoặc realized quarticity | Giá trị bổ sung vẫn ổn định qua nhiều strong baselines ngoài mẫu độc lập | Không được thực thi lại trên WF 2024–2025 như kiểm chứng confirmatory |
| **H5** | Measurement / vintage / alignment artifact | Tín hiệu nhạy với availability lag, archive revision, data source, interval semantics hoặc loss outliers | Bền vững dưới bản native-PIT, nhiều nguồn và kiểm tra không phụ thuộc vintage | Funding settlement/availability và OI archive PIT phải đánh giá riêng |

**Cảnh báo nhận dạng:** IV hấp thụ một hiệu ứng **không** chứng minh H2 là nguyên nhân; funding có hiệu ứng gần funding settlement **không** bác bỏ H1; jump concentration **không** chứng minh liquidation amplification. Những dấu hiệu này chỉ dùng để so sánh tính nhất quán giữa các giải thích.

### 3. Trục A — Cơ chế microstructure của funding

Mỗi nghiên cứu phải trả lời:

1. Đề cập **funding realized**, funding dự kiến tại t, interest rate, hay premium index được quan sát theo thời gian? Timestamp *known-at* có chính xác không?
2. Funding được đo theo cửa sổ **8h, 4h hay 1h**, có thay đổi công thức/caps ở thời điểm nghiên cứu không? Chỉ so sánh khi quy đổi cùng đơn vị/horizon.
3. Giá dùng cho premium là **impact bid/ask vs index** hay *last price vs spot close*? Có tái lập được định nghĩa không?
4. Funding có thêm thông tin sau khi đối chiếu **lagged premium TWAP**, snapshot basis, liquidity và order flow không? Nếu chưa làm, viết `NON_IDENTIFIABLE_FROM_PAPER`.
5. Có kiểm soát mốc funding time bằng một thiết kế causal/hypothesis test phù hợp với seasonal intraday effects không?

**Không thực hiện hồi quy trực giao funding–basis trên v2.1a WF; chỉ ghi phương pháp đọc tài liệu.**

### 4. Trục B — Signed / magnitude / nonlinearity

| Dạng feature trong bài báo | Câu hỏi cơ chế | Điểm cần chép nguyên nghĩa |
|---|---|---|
| Signed `f` | Funding dương/âm có hệ số bất đối xứng? | Định nghĩa t, settlement lag, center point, đơn vị |
| Absolute deviation `|f − I|` | Cả long và short crowding có cùng quan hệ RV? | Tại sao center tại `I` hay zero; `I` thay đổi theo regime |
| Piecewise excess `max(f−I,0)` và `min(f−I,0)` | Long-overcrowding khác short-overcrowding? | Số quan sát extreme, CI, correction |
| `Δf`, funding dispersion/volatility | Tín hiệu về sự đổi regime hay chỉ phản ứng với giá? | Lookback, availability, lag, overlapping windows |

**Không có phép biến đổi nào được phép tự động trở thành giả thuyết confirmatory cho v2.1a.** Đặc biệt funding dương/âm đều đi kèm RV cao có thể do nonlinear market state chứ chưa chứng minh squeeze.

### 5. Trục C — IV, jump risk và chất lượng baseline

**Các đối chứng cần tìm trong full text:**

- `HAR-RV` gốc, và **B0 v2.1a thực tế** (kiểm tra leverage term), không đánh đồng hai định nghĩa;
- HAR-RS (positive/negative realized semivariance), HAR-CJ (continuous vs jump), HARQ/measurement-noise adjustment, realized range/volume nếu khả dụng;
- ATM implied volatility / DVOL đúng thời điểm, expiration và horizon, VRP (IV² − realized expectation) khi bài báo định nghĩa rõ;
- QLIKE loss decomposition theo **RV quantiles / top-k days** nếu nghiên cứu có thực hiện, song phải báo tỷ trọng đóng góp và uncertainty; không suy đoán 2% đến từ vài ngày chỉ vì tính bất đối xứng của QLIKE.

**Đọc phần model comparison theo thông số thực:** cùng target, sampling, evaluation window, variable definitions, train/val timing, forecast origin; mô hình phức tạp hơn không tự động là comparator hợp lệ nếu dùng dữ liệu tương lai.

### 6. Trục D — PIT, measurement và causal claims

Kiểm tra độc lập đối với **Funding** và **OI**:

| Trường | Funding | Open Interest |
|---|---|---|
| Measurement | Actual settled vs indicative rate; funding intervals | BTC units vs USDT value; 5m aggregation; zero/missing/duplicate |
| Availability | Settlement time và first known timestamp | `create_time` START/END vs first-available time |
| Revision | Thay công thức/cap/interest theo thời gian | Re-export và archive not native vintage |
| Known v2.1a limitation | Settlement-aware rule; historical vintage chưa nên suy đoán tuyệt đối | `create_time <= decision_time −15m`, `ARCHIVE_NOT_NATIVE_VINTAGE` |
| Claim allowed | Predictive association under documented availability | Quasi-OOS association under archival assumptions |

Các bài viết báo cáo chỉ có correlations/spillover không được gán nhãn `CAUSAL_IDENTIFIED`. Đánh dấu identification strategy nếu có natural experiments, staggered introductions, instruments, event studies cùng validity threats.

### 7. Phiếu đọc toàn văn chuẩn (mỗi bài một record)

- `reference` / `doi` / `url` / `version` / `publication_date`;
- `access_level`: `ABSTRACT_ONLY`, `FULL_TEXT_READ`, `METHOD_APPENDIX_READ`, `CODE_OR_DATA_REPLICATED`;
- `study_design`: target, asset, venue, sample start/end, trading/funding regime, data frequency, real availability;
- `signal_construct`: signed/magnitude/piecewise; realized vs expected funding; OI level/change/innovation; baseline basis/IV;
- `comparators`: HAR vs leverage-HAR/HAR-RS/HAR-CJ/HARQ, IV, liquidity, unobservables;
- `target_transform_and_loss` (**bắt buộc**): chính xác biến phụ thuộc (`RV`, `log(RV)`, `sqrt(RV)`, IV, return variance, jump variance), horizon, annualization/scaling, biến đổi khi training và khi chấm điểm, **loss chính** (MSE levels / MSE log-RV / QLIKE / RMSE / v.v.), và tiêu chí OOS/đơn vị so sánh. Nếu abstract chưa tiết lộ, ghi `UNKNOWN_ABSTRACT_ONLY`, **không** so sánh phần trăm cải thiện với QLIKE 2% của v2.1a;
- `methods`: time-series/panel/event-study/quasi-experiment; controls; kiểm định dự báo, HAC/multiplicity;
- `findings`: exact direction, effect size, SE/CI, horizon, conditions; cite page/figure/table;
- `mechanisms_supported`: H1–H5 with `CONSISTENT`, `INCONSISTENT`, `UNTESTED`, `NOT_IDENTIFIED` and a short explanation;
- `threats`: selection, revisions, common shocks, endogeneity, measurement, venue/market differences;
- `applicability_to_v2.1a`: `DIRECTLY_COMPARABLE`, `PARTIAL`, `CONCEPTUAL_ONLY`, with reason;
- `open_questions`: evidence missing and what observation would distinguish hypotheses.

**Không cho điểm số tổng quan khiến abstract được xem ngang full text.** Nâng cấp `access_level` khi thực sự đọc tài liệu nguồn. Một paper ủng hộ H1 và H2 đồng thời có thể là `NON_DISCRIMINATING`, không được ép một người thắng.

### 8. Reading order và nguồn khởi đầu

1. **Exchange specifications** — Binance funding mechanics và thông báo thay công thức **2025-09-18**. Đây là ưu tiên cao nhất để tránh nhầm funding với v2.1a perp–spot basis. [Funding introduction](https://www.binance.com/en/support/faq/detail/360033525031); [formula update](https://www.binance.com/en-TR/support/announcement/detail/c00588a7e8504b3eb28d02a2da00530b).
2. **Da-Hea Kim, 2026**, *Perpetual futures as predictors of Bitcoin volatility*, *Journal of Empirical Finance* 89, doi: [10.1016/j.jempfin.2026.101779](https://doi.org/10.1016/j.jempfin.2026.101779). Public abstract describes funding-derived and perpetual RV predictors added to HAR; **chưa trích dẫn hệ số/feature transformation cụ thể khi chưa đọc methods**.
3. **Ruan & Streltsov**, *Perpetual Contracts and Market Quality: Evidence from Cryptocurrencies* ([working paper](https://qihongruan.github.io/papers/perpetuals-compressed.pdf)). Tập trung identification, funding windows, spreads/market quality; không suy rộng thành funding→BTC next-day RV.
4. **The impacts of futures trading on volatility and volatility asymmetry of Bitcoin returns**, *International Review of Financial Analysis*, 2023 ([article](https://www.sciencedirect.com/science/article/pii/S1057521923000133)). Abstract reports a negative long-run relation between **unexpected OI** and volatility and positive with unexpected trading volume; kết quả không áp dụng trực tiếp lên raw Binance OI.
5. **Cheng, Deng, Wang & Yu (2021)**, *Liquidation, leverage and optimal margin in bitcoin futures markets* ([arXiv abstract](https://arxiv.org/abs/2102.04591), [journal DOI](https://doi.org/10.1080/00036846.2021.1922597)). Bổ sung kênh H1; bằng chứng BitMEX không trực tiếp chứng minh funding/OI Binance dự báo future RV.
6. **Hoang & Baur (2020)**, *Forecasting bitcoin volatility: evidence from the options market* ([Monash abstract](https://research.monash.edu/en/publications/forecasting-bitcoin-volatility-evidence-from-the-options-market/), [DOI](https://doi.org/10.1002/fut.22144)). Dùng Deribit IV làm đối chứng kỳ vọng rủi ro H2; mục tiêu và loss cần đọc methods trước khi so với QLIKE v2.1a.
7. **Corsi, 2009** (HAR-RV), **Patton–Sheppard semivariance**, **HAR-CJ** và **HARQ** foundational methods. Chỉ trích claim cụ thể sau khi đọc đúng phiên bản/full text.

**Evidence Matrix Record #0:** bắt buộc mô tả Binance `BTCUSDT` với provenance **official specification / local row audit / unknown historical changes** tách riêng. Không gắn `HISTORICAL_CAP_FLOOR_VERIFIED` khi chỉ có FAQ hiện hành và API `fundingInfo`. Record #1–#5 dùng access level `ABSTRACT_ONLY` cho tới khi đã đọc methods, tables và equations từ chính bài báo; không tự điền `target_transform_and_loss` bị thiếu.

### 9. Deliverables và stopping rule cho pha nghiên cứu tài liệu

Tối đa **1 protocol + 1 evidence matrix + 1 synthesis memo**. Không cần xây platform, pipeline hoặc dashboards.

Hoàn thành khi:
- Đã rà soát phiên bản Binance funding với các mốc thay đổi phù hợp thời kỳ tài liệu;
- Mỗi H1–H5 có ít nhất một luận điểm **ủng hộ** và một **alternative explanation/limitation** có nguồn trích;
- Mỗi bài có `access_level`, link/page và phân biệt `ASSOCIATION` vs `CAUSAL`;
- Tìm được ít nhất một trường hợp literature kết quả *trái chiều* về OI/funding và có giải thích khác biệt trong measurement/horizon/sample;
- Synthesis xác định điều **chưa thể phân biệt** nếu thiếu IV, liquidations, spreads hoặc native-PIT data;
- Không tạo thử nghiệm mới, không làm thay đổi cycle status của v2.1a.

**Đầu ra trong giai đoạn này:** Protocol v1.1 + Evidence Matrix; chỉ tạo synthesis memo khi đọc full text thực chất. Không bổ sung deliverable thứ tư.

**Output status:** `MECHANISM_LITERATURE_SYNTHESIS_COMPLETE` hoặc `INCOMPLETE_MISSING_FULL_TEXT` / `INCONCLUSIVE_MECHANISM_IDENTIFICATION`. **Tuyệt đối không dùng** `H1_CONFIRMED`, `FUNDING_CAUSES_VOLATILITY` hoặc `ECONOMIC_ALPHA` nếu chưa có causal/economic evidence đúng chuẩn.

### 10. Phán quyết tạm thời (trước khi đọc sâu toàn văn)

Funding mang thông tin **cấu trúc** về premium được tổng hợp theo thời gian, impact pricing và carry; tổng OI đồng thời phản ánh speculative và hedged positions. Cả hai có thể tương quan với kỳ vọng rủi ro, liquidity state hoặc vulnerability to forced deleveraging. Bằng chứng v2.1a chỉ ủng hộ việc **đặt câu hỏi về incremental RV forecasting**, không xác nhận kênh nào là nguyên nhân. Đọc và so sánh methods ở nguồn là bước hợp lý tiếp theo, chưa cần thiết kế lại statistical power hoặc mở một G0 khác.
