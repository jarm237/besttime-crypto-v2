---
title: "Besttime-Crypto v2 — Mechanism Synthesis Memo: Funding/OI → Realized Variance"
date: "2026-12-03"
status: "MECHANISM_LITERATURE_SYNTHESIS_COMPLETE__INCONCLUSIVE_MECHANISM_IDENTIFICATION"
evidence_matrix: "BESTTIME_CRYPTO_FUNDING_OI_RV_EVIDENCE_MATRIX_20261203.md"
protocol: "BESTTIME_CRYPTO_FUNDING_OI_RV_MECHANISM_RESEARCH_PROTOCOL_20261203.md"
linked_research: "G0_v2.1a_CLOSED_NO_CANDIDATE_FOR_T1"
research_type: "LITERATURE_ONLY_NO_MODEL_TEST"
---

# Mechanism Synthesis Memo — Funding / Open Interest → Future Realized Variance

**Ngày:** 03/12/2026

**Chu kỳ thực nghiệm liên quan:** G0 v2.1a `CLOSED / NO_CANDIDATE_FOR_T1`

**Phân loại:** Tổng hợp cơ chế và bằng chứng công bố; **không** phải kết quả xác nhận mới của v2.1a

**Quyết định cuối:** `MECHANISM_LITERATURE_SYNTHESIS_COMPLETE` **về phạm vi đọc và lập hồ sơ**, đồng thời `INCONCLUSIVE_MECHANISM_IDENTIFICATION` **về khả năng chọn H1/H2/H3/H4/H5**.

## 1. Executive conclusion

Năm cơ chế đang được xem xét đều có cơ sở hợp lý, nhưng các bài báo đọc được **không cho phép quy nguyên nhân của tín hiệu v2.1a cho một cơ chế đơn lẻ**. Cụ thể:

- **Kim (2026)**: thông tin từ funding có ích trong một bài toán dự báo volatility so với HAR tiêu chuẩn trên mẫu và target **khác** v2.1a; bằng chứng là **predictive association**. `AvgFR` có hệ số dương có ý nghĩa trong các regressions in-sample được kiểm tra; `AbsFR` thường có ích khi đứng riêng nhưng bị lấn át trong một số mô hình joint. Không có kiểm định signed-positive vs signed-negative funding tách riêng được xác nhận, không có kiểm soát Options IV trong cùng forecast horse-race.
- **Ruan & Streltsov (2024 draft)**: funding-clock/market structure đi kèm thay đổi spread và hoạt động giao dịch, hỗ trợ tính hợp lý của kênh **liquidity/arbitrage (H3)**; outcome không phải BTC next-day RV. Funding proxy từ perp–spot basis không tương đương realized settlement funding.
- **Cheng et al. (2021 arXiv v1)**: forced liquidation và rủi ro margin trong thị trường BTC perpetual có ý nghĩa thực tế; estimated leverage dựa assumptions, **không đo đòn bẩy tài khoản trực tiếp** và không xác định liquidation gây biến động hay bị kích hoạt bởi biến động.
- **Hoang & Baur (2020; nội dung kiểm tra qua chương luận án Hoang 2022)**: BTC Options IV trên Deribit mang thông tin dự báo volatility so với các mô hình giá trong một mẫu sớm hơn, phù hợp với **risk-expectation (H2)**. Không có kết hợp IV với Binance funding/OI trên cùng dữ liệu và horizon, và chương luận án **không được coi là byte-identical** với bài báo Wiley.
- **Zhang et al. (2023)**: publisher abstract ghi nhận quan hệ trái chiều của *unexpected open interest* đối với volatility trong dài hạn; tài liệu vẫn `ABSTRACT_ONLY`. Không suy ra dấu của Binance raw OI hoặc mô hình hồi quy cụ thể khi chưa đọc toàn văn bản phát hành.

**Hồ sơ hiện tại không có horse-race cùng mẫu `funding/OI + ATM Options IV/DVOL + strong price-only controls`, không có shock ngoại sinh xác định liquidation và không có native-PIT OI vintage.** Vì vậy `NON_DISCRIMINATING_H1_VS_H2`, không tuyên bố một cơ chế thắng. Các tín hiệu ở v2.1a không phải economic alpha.

## 2. Câu hỏi xuất phát và các giới hạn định lượng

V2.1a thử nghiệm BTCUSDT Binance Spot/USDⓈ-M 1h, quasi-OOS WF 2024–2025. `B0+D0` so với `B0` tạo hai quan sát: C4 QLIKE `0.368047 → 0.360071` (giảm ~**2,17%**) cho RV 1 ngày và C5 `0.214216 → 0.209241` (giảm ~**2,32%**) cho RV 3 ngày. Tuy nhiên exploratory BH-FDR không cho confirmatory signal, effect size nhỏ so với MDE 180 ngày; G4 không bắt đầu; candidate T1 là **0/6**.

Cần phân biệt **tập yếu tố nhóm derivatives `D0`** với đóng góp riêng của funding và OI. C4/C5 **không** xác định incremental causal contribution hoặc attribution uniquely cho mỗi thành phần. OI archive v2.1a có thay đổi timestamp semantics/re-export, lag `T−15m` và `ARCHIVE_NOT_NATIVE_VINTAGE`; settled funding có availability rule riêng. Các kết quả external literature chưa xác thực được những giả định đó.

## 3. Sơ đồ nhận dạng cơ chế: những gì quan sát được và chưa thể kết luận

| Mã | Cơ chế | Bằng chứng ủng hộ hoặc tương thích | Đối chứng/giới hạn phân biệt | Phán quyết |
|---|---|---|---|---|
| **H1** | Leverage fragility / forced liquidations | Cheng: thanh lý và rủi ro margin là hiện tượng có thật; Kim thảo luận crowding | Long/short positions, margin buffers không có trong aggregate OI; thanh lý và biến động đồng thời/endogenous | `PLAUSIBLE_NON_IDENTIFIED` |
| **H2** | Risk expectation, chung thông tin | Hoang: options IV dự báo realized volatility; Kim: funding dự báo volatility | Không có model same-sample `funding/OI | IV`; IV chứa volatility risk premium chứ không thuần E[future RV] | `CONSISTENT_NON_IDENTIFIED` |
| **H3** | Liquidity / arbitrage / funding cash-flow | Ruan/Streltsov: spread và market-quality effects quanh funding windows | Funding proxy không phải payment realized; calendar clustering/other shocks; không có forward RV test | `MICROSTRUCTURE_SUPPORT_NON_IDENTIFIED_FOR_RV` |
| **H4** | Benchmark misses risk state | Kim: added funding beats standard HAR; Hoang: strength of model baselines matters | B0 v2.1a được mô tả là HAR + leverage term; chưa có fresh-sample comparison với HAR-RS/CJ/Q; lựa chọn mô hình trên WF cũ bị cấm | `COMPETING_EXPLANATION_OPEN` |
| **H5** | Data semantics / PIT / loss concentration | Binance 2025 formula & premium rules, OI archive caveat, QLIKE sensitivity | Không có native OI vintages hoặc loss-contribution breakdown original v2.1a | `MEASUREMENT_RISK_OPEN` |

**Không nên chấm điểm chung** rồi chọn highest-score mechanism. Nhiều cơ chế có thể đồng thời đúng; thiếu nhận dạng không phải lỗi cần chữa bằng cách đọc thêm bài có cùng conclusion.

## 4. Điều mà Kim (2026) thực sự bổ sung

**Nguồn/phiên bản:** [bản PDF trên Korea Securities Association](https://iksa.or.kr/file/download/12530), không xác nhận là giống hệt version of record của *Journal of Empirical Finance*. Mẫu Binance BTCUSDT 5-minute dữ liệu 2020-01-01 đến 2025-04-30; **kết thúc trước Binance 18/09/2025 formula update**. Tác giả tính **realized volatility** trên dữ liệu returns 5m (theo paper, căn bậc hai của tổng bình phương returns), dùng HAR tiêu chuẩn và funding measures, forecast 1/7/30 ngày. Đây không cùng **target=realized variance 1h squared returns** và không cùng baseline/cửa sổ với v2.1a.

### 4.1. Signed AvgFR và AbsFR

- `AvgFR` = arithmetic daily mean of three 8-hour settled funding rates, vẫn **giữ dấu**.
- `AbsFR` = `abs(AvgFR)`, **không** phải mean(abs(each settlement)), **không** centered quanh `I=0.01%`.
- `StdFR` đo dispersion chỉ qua ba quan sát/ngày, dễ có estimation noise; `TrendFR` là hướng đi lên/xuống có thứ tự.
- Kim **Table 2, Panel A**: `AvgFR` hệ số in-sample dương được hiển thị `+0.109***`, `+0.187***`, `+0.139***` qua các specification. Một đặc tả `AbsFR` đơn lẻ dương `+0.088***`, nhưng khi mô hình có `AvgFR`, một hệ số `AbsFR` được báo `−0.066` và không có ý nghĩa. Nên đọc theo coefficient definition, controls và sample, **không** diễn giải thành long crowding đã gây ra future RV.
- Chưa thấy **formal conditional sign-split** `AvgFR>0` vs `<0` (hoặc `f_t^+` vs `f_t^-`) trong các phần được rà soát; `ASYMMETRY_NOT_IDENTIFIED`. Có thể AvgFR và AbsFR gần nhau khi phần lớn funding dương, nhưng **tỷ lệ funding âm và đóng góp của các ngày âm chưa được chứng minh tại đây**.

### 4.2. So sánh QLIKE đúng mức

Kim Table 4 1d: benchmark `−5.673`, model AvgFR `−5.742`, AbsFR `−5.714`; chênh lệch **trong cùng nghiên cứu** là `−0.069` / `−0.041`. V2.1a C4 delta khoảng `−0.007976`. Nếu hai dạng QLIKE khác nhau bằng **một hạng tử chỉ phụ thuộc vào realized outcome**, hiệu số loss giữa hai dự báo trên **cùng tập quan sát và target cùng đơn vị** không đổi; nếu đồng thời scale outcome và dự báo theo cùng một hệ số, QLIKE dạng tỷ số cũng có tính scale invariance. Nhưng không thể dùng hai delta từ **hai target/measurement, benchmark và mẫu khác nhau** làm phép đo cơ chế hoặc so sức mạnh hiệu ứng tuyệt đối. Tỷ lệ “8×” về mặt số học **không phải effect-size comparison hợp lệ**.

### 4.3. Các kết luận hợp lệ

Kim ủng hộ *incremental predictive content relative to the study's HAR baseline*; paper không xác định được nguồn thông tin tới từ leverage concentration, expectations, liquidation chain hay missing state price-only. OOS performance ở horizon dài có khác biệt và data regime khác; không tự xác nhận C4/C5 của v2.1a. **Không nên mượn Kim để khẳng định H1 hoặc giá trị kinh tế của signal.**

## 5. Options IV và phản biện H2: đóng góp của Hoang & Baur

**Nguồn full text đọc:** [University of Western Australia, Hoang doctoral thesis 2022, Chapter 2](https://api.research-repository.uwa.edu.au/ws/portalfiles/portal/193653666/THESIS_DOCTOR_OF_PHILOSOPHY_HOANG_Lai_Trung_2022.pdf), có cùng tiêu đề với bài Hoang & Baur 2020, nhưng **publisher-version equivalence chưa chứng minh**. Dữ liệu Deribit option trades từ 2016-11-29 đến 2020-02-11, không có DVOL index đương đại và không có Binance OI/funding same-sample.

Chương dùng option-implied volatility giao dịch đã lọc maturity, so sánh GARCH/TGARCH, ARMA/ARFIMA và HARQ-F-J. Biến so sánh là **realized volatility/standard deviation** (các forecast variance được lấy căn để về cùng thang đo). Các metric báo cáo gồm adjusted R², MAE và RMSE, cùng encompassing regression Eq.(2.13) và kiểm tra độ bền qua moneyness/maturity. Theo chương, IV standalone không tốt bằng một số mô hình lịch sử ở 1d, có lợi thế hơn ở 7/10/15d và mang thông tin bổ sung trong regressions kết hợp.

Ý nghĩa hợp lệ: **options market cũng chứa thông tin tương lai về volatility**, nên khi funding mang thông tin, có lời giải thích cạnh tranh là common anticipation. Nhưng IV phản ánh kỳ vọng risk-neutral có risk premium, không phải ground truth expected realized variance. Không có head-to-head funding/OI + IV trong 5 record, nên **không thể nói H2 thắng H1**.

## 6. Các bằng chứng cho H3 và H1 không phải bằng chứng dự báo C4/C5

**Ruan & Streltsov**, [author-hosted draft PDF](https://qihongruan.github.io/papers/perpetuals-compressed.pdf), mô tả market quality quanh funding window và cấu trúc derivatives. Quoted spread có dấu hiệu dạng chữ U theo funding/basis proxy ở các quantile (theo Table 5, ví dụ xấp xỉ 3.3% / 2.3% / 4.1% ở Q1/Q3/Q5 khi diễn giải đúng đơn vị thống kê của bảng). Đây là thông tin về **trạng thái giao dịch và liquidity contemporaneous**, không phải bằng chứng causal settlement -> next-day variance. Quasi-experiment về niêm yết/ngừng perpetual khác với test exogenous funding shock.

**Cheng et al.**, [arXiv v1](https://arxiv.org/pdf/2102.04591), ước lượng forced liquidation theo OI (3.51% long / 1.89% short) và leverage (58.13× / 59.94×) trong dataset/assumptions của tác giả. Leverage được **suy ra**, không phải tài khoản thực đo; dữ liệu liquidation daily khó xác định hướng nhân quả với daily volatility. Điều này xác nhận **cơ chế fragility có thể tồn tại**, không xác nhận funding/OI Binance dự báo RV theo kênh H1.

## 7. H4 và H5: hai giải thích dễ bị đánh giá thấp

**Baseline (H4):** Đọc B0 v2.1a như `causal HAR-RV + leverage term` theo contract summary; không được gán nó là HAR trần bỏ hoàn toàn hiệu ứng leverage. Kim dùng HAR chuẩn, Hoang dùng nhiều đối thủ price-only mạnh (HARQ-F-J, ARMA). Sự khác biệt baseline có thể là một phần của chênh lệch dự báo giữa papers; nhưng không có thực nghiệm cùng target/cùng sample/cùng strong baseline để xác định *phần nào* của QLIKE 2% phát sinh từ đó.

**Measurement/PIT (H5):** Binance funding mechanics phụ thuộc impact bid/ask, weighted premium history, settlement interval, interest/damper/cap/floor và effective date. Trong 2025 có thông báo cập nhật công thức, nhưng riêng BTCUSDT giữ `N=8h` theo G1 audit thì thừa số `8/N=1`; **không thể coi công thức mới tự tạo structural break số học** nếu các thông số khác không đổi. Mark Price thay đổi cùng ngày cũng là sự kiện khác cần tách. Chưa có complete historical cap/floor/interest ledger. OI archive còn re-export / timestamp START-END / 15m conservative cutoff nhưng chưa có native vintages. Không có cơ sở gán mọi khả năng dự báo từ OI là thật cũng như không có cơ sở tuyên bố toàn bộ là artifact.

## 8. Bằng chứng trái chiều và tính tổng quát

[Zhang et al. (2023), IRFA publisher page](https://www.sciencedirect.com/science/article/pii/S1057521923000133) — `ABSTRACT_ONLY` — báo cáo một quan hệ dài hạn nghịch dấu giữa **unexpected OI** và volatility; không đồng nhất với Binance `sum_open_interest` hay `Δln OI` ở 1d và không thể coi là phản chứng trực tiếp C4/C5. Có [working paper sớm hơn của cùng nhóm tác giả, khác tên](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3903735), nhưng chưa đối chiếu đồng nhất methods với bản published 2023; không được nâng record #3 thành `FULL_TEXT_READ` bằng suy diễn.

Khác nhau về **OI construct, venue, spot/futures regime, derivative activity, sample, target/transform, forecasting horizon và baseline** đều có thể làm kết quả đổi dấu hoặc mức độ hữu ích. Sự không đồng nhất là lý do thận trọng chứ không phải động lực làm thêm variant trên dữ liệu v2.1a đã exposed.

## 9. Phân tích bằng chứng: what remains unknown

| Câu hỏi | Trạng thái | Tại sao không thể kết luận |
|---|---|---|
| Funding có thông tin dự báo volatility ngoài price history? | **YES_IN_KIM_SCOPE / EXPLORATORY_IN_V2.1A_SCOPE** | Khác target/baseline/sample; chưa prospective G4 |
| OI tăng là đòn bẩy đám đông tăng? | **NO_DIRECT_MEASUREMENT** | Tổng OI có cả hedging và cash-and-carry |
| Funding dự báo RV do liquidation amplification H1? | **NOT_IDENTIFIED** | Không có exogenous shock và account-level liquidation timing |
| Funding chỉ là expected risk proxy H2? | **NOT_IDENTIFIED** | Không head-to-head funding/OI + IV trên cùng sample |
| Funding khác snapshot basis vì TW-weighting/impact liquidity H3? | **PLAUSIBLE_MECHANICS** | Chưa isolate source components trong regression cùng sample |
| QLIKE v2.1a giảm vì price baseline thiếu semivariance/jump H4? | **UNTESTED** | B0 có leverage term; không thêm experiments vào closed WF |
| OI historical measurement hoàn toàn PIT? | **NO** | archive not native vintage, missing native availability evidence |
| Có positive economic edge? | **NOT_EVALUATED** | Không có cost/action policy/economic trials trong v2.1a |

**Synthesis verdict:** `NON_DISCRIMINATING_H1_VS_H2` và mở rộng `NON_UNIQUELY_IDENTIFIED_H1_H5`. Không dùng `H1_CONFIRMED`, `FUNDING_CAUSES_RV` hay `PROFITABLE_SIGNAL`.

## 10. Completion criteria, boundaries and next scientific questions

Protocol v1.1 §9 được đáp ứng trong phạm vi nguồn đã tiếp cận: Record #0 exchange specification và những phần lịch sử chưa biết được tách riêng; mỗi H1–H5 có evidence và alternative; #1/#2/#4/#5 được đọc qua **các phiên bản nêu rõ**; #3 chỉ abstract; target transforms/losses không đồng nhất được ghi. Không cần đọc thêm full-text chỉ để lựa chọn một cơ chế thắng khi literature hiện tại không đủ nhận dạng.

Các câu hỏi **cho nghiên cứu lý thuyết trong tương lai, không phải mô hình được phép chạy ngay**:

1. Một nghiên cứu có thiết kế `funding/OI` kiểm soát Options IV/VRP **trước forecast origin**, cùng target/horizon và baseline HAR-RS/CJ/Q thực sự hay không?
2. Có dữ liệu liquidation/positions với timestamp đáng tin cậy và một biến thiên ngoại sinh đủ để tách `shock → liquidation` khỏi `liquidation → additional shock` không?
3. Funding 8h mang thông tin ngoài *historical impact-premium weighted window*, order-book liquidity và snapshot basis đến mức nào, sau khi kiểm soát lịch sử cap/interest?
4. Bất đối xứng signed funding có robust theo funding-negative episodes, hay chỉ do funding thường dương trong mẫu?
5. Có native PIT archives cho OI và option IV snapshot để kiểm chứng trên một prospective dataset mới không?

Cần một **giả thuyết mới và dữ liệu xác nhận mới** trước khi đề xuất future protocol/power; không áp dụng thử ngay vào validation 2024–2025 và không dùng memo này để mở T1/G4.

## 11. Source register và provenance

| Record | Exact version reviewed | Access label | Key locator |
|---|---|---|---|
| #0 Binance | [2025 update](https://www.binance.com/en-TR/support/announcement/detail/c00588a7e8504b3eb28d02a2da00530b); [FAQ](https://www.binance.com/en-NZ/support/faq/detail/360033525031) | `OFFICIAL_SPEC_READ`, history partial | Announcement effective date, interest/cap/premium mechanism |
| #1 Kim | [Public PDF](https://iksa.or.kr/file/download/12530), 55 pages | `FULL_TEXT_READ__PUBLIC_PREPRINT_VERSION` | §2–3; Eq. (1), (3)–(6), (10)–(13); Tables 2, 4, 5 |
| #2 Ruan & Streltsov | [Author PDF (Apr 2024)](https://qihongruan.github.io/papers/perpetuals-compressed.pdf) | `FULL_TEXT_READ__AUTHOR_DRAFT_2024` | Funding windows, Table 5, identification design |
| #3 Zhang et al. | [Published abstract](https://www.sciencedirect.com/science/article/pii/S1057521923000133) | `ABSTRACT_ONLY` | Abstract; detailed construct/method unknown |
| #4 Cheng et al. | [arXiv 2102.04591 v1](https://arxiv.org/pdf/2102.04591) | `FULL_TEXT_READ__ARXIV_V1` | §3–4, Table 4, Eq. 4.1–4.3 |
| #5 Hoang & Baur | [Hoang 2022 doctoral thesis, Chapter 2](https://api.research-repository.uwa.edu.au/ws/portalfiles/portal/193653666/THESIS_DOCTOR_OF_PHILOSOPHY_HOANG_Lai_Trung_2022.pdf) | `FULL_TEXT_READ__AUTHOR_THESIS_CHAPTER_2022` | §2.2–2.4, Eq. 2.10/2.13, Tables 2.3–2.5 |

**Version caution:** Author-hosted preprints/thesis chapters may differ from final journal publication. None of these sources establish independent empirical replication of v2.1a or exogenous causal identification for the mechanism claim.

**Artifact boundary:** This memo is **Deliverable #3 of exactly three logical outputs** (Protocol v1.1, Evidence Matrix updated to fulltext-pass-2, Synthesis Memo). Existing G0 v2.1a outputs remain frozen; no new G0, feature/model experiments, backtesting, new lockbox, economics, or trading.
