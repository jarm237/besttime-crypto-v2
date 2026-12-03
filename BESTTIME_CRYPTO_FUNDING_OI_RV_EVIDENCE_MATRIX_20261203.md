---
title: "Besttime-Crypto v2 — Funding/OI → Realized Variance: Evidence Matrix"
date: "2026-12-03"
version: "fulltext-pass-2-sync"
status: "FULL_TEXT_READ_RECORDS_1_2_4_5_THESIS_VERSION__ABSTRACT_ONLY_3"
linked_protocol: "BESTTIME_CRYPTO_FUNDING_OI_RV_MECHANISM_RESEARCH_PROTOCOL_20261203.md"
linked_cycle: "G0_v2.1a_CLOSED / NO_CANDIDATE_FOR_T1"
source_coverage: "Record #0 previously researched exchange specification; author-hosted open PDF of Kim; Ruan/Streltsov author working-paper PDF; Cheng et al. arXiv v1 full text; Record #3 abstract only; Record #5 author thesis chapter full text, not journal-version equivalence; no independent data replication"
revision: "Canonical consolidation of seed, fulltext-pass-1, fulltext-pass-2 and synchronized correction"
---

# Funding / Open Interest → Future Realized Variance — Evidence Matrix

**Ngày lập:** 03/12/2026. **Bản cập nhật:** fulltext-pass-2. **Loại:** literature-only; không phải bằng chứng thực nghiệm mới. **Khóa phạm vi:** chỉ Record #0 và Record #1–#5. Không thực hiện G2, backtest, sửa frozen G0, promotion các exploratory claims hoặc thử nghiệm G4.

## 0. Tiêu chuẩn đọc và nhãn trạng thái

- `OFFICIAL_SPEC_READ`: đã mở nội dung thông báo/FAQ/API chính thức của sàn; **không** mặc nhiên xác nhận lịch sử từng ngày.
- `LOCAL_AUDIT_REPORTED`: kết quả từ hồ sơ v2.1a đã được người thực hiện đối chiếu local; bản matrix này không đọc raw exchange archive từ repo Windows.
- `ABSTRACT_ONLY`: chỉ xác minh abstract hoặc mô tả của nhà xuất bản/cơ sở đào tạo; **chưa** đối chiếu mọi equations, tables và Methods.
- `FULL_TEXT_READ`/`METHOD_APPENDIX_READ`: chỉ được dùng khi đã trực tiếp kiểm tra toàn văn, vị trí bảng/phương trình và các bước ước lượng.
- `UNKNOWN_ABSTRACT_ONLY`: trường bắt buộc mà abstract chưa cung cấp. Tuyệt đối không nội suy bằng mô hình được nhắc tới trong abstract.
- `NON_DISCRIMINATING`: bằng chứng tương thích với nhiều cơ chế, không được chọn một giả thuyết thắng.
- `target_transform_and_loss` là trường **bắt buộc** ngay cả khi giá trị là `UNKNOWN_ABSTRACT_ONLY`.
- Cùng một tên “volatility” có thể chỉ RV, realized standard deviation, log(RV), conditional variance hoặc IV; các kết quả MSE, RMSE, log-MSE và QLIKE **không** so sánh tỷ lệ % trực tiếp.

## Record #0 — Exchange Specification Baseline / Binance USDⓈ-M `BTCUSDT`

| Trường | Nội dung đã xác minh và giới hạn |
|---|---|
| `record_id`, `record_type` | `0`, `EXCHANGE_SPEC_BASELINE` |
| `venue / symbol / contract` | Binance USDⓈ-M `BTCUSDT` perpetual; **không** áp dụng trực tiếp cho COIN-M, Binance Spot hoặc altcoins có interval khác |
| `access_level` | `OFFICIAL_SPEC_READ` cho công thức và phương pháp chung; `LOCAL_AUDIT_REPORTED` cho lịch sử sự kiện BTCUSDT; **không** phải native-PIT specification log |
| `official_change_date` | Announcement phát hành **16/09/2025**, hiệu lực **18/09/2025 08:01 UTC** |
| `reference` | Binance [Funding Rate Introduction/FAQ](https://www.binance.com/en-NZ/support/faq/detail/360033525031); [Funding & Mark Price update](https://www.binance.com/en-TR/support/announcement/detail/c00588a7e8504b3eb28d02a2da00530b); [USDⓈ-M REST market data](https://developers.binance.info/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data) |
| `formula_pre_2025_09_18` | `F_pre = Pbar + clamp(I_interval − Pbar, −c, +c)`. Theo thông báo, mặc định `I_daily=0.03%`, `I_8h=0.01%`; có ngoại lệ và điều chỉnh theo hợp đồng. `c=0.05%` là damper mặc định trong ví dụ công thức. |
| `formula_post_2025_09_18` | `F_post = [Pbar + clamp(I_8h − Pbar, −c, +c)] / (8/N)`, với `N` = **số giờ** mỗi funding interval; `I_8h=0.01%` mặc định (ngoại lệ công bố), `c=0.05%` theo thông báo. |
| `BTCUSDT_N=8h_effect` | Khi thực sự `N=8`, `8/N=1`. **Phép chia mới riêng nó không thay đổi số học**, nếu `Pbar`, `I`, `c`, cap/floor và logic đo giữ nguyên. Không suy rằng BTCUSDT đổi funding thực tế chỉ vì cập nhật công thức toàn sàn. |
| `cross_asset_N` | Với `N=4`, thừa số `N/8=0.5`; với `N=1`, thừa số `0.125`. Phải chuẩn hóa **per settlement** vs **per 8h/day**, đồng thời tính lại interest inside clamp — không được coi đây là phép nhân tuyến tính đơn giản của *toàn bộ lịch sử*. |
| `premium_index` | `P_i = [max(0,ImpactBid_i−Index_i) − max(0,Index_i−ImpactAsk_i)] / Index_i`. `Index` là chỉ số spot thành phần, **không** phải đơn thuần Binance Spot close. |
| `impact_price` | Impact Bid/Ask là giá tác động khi thực hiện danh nghĩa `IMN` qua độ sâu order book, không phải best bid/ask hoặc last trade. FAQ mô tả `IMN = 200 USDT / initial-margin-rate-at-max-leverage` cho USDⓈ-M. IMN và leverage constraints có thể thay đổi theo hợp đồng/thời điểm. |
| `premium_sampling_and_average` | FAQ mô tả snapshot premium mỗi **5 giây**; cho interval trên 1h dùng trung bình **trọng số thời gian tăng về cuối kỳ** (`Σ i P_i / Σ i`); riêng `N=1h` FAQ mô tả trọng số đều. Không gọi chung là simple arithmetic 8h TWAP ở mọi phiên bản. |
| `damper_vs_cap_floor` | `clamp(I−Pbar, ±0.05%)` là *damper* trong công thức. Funding rate cap/floor là tầng giới hạn **khác** (FAQ mô tả dựa maintenance margin ratio và khả năng điều chỉnh); lịch sử giá trị cap/floor theo BTCUSDT **chưa được chứng minh đầy đủ**. |
| `mark_price_parallel_change` | Cùng ngày 18/09/2025, Binance đổi khoảng bình quân basis dùng cho `Price 2` của Mark Price từ **1 phút** sang **30 giây**; sự kiện riêng, không được tự đồng nhất với thay đổi premium-index formula. |
| `funding_settlement_interval_local_audit` | Báo cáo G1 v2.1a ghi nhận lịch sử funding Binance Vision BTCUSDT **7.578/7.578** kỳ 8h, `7.577/7.577` khoảng cách quan sát là 8h, drift tối đa 47ms, giai đoạn archive **2020-01 → 2026-11**. Đây là kiểm toán *timestamp của lịch sử payout*, **không** chứng minh đầy đủ cap/floor, interest và bản formula từng ngày. |
| `live_api_availability` | `GET /fapi/v1/fundingRate`: settlement history; `GET /fapi/v1/fundingInfo`: các symbol có funding cap/floor/interval điều chỉnh; `GET /fapi/v1/premiumIndex`: dữ liệu mark/funding hiện hành. **Không được dùng snapshot `fundingInfo` hiện tại như historical effective-dated ledger.** |
| `historical_interval_change_proof` | `BTCUSDT observed 8h settlement sequence` = **LOCAL_AUDIT_REPORTED**. Sự không có interval khác trong audit đã quan sát không chứng minh không có mọi thông báo đặc biệt ngoài dải này. |
| `historical_interest_changes` | `UNKNOWN_HISTORICAL_COMPLETE_LOG`; thông báo 2025 cung cấp default và exceptions, không cung cấp mọi historical override cho BTCUSDT. |
| `historical_cap_floor_changes` | `UNKNOWN_HISTORICAL_COMPLETE_LOG`; cần thông báo có ngày hiệu lực / historical snapshots nếu muốn chứng minh. **Không ghi `NO_CHANGES`**. |
| `basis_difference_v2_1a` | v2.1a basis = `ln(UM_perp_1h_close / Binance_spot_1h_close)`; funding premium là impact bid/ask vs multi-venue index. Không khẳng định funding residual orthogonal đã được chứng minh. |
| `PIT` | Funding realized chỉ biết sau settlement/availability; indicative pre-settlement là measure khác. OI archive có re-export và `ARCHIVE_NOT_NATIVE_VINTAGE` trong v2.1a; **không gộp hai rủi ro vào một source-wide verdict**. |
| `target_transform_and_loss` | `NOT_APPLICABLE_EXCHANGE_SPEC` — đặc tả sàn không phải thí nghiệm forecast |
| `mechanism_relevance` | H3 (market impact & funding mechanics), H5 (PIT/measurement); **NON_DISCRIMINATING** đối với H1 vs H2 |
| `record_status` | `SPEC_VERIFIED__BTC_HISTORY_PARTIAL` — **chưa chứng nhận đủ lịch sử cap/floor/interest** |

**Cơ sở nguồn của Record #0:** Binance announcement 16/09/2025 hiệu lực 18/09; FAQ về Impact Bid/Ask, IMN, premium sampling/weighted average và capped funding; REST API fundingInfo/fundingRate. Các chi tiết local audit là dữ liệu *đã được báo cáo* từ chu kỳ đóng v2.1a, không phải tải mới từ Binance ở phiên này.

## Tổng quan Record #1–#5

| ID | Nguồn / năm | Nhóm chính | `access_level` | So sánh trực tiếp với QLIKE v2.1a? |
|---|---|---|---|---|
| **1** | Kim (2026), bản PDF học thuật có thể đọc công khai | Perpetual funding → volatility | `FULL_TEXT_READ__PREPRINT_VERSION` | Không trực tiếp: target/loss/benchmark khác |
| **2** | Ruan & Streltsov (author PDF, Apr 2024 draft) | Perpetuals → market quality | `FULL_TEXT_READ__AUTHOR_DRAFT_2024` | Không trực tiếp: khác target/identification |
| **3** | Zhang et al. (2023) | Unexpected futures OI/volume → volatility | `ABSTRACT_ONLY` | Chưa: futures & construct khác OI Binance |
| **4** | Cheng et al. (2021), arXiv v1 | Liquidation/leverage BitMEX | `FULL_TEXT_READ__ARXIV_V1` | Không trực tiếp: đo forced liquidation và margin |
| **5** | Hoang & Baur (2020), text incorporated in Hoang doctoral thesis (2022) | Deribit IV → volatility forecast | `FULL_TEXT_READ__AUTHOR_THESIS_CHAPTER_2022` | Không trực tiếp: target sqrt variance, RMSE/MAE, sample regime, no funding controls |

### Record #1 — Da-Hea Kim (2026) — FULL_TEXT_READ

- `reference`: Da-Hea Kim, *Perpetual Futures as Predictors of Bitcoin Volatility*, bài báo **Journal of Empirical Finance** 89 (2026), DOI `10.1016/j.jempfin.2026.101779`. **Bản được đọc** là PDF mở trên website Korea Securities Association (`iksa.or.kr`); chưa xác minh bản này **byte-identical** với version of record của nhà xuất bản.
- `primary_fulltext`: https://iksa.or.kr/file/download/12530 ; `publisher`: https://www.sciencedirect.com/science/article/pii/S0927539826000939
- `access_level / evidence_locator`: **`FULL_TEXT_READ__PUBLIC_PREPRINT_VERSION`**; trực tiếp xem phần §2.1–2.4, §3.2–3.3, Eq.(1),(3)–(6),(10)–(13), Tables 4–5 và phần kết luận. **Không** đại diện cho audit độc lập số liệu/ước lượng.
- `study_design`: Binance BTCUSDT Spot và USDⓈ-M Perpetual, **5-minute UTC samples từ 2020-01-01 đến 2025-04-30** (§2.1). Toàn bộ kỳ mẫu **kết thúc trước** thay đổi Binance funding 2025-09-18; không suy ra robustness qua sự kiện đó.
- `signal_construct`: **AvgFR** = mean 3 realized 8h funding settlements/day; **AbsFR** = absolute value of daily mean, **không phải** mean absolute rates; **StdFR** = standard deviation of 3 settlements/day; **TrendFR** = +1/−1/0 for monotonic change (§2.3). Bài còn khảo sát perpetual realized-volatility measures. Không phải nghiên cứu OI / options-IV head-to-head.
- `target_transform_and_loss`: §2.2, Eq.(1): daily `RV = sqrt(sum 5-minute log-return²)` = realized **volatility**, không phải RV² v2.1a. Eq.(5): h=**1,7,30 ngày**, target `sqrt(mean of daily RV² in future h days)`. Eq.(6): linear RV and log RV specifications. §3.2.2 Eq.(11): `MSE` trên **RV² forecast vs RV² realized**; Eq.(12) `MAPE`; Eq.(13) `QLIKE = log(forecast variance) + realized variance / forecast variance`. QLIKE này thiếu một hằng số theo outcome so với dạng ratio loss chuẩn, nên **giữ cùng ranking trên một target cố định nhưng tỷ lệ phần trăm giảm của giá trị QLIKE trung bình không phải thước đo so sánh xuyên nghiên cứu**.
- `comparators / methods`: **standard spot HAR** Eq.(3) với daily/weekly/monthly RV, **không có leverage term trong Eq.(3)**; augmented models Eq.(4), recursive forecasts initial sample **180 days** (Table 4 caption), CW test cho nested models và GW/DM-like HAC loss-difference (Eq.(10)). Không có head-to-head baseline HAR-RS/CJ/HARQ trong phần chính đã đọc. Khác B0 v2.1a (causal HAR-RV **+ leverage term**, theo hồ sơ).
- `findings`: Table 4 Panel A, **daily** benchmark HAR MSE **0.585** vs AvgFR **0.561**, AbsFR **0.572**, StdFR **0.601**; QLIKE HAR **−5.673** vs AvgFR **−5.742**, AbsFR **−5.714**, StdFR **−5.661**; GW QLIKE AvgFR **12.99** và AbsFR **13.10** được đánh dấu ý nghĩa 1%. Lợi ích funding nổi bật hơn ở horizon tuần/tháng và giai đoạn tương đối nhiều giao dịch (Table 5). Đây là kết quả **của tác giả**, không phải replication.
- `causal_identification`: CW/Granger = **predictive/temporal Granger**, **không** nhận dạng cơ chế nhân quả funding → liquidation → RV. Không có mô hình cùng kiểm soát Options IV/DVOL và funding/OI để phân biệt H1/H2 trong phần chính; cần tránh khẳng định kiểm tra toàn bộ supplementary không có khi chưa kiểm chứng.
- `PIT_and_threats`: Funding rates là **realized settlements** (chỉ biết sau settlement); cần kiểm tra forecast-origin alignment trong code/data nếu muốn replication. Báo cáo không xác nhận native funding information vintage. Mẫu cùng venue với v2.1a nhưng period, bar resolution, target, horizon, benchmark và loss-normalization khác.
- `mechanisms_supported`: H1 vs H2 **`NON_DISCRIMINATING`**; H3 phù hợp với phụ thuộc trading volume nhưng không nhận dạng liquidity causal; H4 cần benchmark mạnh hơn; H5 cần PIT reproduction.
- `applicability_to_v2.1a`: **RELATED_PREDICTIVE_EVIDENCE_NOT_DIRECT_REPLICATION**; không được lấy mức QLIKE cải thiện trong bài để xác nhận 2.17%/2.32% từ v2.1a. Không nâng C4/C5 thành confirmatory.
- `open_questions`: version-of-record parity; timestamp forecast-origin; liệu quyền chọn IV/DVOL hấp thụ funding; funded risk-expectation vs mechanical leverage; so sánh HAR+leverage/range/jumps; out-of-sample multiplicity.

#### Full-text Pass 2 — bổ sung in-sample coefficient direction (Kim Record #1)

- **Table 2, Panel A (daily), p. 38 PDF (0-based page index 37)**: `AvgFR` có hệ số **dương và có ý nghĩa** trong ba specification hiển thị: `+0.109***`, `+0.187***`, `+0.139***` (đối chiếu các cột riêng/joint ở Table 2 khi trích lại). `AbsFR` có `+0.088***` nếu xét riêng và có một specification hệ số `−0.066`, không có ý nghĩa; khi đưa `AvgFR` vào, tác giả mô tả thông tin từ `AbsFR` bị hấp thụ phần lớn. Các coefficient này là **in-sample association**, không phải causal slopes; không cùng thang đo trực tiếp với v2.1a.
- **Authors' interpretation (§3.1)**: `AvgFR` thường có coefficient dương, còn `StdFR` thay đổi dấu/ý nghĩa theo horizon và specification. Không thấy **formal sign-split** `AvgFR>0` vs `AvgFR<0` hoặc phần kiểm định phi tuyến signed funding trong những phần Methods/Results được rà soát; **NOT_ESTABLISHED_IN_REVIEWED_VERSION**, không khẳng định chắc chắn paper không chứa chi tiết trong mọi supplementary files.
- **QLIKE**: Kim Table 4, daily benchmark `−5.673`; `AvgFR −5.742` (difference `−0.069`) và `AbsFR −5.714` (difference `−0.041`). Chỉ so sánh **within-study**; không lấy chênh lệch `−0.069` so với v2.1a `−0.007976` làm ước lượng effect ratio, vì RV definition/frequency/window/benchmark khác.
- Source: [public author-hosted full-text PDF](https://iksa.or.kr/file/download/12530), §3.1, Table 2 (p. 38 of PDF), Table 4 (p. 42 of PDF). Không có đối chứng joint `AvgFR/OI` + `ATM IV/DVOL` cùng horizon, nên H1/H2 vẫn `NON_DISCRIMINATING`.

### Record #2 — Qihong Ruan & Artem Streltsov — FULL_TEXT_READ

- `reference`: *Perpetual Contracts and Market Quality: Evidence from Cryptocurrencies*, **author-hosted draft April 2024** (first page). SSRN có bản cập nhật khác ghi revised **June 2025**; **không** tự coi hai phiên bản tương đương.
- `primary_fulltext`: https://qihongruan.github.io/papers/perpetuals-compressed.pdf ; `SSRN`: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4218907
- `access_level / evidence_locator`: **`FULL_TEXT_READ__AUTHOR_DRAFT_2024`**; kiểm tra intro, §3 Data, sections identification (Huobi termination; 95 introductions), §funding-time patterns, Tables 3/5 và Appendix A.1 descriptions.
- `study_design`: Kaiko transaction/order-book high-frequency data **July 2017–July 2023**, hơn 100 token pairs trên 10 exchanges (§3). Thiết kế synthetic-control + DiD dựa Huobi perpetual termination **Oct 2021**, và staggered DiD **95 contract introductions**. Chính authors dùng giả định counterfactual/parallel trends; chưa có independent audit chúng.
- `signal_construct`: listing/termination, 8h funding-clock windows, contemporaneous **funding rate proxy = % perp vs spot price divergence** theo Table 5 footnote, không phải actual settled funding amount. Outcomes: quoted spread, volume, Amihud, VPIN, order imbalance, slippage, price impact. 5-minute bins và fixed effects.
- `target_transform_and_loss`: **NOT_A_VOLATILITY_FORECAST**; target = spot-market microstructure / spreads / volumes, outcome regressions, không có future RV horizon hoặc v2.1a QLIKE.
- `comparators / methods`: synthetic untreated venues + treated Huobi; 95 staggered introduction events; around-funding windows regressions có exchange-token và time fixed effects, clustered standard errors (Table 4/5 captions). §funding section mô tả clustering hoạt động ngay trước/sau settlement.
- `findings`: Tác giả quan sát volume tăng cùng quoted spreads mở rộng khi perpetual hoạt động; quanh funding window có concentrated activity và VPIN. Table 5 cho percentage quoted spread thay đổi khoảng **3.3%** (Q1 extreme), **2.3%** (Q3), **4.1%** (Q5 extreme) so với kỳ trước funding — theo contemporary funding *proxy* quintile, không phải effect của một điểm phần trăm actual funding và **không phải future RV**.
- `causal_identification`: quasi-experimental causal claim dành cho **perpetual market introduction/termination → market-quality outcomes**, còn hourly funding-window observations có rủi ro clock confounders; không có identification trực tiếp `funding_t → BTC RV_{t+h}`.
- `mechanisms_supported`: H3 **DIRECT_MARKET_QUALITY_CHANNEL_CONSISTENT**; H1/H2 **`NON_DISCRIMINATING`** đối với variance, H4/H5 chưa đánh giá; **không** chứng minh settlement effects độc lập với liquidation cascades ở mọi venue.
- `applicability_to_v2.1a`: conceptual/microstructure mechanism, **không** forecast validation, không áp dụng định lượng Table 5 vào C4/C5.
- `open_questions`: kiểm tra revised SSRN 2025 nếu cần; controls về liquidation và market-wide risk shocks; actual funding vs spot-perp-price proxy; funding-clock overlap với information releases.

### Record #3 — Zhang, Ma, Arkorful & Peng (2023)

- `reference`: Chuanhai Zhang, Huan Ma, Gideon Bruce Arkorful, Zhe Peng, *The impacts of futures trading on volatility and volatility asymmetry of Bitcoin returns*, **International Review of Financial Analysis** (2023).
- `url`: https://www.sciencedirect.com/science/article/abs/pii/S1057521923000133
- `access_level / evidence_locator`: `ABSTRACT_ONLY` / publisher abstract.
- `study_design`: BTC return volatility; short-run/long-run associations around futures introduction; futures venue, specific sample, dependent variable modeling `UNKNOWN_ABSTRACT_ONLY`.
- `signal_construct`: **unexpected futures open interest** và **unexpected futures trading volume** (đã tách expected/unexpected), **không tương đương `sum_open_interest` của Binance**.
- `target_transform_and_loss`: `target=BTC return volatility & asymmetry`; `transform=UNKNOWN_ABSTRACT_ONLY`; `loss=UNKNOWN_ABSTRACT_ONLY`; `horizon=short/long-run, exact UNKNOWN_ABSTRACT_ONLY`.
- `comparators / methods`: decomposition expected/unexpected & model short/long horizon; exact tests, controls, estimator, loss `UNKNOWN_ABSTRACT_ONLY`.
- `findings`: publisher abstract báo **unexpected volume đồng biến** và **unexpected OI nghịch biến** với BTC volatility trong dài hạn; đây là association có điều kiện theo measurement/period.
- `mechanisms_supported`: H1 `NON_DISCRIMINATING`; H2/H3 `CONSISTENT_WITH_ALTERNATIVE_OI_INTERPRETATIONS`; H4/H5 `NOT_IDENTIFIED`.
- `causal_identification`: `ASSOCIATION_ONLY_FROM_ABSTRACT` (chữ “impact” trong tên bài không thay kiểm chứng design).
- `threats`: unexpected OI construction, maturity vs perpetual, venue mismatch, endogeneity, sample windows.
- `applicability_to_v2.1a`: `PARTIAL_CONCEPTUAL` — nhắc rằng OI không nhất thiết có dấu dương với RV; không đối chiếu hệ số với C4/C5.
- `open_questions`: OI CME hay khác? innovation estimation PIT? target biến động là squared return, RV hay GARCH conditional vol?

### Record #4 — Cheng, Deng, Wang & Yu (2021) — FULL_TEXT_READ

- `reference`: *Liquidation, Leverage and Optimal Margin in Bitcoin Futures Markets*, Applied Economics 53(47) (2021), DOI `10.1080/00036846.2021.1922597`. **Bản đã đọc**: arXiv `2102.04591v1`, dated 09/02/2021; journal text may differ.
- `primary_fulltext`: https://arxiv.org/pdf/2102.04591 ; `journal`: https://doi.org/10.1080/00036846.2021.1922597
- `access_level / evidence_locator`: **`FULL_TEXT_READ__ARXIV_V1_2021`**, §2.1–2.3 Generalized Extreme Value, §3.1 data, §3.3 margins, §4.1 liquidation/leverage, Table 3/4, Eq.(4.1)–(4.3).
- `study_design`: BitMEX perpetual BTC; Coinalyze **daily** OHLC/OI/volume/forced liquidations **2020-01-29 to 2021-02-03 (N=372)**; BitMEX **5-minute** futures prices **2017-01-01 to 2021-02-06 (N≈431,346)** for margin/tail fits (§3.1). Venue/risk-engine khác Binance.
- `signal_construct`: speculation index `daily trading volume / OI` (§4); forced-liquidation fractions relative OI; GEV fits of min/max adverse price changes. **Leverage is inferred, not directly observed**: the paper explicitly says account-level data are unavailable and assumes entry at daily open with liquidation at day's extrema (Eq.(4.1)–(4.3)).
- `target_transform_and_loss`: `target=liquidation/optimal margin, asymmetric tails and leverage estimates`; likelihood/GEV tail calculations, **NOT_NEXT_DAY_RV_FORECAST**, **NO_QLIKE**.
- `comparators / methods`: compare GEV vs normal-based optimal margins; for example 8h holding horizon 0.1% target call probability with separate long/short tail margins; cannot translate into forecast error reduction.
- `findings`: Table 4: mean long/short liquidation-to-OI ratios **3.51% / 1.89%**, estimated average leverage among liquidated positions **58.13× / 59.94×**. These values reflect model and Coinalyze definitions; **not actual leverage observed in the accounts**.
- `causal_identification`: **NO_EXOGENOUS_FUNDING_OR_LIQUIDATION_SHOCK**. Liquidation/price shock simultaneity means cannot establish whether liquidation causes or follows volatility, nor whether aggregate OI in v2.1a identifies leverage concentration.
- `mechanisms_supported`: H1 **PHYSICALLY_PLAUSIBLE_MECHANISM**, not empirically identified `funding/OI → later BTC RV`; H2/H3 `NON_DISCRIMINATING`; H4/H5 not tested.
- `applicability_to_v2.1a`: conceptual mechanism evidence only, not external numerical confirmation C4/C5.
- `open_questions`: margin engine cross-venue; observed account leverage vs inferred leverage; whether shocks were exogenous; liquidation timestamps unavailable in daily dataset.

### Record #5 — Hoang & Baur (2020) — FULL_TEXT_READ (author thesis chapter, not publisher version)

- `reference`: Lai T. Hoang & Dirk G. Baur, *Forecasting bitcoin volatility: evidence from the options market*, **Journal of Futures Markets** 40(10), 1584–1602 (2020), DOI [10.1002/fut.22144](https://doi.org/10.1002/fut.22144). **Text examined:** Chapter 2 bearing the same title in Lai Trung Hoang, *Four Essays on Bitcoin and Stablecoins* (2022 doctoral thesis), UWA open institutional repository. This is a full academic chapter, **not verified byte-identical to the published Wiley article**.
- `primary_fulltext`: [UWA open doctoral thesis](https://api.research-repository.uwa.edu.au/ws/portalfiles/portal/193653666/THESIS_DOCTOR_OF_PHILOSOPHY_HOANG_Lai_Trung_2022.pdf), Chapter 2. `access_level`: **`FULL_TEXT_READ__AUTHOR_THESIS_CHAPTER_2022`**; locator: §2.2–2.4, Eq.(2.1)–(2.4), (2.10), (2.13), Tables 2.3–2.5, 2.7–2.10 as described in the chapter. `PUBLISHER_VERSION_EQUIVALENCE=UNVERIFIED`.
- `study_design`: Deribit Bitcoin options trades **2016-11-29 to 2020-02-11**; spot intraday prices from exchanges composing Deribit index; baseline models fitted on historical data and recursively updated. This is **not** 2024–25 crypto options market and does not use a Binance perpetual funding predictor.
- `signal_construct`: derive option implied vol from trades (Black–Scholes framework); options with <8d maturity omitted in main IV construction; daily simple trade-mean IV, alternative volume-weighted IV, moneyness/maturity subgroup estimates. **NOT_DVOL_INDEX**; “implied volatility” cannot be treated automatically as unbiased physical expected RV because option prices include risk premia.
- `target_transform_and_loss`: target is future **realized volatility / standard deviation** proxied from intraday squared returns after square-rooting; baseline HARQ-F-J forecasts variance and converts to volatility scale for comparisons. Horizons **1/7/10/15 days**, plus option-maturity-matched comparisons. Metrics: **adjusted R², MAE, RMSE** in forecast evaluation, and encompassing regressions; **no verified QLIKE equivalence** to v2.1a C4/C5.
- `methods`: compare IV alone with GARCH/TGARCH, ARMA/ARFIMA, HARQ-F-J. Encompassing regression Eq.(2.13) uses **IV forecast and model-based volatility forecast simultaneously**; test incremental significance and fit. Robustness: volume-weighted IV, moneyness and expiry subsets, longer horizons and maturity-matching. Published-version method changes, if any, have not been reconciled.
- `findings`: the thesis chapter reports IV **inferior at 1d** versus stronger time-series benchmarks but more informative at **7/10/15d**. It reports positive additional forecast information from IV in combined regressions (Tables 2.4/2.5 and robustness). These are **predictive associations**, not causal risk-expectation identification, and the chapter **does not include funding/OI concurrently with IV**.
- `mechanisms_supported`: H2 **CONSISTENT_WITH_OPTIONS_CONTAIN_FORWARD_LOOKING_INFORMATION**; H1 **NON_DISCRIMINATING**; H3 **UNTESTED**; H4 **STRONGER_BASELINE_IMPORTANT** (their HARQ-F-J model and alternative models have different forecast strengths); H5 **VERSION/INTRADAY_OPTION_DATA_RISKS**.
- `causal_identification`: **FORECAST_ASSOCIATION_ONLY**, no causal discrimination between leveraging-induced shocks and common anticipation.
- `threats`: emerging historical Deribit options market, trade selection/illiquidity, option IV risk premium, horizon mismatches, OOS implementation, 2022 thesis vs 2020 journal differences. Existence of this source **does not** establish direct test `funding/OI | IV`.
- `applicability_to_v2.1a`: `PARTIAL_CONCEPTUAL`, only to identify an independent information set/alternative baseline; **no direct QLIKE or independent C4/C5 replication**.
- `open_questions`: exact differences thesis vs Wiley VOR; whether matched-horizon IV and perpetual funding jointly add information in a fresh PIT dataset; physical-vs-risk-neutral volatility and VRP.

## Coverage H1–H5 sau fulltext-pass-2

| Cơ chế | Nguồn đã đối chiếu toàn văn | Bằng chứng có được | Ranh giới còn thiếu |
|---|---|---|---|
| H1 — leverage fragility | #4 Cheng arXiv | Coinalyze có forced-liquidation data; estimated leverage trong tail events cao nhưng dựa assumptions | Không có exogenous liquidation shock hoặc nhận dạng funding/OI gây future RV; estimates không phải account observed |
| H2 — risk expectation | #1 Kim + #5 Hoang author thesis chapter | Kim có funding association; Hoang có options IV forecasting information trên một mẫu khác | Chưa có **funding/OI incremental after IV trên cùng mẫu**; #5 thesis version không phải Wiley VOR |
| H3 — liquidity/arbitrage | #2 Ruan & Streltsov | Microstructure changes around funding clock, spreads/volume/VPIN, quasi-experimental market-structure setting | Spot spread effect không đồng nghĩa với forecast BTC next-day RV; actual funding khác contemporaneous proxy |
| H4 — stronger price baseline | #1 Kim; #5 Hoang (thesis chapter) | Kim: standard HAR so với funding-augmented HAR; Hoang: đánh giá Options IV với đối chứng giá mạnh hơn như HARQ-F-J | Kim baseline không có leverage; v2.1a B0 được mô tả có leverage term; các nghiên cứu khác target/horizon/mẫu nên không xác nhận tỷ lệ cải thiện v2.1a |
| H5 — PIT/measurement | #0 Binance, #1 Kim | Funding thực tế sau settlement; Kim period kết thúc trước 2025-09-18 update | Không native-vintage availability audit; OI không được kiểm định trong #1; revision archive v2.1a còn caveat |

**Full-text result:** #1, #2, #4 ở các phiên bản nêu trên; **#5 được nâng lên `FULL_TEXT_READ__AUTHOR_THESIS_CHAPTER_2022`**, không coi là đối chiếu bản Wiley. **#3 vẫn `ABSTRACT_ONLY`** vì một working paper 2021 khác nhan đề của cùng nhóm tác giả chưa được xác minh là cùng Methods/tables với bản IRFA 2023. **Mechanism synthesis status remains `NON_DISCRIMINATING_H1_VS_H2`**: ngoài việc cung cấp bằng chứng dự báo và vi cấu trúc, bộ bài hiện có chưa có head-to-head `funding/OI + options IV` với clean identification.

### Important QLIKE comparability warning

Kim Eq.(13): `log(forecast variance) + realized variance / forecast variance`.

Một dạng QLIKE thường dùng trong v2.1a là `realized / forecast - log(realized / forecast) - 1`. Hai dạng **có cùng chênh lệch loss giữa forecasts tại cùng realized target dương**, do khác nhau bởi hạng tử chỉ phụ thuộc vào outcome; song giá trị trung bình tuyệt đối/“% giảm QLIKE” phụ thuộc normalization. Thêm nữa, **Kim sử dụng volatility 5-minute-derived và horizon 1/7/30d, trong khi v2.1a dùng realized variance dựa trên 1h và horizon 1/3/7d**. Không suy từ dấu hiệu thống kê Kim rằng **2.17% / 2.32% của v2.1a được xác nhận**.

### Version and data-integrity notes

- Kim PDF `iksa.or.kr` là bản công khai đã đọc, **version-of-record equivalence** với Journal of Empirical Finance chưa đối chiếu byte-for-byte.
- Ruan/Streltsov PDF author-hosted ghi draft April 2024; SSRN ghi revised June 2025; **không gộp kết quả giữa các phiên bản**.
- Cheng arXiv v1 2021; journal published version có thể khác.
- Source references là public PDF URLs, **không** phải user-uploaded PDFs và không được dùng để khẳng định tác giả đã công khai raw data/code.
- No new G0/G2/G4 tests, no live, no candidate promotion. `G0_v2.1a = CLOSED / NO_CANDIDATE_FOR_T1`.

**Remaining source work within Deliverable #2:** Bản công bố của #3 giữ `ABSTRACT_ONLY`; có working paper 2021 cùng nhóm tác giả mang tên *The Impacts of Futures Introduction on Spot Market Volatility* (SSRN link ở phần nguồn dưới) nhưng tương đương với bản IRFA 2023 **chưa chứng minh**, không nâng #3. Kiểm tra các thay đổi version-of-record của #1/#2/#4/#5 khi có lý do khoa học; không cần tìm thêm source để buộc `H1/H2` có người thắng.

### Sources added in fulltext-pass-2

- Kim publicly accessible PDF: https://iksa.or.kr/file/download/12530 — §3.1; Table 2 pp. 38–39; Table 4 pp. 42–43 (PDF indexing may differ from printed page numbers).
- Hoang doctoral thesis, Chapter 2: https://api.research-repository.uwa.edu.au/ws/portalfiles/portal/193653666/THESIS_DOCTOR_OF_PHILOSOPHY_HOANG_Lai_Trung_2022.pdf — the entire Chapter 2 contains methodology and empirical results; VOR equivalence unverified.
- Different-title early working paper by Zhang/Ma/Arkorful/Peng (2021), **not used to upgrade Record #3**: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3903735 ; final IRFA article: https://www.sciencedirect.com/science/article/pii/S1057521923000133 .
