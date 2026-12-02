---
title: "Besttime-Crypto v2 — Báo cáo lưu trữ khoa học chu kỳ G0 v2.1a"
report_date: "2026-12-02"
research_cycle: "G0_v2.1a"
cycle_status: "CLOSED — NO_CANDIDATE_FOR_T1"
archive_status: "SOURCE_RECONCILED"
source_basis: "Đã đối chiếu trực tiếp local primary artifacts, Batch 1/2 JSON, mã R03/R06, frozen manifest và Git provenance tại workspace Windows"
---

# Besttime-Crypto v2 — Báo cáo lưu trữ khoa học G0 v2.1a

**Ngày lập bản lưu trữ:** 02/12/2026

**Trạng thái chu kỳ nghiên cứu:** **CLOSED / NO_CANDIDATE_FOR_T1**

**Phạm vi:** BTCUSDT, Binance Spot và USDⓈ-M Perpetual; phát triển và quasi-OOS walk-forward, **không phải** OOS xác nhận độc lập.

**Tình trạng tài liệu này:** `SOURCE_RECONCILED`. Bản biên tập lưu trữ này đã được đối chiếu trực tiếp với primary artifacts local, nhưng vẫn độc lập với hợp đồng G0 đã đóng băng; nó **không** thay thế các JSON/run logs gốc và không sửa authoritative closure.

## 1. Tóm tắt và phán quyết

Nghiên cứu G0 v2.1a đã hoàn tất G1 cùng G2 Batch 1 và Batch 2: **144 lượt đánh giá mô hình walk-forward** (126 + 18), bảo toàn sáu primary claims C1–C6, không có candidate vượt điều kiện tiền xác nhận tại T1 (**0/6**). Do vậy T1 không được kích hoạt; G4 prospective lockbox, đánh giá kinh tế và giao dịch thật đều **không thực hiện**.

Trong phạm vi các mô hình, dữ liệu và horizon đã đăng ký, derivatives (funding, open interest, perp–spot basis) **chưa cho thấy cải thiện có căn cứ đối với hướng và lợi suất BTC**. Có tín hiệu *quasi-OOS* mức nhỏ ở dự báo realized variance: QLIKE giảm **2,17% (1d)** và **2,32% (3d)** so với HAR-RV baseline; kết quả chưa phải confirmatory, chưa được chứng minh có giá trị kinh tế.

**Phán quyết khoa học:** `DIRECTIONAL_NOT_SUPPORTED_IN_SCOPE`, `RV_EXPLORATORY_POSITIVE_UNCONFIRMED`, `REGIME_INCONCLUSIVE_LOW_POWER`, `ECONOMIC_NOT_EVALUATED`. Không thể tổng quát hóa từ thí nghiệm này thành kết luận về mọi crypto, venue, chiến lược hoặc cả 11 nhóm factor.

## 2. Quy trình và bảo vệ bằng chứng

- **Frozen authoritative contract:** `G0_CONTRACT_v2.1a_FINAL_20261202.md`.
- **Freeze commit (đã xác minh trong Git):** `f1ceda87e2adf29893b5845bc3d5d91167a1d942`.
- **T0:** `2026-12-01T19:26:25Z` (`2026-12-02T02:26:25+07:00`).
- **Contract SHA-256:** `bf131c0c07966120ab3fa6b92dbe5647f15797df7b9bbfda2bd4624ca32079bf`.
- **Batch 1 / Batch 2 / closure commits (đã xác minh):** `4d6edaf2d2aa509da6ba09bfa187f16ccc628dc8` / `5d27525800961bb755556a39272258bd992b2141` / `50569cd6fb2e24dd714eeb37b2f72c91e80e0a94`.
- **Manifest:** `6/6 PASS` khi tính lại SHA-256 trên máy local; manifest SHA-256 `edbd89daceb4aba931abe0a0bfa271f73ea461398f39c867d378ada63923d709`.
- **DEV:** 2020-12-01 → 2023-12-31; **WF_VAL:** 2024-01-01 → 2025-12-31; **8 quarterly expanding folds**; warmup từ 2020-09. H1-2026 bị burned, không dùng cho lần xác nhận độc lập.
- **Quy tắc:** preprocess within training folds, purging/embargo theo khoảng nhãn, không thay claim sau khi xem WF_VAL, không tự nâng exploratory thành confirmatory, không gia hạn lockbox để cứu power.
- **Khả năng tái lập:** lần chạy lại các số trong JSON Batch 1/2 được báo cáo khớp hoàn toàn sau khi bỏ `generated_utc`. Đây là *local computational repeatability*, **không** tương đương tái lập độc lập hoặc xác nhận phương pháp không có sai lệch.

## 3. Dữ liệu G1 và giới hạn PIT

| Nhóm/metric | G1 verdict theo báo cáo | Điều kiện cần nhớ |
|---|---|---|
| Spot OHLCV 1h/8h/1d | `USABLE` | Mask 19 giờ bảo trì; Spot close 1h làm reference price |
| Spot `taker_buy_volume` | `USABLE_PROXY` | Proxy aggressive-buy volume, không phải net investor flow |
| USDⓈ-M fundingRate | `USABLE` | Chỉ dùng sau settlement và availability |
| Perp–Spot basis | `USABLE` | Log price ratio, có giờ Spot thiếu |
| USDⓈ-M OI `sum_open_interest` | `USABLE_FOR_QUASI_OOS_WITH_ASSUMPTIONS` | Dedup/sort/zero mask và cutoff `create_time <= decision_time − 15m` |
| Mark–Index basis / long-short ratios | `INCONCLUSIVE_COVERAGE` | Không đưa vào primary model |

**OI archive:** phát hiện các lần đổi nhãn timestamp START/END, object historical được re-export, có duplicate; quy tắc `+5m` toàn kỳ là sai và đã bị bỏ. Lag 15 phút được sử dụng bảo thủ cho nghiên cứu quasi-OOS; không tự chứng minh rằng endpoint đã phát hành đúng lịch sử hoặc archive hiện tại là PIT vintage nguyên sơ. `ARCHIVE_NOT_NATIVE_VINTAGE` vẫn tồn tại.

## 4. Batch 1 — R01, R05, R04

**Tổng:** 126 WF model evaluations; 109 comparisons DM-HAC; một redundancy audit. Baseline A0 là price-only; D0 là derivatives; B0 là realized-variance benchmark.

| Kết quả | Mức cải thiện so với baseline | Test / phán quyết |
|---|---:|---|
| C1 return 1d (`A0+D0` vs `A0`) | OOS R² tương đối **+0,174%** | p_one=0,2451; `NOT_SUPPORTED_IN_SCOPE` |
| C2 direction 1d (`A0+D0` vs `A0`) | Brier **0,251115 → 0,250954** | DM=0,4651; p_one=0,32092; d_HAC=0,0172; `NOT_SUPPORTED_IN_SCOPE` |
| C4 RV 1d (`B0+D0` vs `B0`) | QLIKE **0,368047 → 0,360071** (−2,17%) | DM=2,4136; p_one=0,00790; d_HAC=0,0895; exploratory BH q≈0,1343 |
| C5 RV 3d (`B0+D0` vs `B0`) | QLIKE **0,214216 → 0,209241** (−2,32%) | DM=1,8039; p_one=0,03563; d_HAC=0,0669; exploratory BH q≈0,303 |
| C6 downside return Q0.05 1d | Pinball **0,0027572 → 0,0027357**, cải thiện **0,779777%** từ số liệu gốc không làm tròn | DM=0,7723; p_one=0,21996; d_HAC=0,0286; `NOT_SUPPORTED_IN_SCOPE` |

**C6 erratum:** phiên bản báo cáo trước từng viết “xấu hơn 0,78%” là đảo chiều sai; bản này dùng đúng “**cải thiện 0,78%, nhưng không được hỗ trợ trong phạm vi kiểm định**”. Không thay JSON/frozen contract để sửa lỗi văn xuôi.

### R04 — Horizon profile và Spot Activity

| Horizon | N | Return MSE `A0 → A0+D0` | OOS R² vs A0 / p_one | Direction Brier `A0 → A0+D0` | p_one |
|---|---:|---|---|---|---:|
| 8h | 2.181 | `0,00019853 → 0,00019923` | `−0,353%` / `0,95839` | `0,249742 → 0,250221` | `0,99473` |
| 1d | 728 | `0,00062634 → 0,00062525` | `+0,174%` / `0,24505` | `0,251115 → 0,250954` | `0,32092` |
| 3d | 726 | `0,00174420 → 0,00174698` | `−0,159%` / `0,87049` | `0,248364 → 0,248770` | `0,76751` |
| 7d | 722 | `0,00391824 → 0,00392622` | `−0,204%` / `0,86256` | `0,250216 → 0,250438` | `0,60903` |

Không có horizon return/direction nào được hỗ trợ; tại 8h, 3d và 7d, `A0+D0` làm xấu cả MSE lẫn Brier. Ở realized variance 7d, `B0+D0` giảm QLIKE `0,151390 → 0,147955` (`−2,27%`, DM=1,4996, p_one=0,06686, d_HAC=0,0558), chỉ là diagnostic. `B0_Funding` đạt `0,147858` (p_one=0,00298), nhưng không được dùng để thay C4/C5 đã khóa.

| Horizon | Return MSE `A1 → A1+SpotAct` / p_one | Direction Brier `A1 → A1+SpotAct` / p_one |
|---|---|---|
| 8h | `0,00019837 → 0,00019838` / `0,51974` | `0,249735 → 0,249872` / `0,82385` |
| 1d | `0,00062781 → 0,00062704` / `0,36019` | `0,251275 → 0,251770` / `0,92921` |
| 3d | `0,00174578 → 0,00175704` / `0,75287` | `0,248630 → 0,248704` / `0,52989` |
| 7d | `0,00392240 → 0,00394688` / `0,97568` | `0,250318 → 0,252253` / `0,95495` |

Spot Activity (`A1_SpotAct` so với `A1`) không được hỗ trợ ở bất kỳ horizon nào; cải thiện MSE nhỏ tại 1d không đi kèm bằng chứng kiểm định và Brier xấu hơn.

**R05:** condition number A0+D0≈7,40; VIF funding≈2,35, basis≈2,51, ΔOI≈1,09; không loại các biến dành cho tương tác đã đăng ký. Việc không loại biến không tự chứng minh mọi feature độc lập hay có predictive edge.

## 5. Batch 2 — R02, R03, R06

**Tổng:** 18 WF model evaluations; sáu tương tác I1–I6, một regime power gate và phép thử late fusion cố định 0,5/0,5. Không thêm rescue variants.

| ID | Tương tác/target | Δ loss so với comparator | p một phía | Kết luận |
|---|---|---:|---:|---|
| I1 | Funding × ΔOI, return 1d | Giảm 0,56% | 0,1244 | Không được hỗ trợ |
| I2 / **C3** | Basis × ΔOI, return 1d | Giảm 0,30% | 0,3119 | Không được hỗ trợ; C3 không được đổi |
| I3 | ΔOI × prior return, return 1d | Tăng 0,65% | 0,9821 | Kém comparator |
| I4 | Funding × lagged RV, RV 3d | Giảm 0,49% | 0,0225 | Chỉ exploratory; q≈0,135 |
| I5 | Spot/Perp volume ratio × basis, return 3d | Tăng 0,18% | 0,5731 | Kém comparator |
| I6 | Funding residual × ΔOI, return 1d | Giảm 0,13% | 0,2324 | Không được hỗ trợ |

### R03 — Regime audit

Định nghĩa `HIGH_VOL = 1[RV_7d > Q_0.70_train]`, ngưỡng khóa: tối thiểu 15 independent episodes **mỗi trạng thái**, `N_eff >= 150` mỗi trạng thái.

- HIGH_VOL: **109/728** ngày, **14 episodes**, `N_eff≈104–109`.
- LOW_VOL: **619/728** ngày, **12 episodes**, `N_eff≈608–619`.
- Không đạt episode/power floor; **không** chạy formal regime tests; verdict `INCONCLUSIVE_LOW_POWER`.

**Đối chiếu implementation:** `run_r03_causal_regime` tạo nhãn riêng cho từng fold bằng `RV_7d(t) > Q_0.70` tính trên training history, rồi nối tám mảng nhãn và timestamp thành một chuỗi WF_VAL trước khi đếm ([`g2_batch2_r02_r03_r06.py`, dòng 388–444](g2_batch2_r02_r03_r06.py#L388-L444)). Fold boundaries **không** reset episode counter. Training cutoff là `q_start − 1d horizon − 7d embargo`; embargo chỉ giới hạn training rows, không loại ngày validation.

Hàm `count_episodes(state_bool, ts_index, min_sep_days=7)` ([dòng 338–371](g2_batch2_r02_r03_r06.py#L338-L371)) trước tiên đếm các run `True` liên tiếp trong chuỗi quan sát, sau đó gộp hai run cùng trạng thái nếu khoảng cách lịch từ cuối run trước đến đầu run sau **nhỏ hơn 7 ngày**. Không có `min_length`. Dữ liệu required columns đã qua `.dropna()` trước khi chia fold, nên ngày missing bị loại khỏi `ts_index` và bản thân khoảng trống timestamp không tự tách một run nếu hai quan sát còn lại đều `True`. JSON khớp đúng quy tắc: HIGH_VOL `15 raw runs → 14 merged episodes`; LOW_VOL `16 raw runs → 12 merged episodes`. Vì phép gộp được thực hiện riêng cho mỗi trạng thái qua các đoạn của trạng thái đối diện, 14/12 không cần chênh tối đa một như số maximal raw runs. `EPISODE_COUNT_UNRECONCILED` không còn áp dụng; verdict vẫn `INCONCLUSIVE_LOW_POWER`.

### R06 — Late Fusion (không phải primary claim)

| Comparator / model | Trường nguồn / MSE return 1d | R² so với zero-return từ số lưu trong artifact |
|---|---:|---:|
| A0 price-only | `A0_mse` / `0,00062634` | **−0,842040862%** |
| D0 derivatives-only | `D0_only_mse` / `0,00061968` | **+0,230232970%** |
| Early `A0+D0` | `Early_A0_D0_mse` / `0,00062525` | **−0,666548598%** |
| Late fusion 0,5/0,5 | `LateFusion_05_05_mse` / `0,00062195` | **−0,135241745%** |
| Zero-return benchmark | không có field Batch 2 JSON / `0,00062111` | **0%** |

Mapping trên khớp mã tạo forecast/output tại [`run_r06_fixed_late_fusion`, dòng 533–602](g2_batch2_r02_r03_r06.py#L533-L602). Công thức là `R²_0 = 1 − MSE_model/MSE_zero`. Batch 2 JSON chỉ lưu MSE đã `round(..., 8)` và không phát hành `zero_mse`; `0,00062111` được ghi trong Batch 2 narrative và nhất quán với Batch 1 JSON (`A0_mse=0,00062634`, `oos_r2_vs_zero=−0,00842`). Vì vậy các chữ số R² trên là phép tính chính xác **theo độ chính xác được lưu trong artifact**, không phải pre-round internal precision.

Late fusion cải thiện khoảng **0,701% so với A0** (p_one=0,01675), nhưng không vượt zero-return. **D0 có MSE thấp hơn zero-return khoảng 0,230%**, song code/JSON chỉ có DM-HAC `D0 vs A0` (p_one=0,05180), **không có** kiểm định trực tiếp `D0 vs Zero`. Do đó không suy ra statistical significance hay directional edge từ thứ hạng MSE. “Variance shrinkage” cũng không phải cơ chế đã được kiểm chứng; đây chỉ là một diễn giải khả dĩ. R06 không được dùng thay C3.

## 6. Candidate survival, power và quyết định T1

| Claim | Comparator; target/horizon/loss | Loss `comparator → candidate`; p_one | d_HAC | 80% MDE trong G4 180 ngày, Holm M=6 | Phán quyết |
|---|---|---|---:|---:|---|
| C1 | `A0+D0` vs `A0`; return 1d/MSE | `0,00062634 → 0,00062525`; `0,24505` | 0,0256 | 0,241 | `NOT_SUPPORTED_IN_SCOPE`; không đủ điều kiện T1 |
| C2 | `A0+D0` vs `A0`; direction 1d/Brier | `0,251115 → 0,250954`; `0,32092` | 0,0172 | 0,241 | `NOT_SUPPORTED_IN_SCOPE`; không đủ điều kiện T1 |
| C3 | I2 vs additive `A0+Basis+ΔOI`; return 1d/MSE | `0,00062552 → 0,00062362`; `0,31191` | 0,0182 | 0,241 | `NOT_SUPPORTED_IN_SCOPE`; không đổi claim |
| C4 | `B0+D0` vs `B0`; RV 1d/QLIKE | `0,368047 → 0,360071`; `0,00790` | 0,0895 | 0,241 | `INCONCLUSIVE_LOW_POWER` cho thiết kế G4; không đủ điều kiện T1 |
| C5 | `B0+D0` vs `B0`; RV 3d/QLIKE | `0,214216 → 0,209241`; `0,03563` | 0,0669 | 0,418 | `INCONCLUSIVE_LOW_POWER` cho thiết kế G4; không đủ điều kiện T1 |
| C6 | `B0+D0` vs `B0`; Q0.05 1d/Pinball | `0,0027572 → 0,0027357`; `0,21996` | 0,0286 | 0,241 | `NOT_SUPPORTED_IN_SCOPE`; không đủ điều kiện T1 |

C4 cần ước tính ~**1.307** ngày và C5 ~**2.340** blocks 3 ngày để có 80% power dưới quy ước M=6 và effect quan sát. Đây là *scenario-based sample size calculations*, không phải số mẫu cần chắc chắn trong tự nhiên: hiệu ứng quan sát có thể bị selection noise/winner's curse; cấu trúc serial dependence và phương sai out-of-sample có thể thay đổi. 180 ngày là stopping rule đăng ký trước, **không thể** được kéo dài sau khi xem kết quả.

`CANDIDATE_SURVIVAL=0/6`, `T1_CANDIDATE_SEAL=NOT_STARTED`, `G4_LOCKBOX=NOT_STARTED`, `ECONOMIC=NOT_EVALUATED`, `LIVE/REAL_ORDERS=NOT_AUTHORIZED`. **Research cycle closed: NO_CANDIDATE_FOR_T1.**

## 7. Cấu trúc kết luận khoa học

**Được quan sát trong phạm vi này:** (a) các forecast variants đã đăng ký không thể hiện cải thiện có hỗ trợ đáng tin cậy cho hướng/return; (b) nhóm derivatives cho mức giảm QLIKE nhỏ ở RV 1d/3d trong quasi-OOS; (c) một late fusion đơn giản thắng baseline A0 yếu nhưng chưa thắng zero-return, trong khi D0-only có MSE hơi thấp hơn zero-return; (d) regime power floor không đạt.

**Chưa được chứng minh:** quan hệ nhân quả funding/OI→RV; ưu thế đầu tư; hiệu quả kinh tế; tính tổng quát qua venue, asset hoặc giai đoạn; PIT-native availability của OI archive; khả năng xác nhận effect nhỏ trong prospective lockbox 180 ngày.

## 8. Provenance, kiểm soát phiên bản và reconciliation

| Primary artifact | SHA-256 đã tính local |
|---|---|
| `G0_CONTRACT_v2.1a_FINAL_20261202.md` | `bf131c0c07966120ab3fa6b92dbe5647f15797df7b9bbfda2bd4624ca32079bf` |
| `G0_FREEZE_MANIFEST_20261202.sha256` | `edbd89daceb4aba931abe0a0bfa271f73ea461398f39c867d378ada63923d709` |
| `G1_DATA_PIT_VERDICT_20261202.md` | `7568286e78bfdae1c9eceac7151407b13422fb211ed94eafa952f2f577fac351` |
| `g2_batch1_r01_r05_r04_20261202.json` | `7e5bffb92dacfdd77dcf45061bd08dbf471608c0d021557eaa882a0e1d8e24c9` |
| `G2_BATCH1_RESULTS_20261202.md` | `b7648bc34830cf62531e26e11653b55cc1c5d6a6d0634f3e8e37d6254797d2f9` |
| `g2_batch2_r02_r03_r06.py` | `01834158dd4c4c9ddc746a6a303dba1ee879010ad3203820e887e7c16c01f62a` |
| `g2_batch2_r02_r03_r06_20261202.json` | `837ff671c07751d0aa2f0ceec096993457f92daa9a255029ba675e968e086b05` |
| `G2_BATCH2_AND_CANDIDATE_SURVIVAL_20261202.md` | `6f0f1bb610bf3114e4dff404f061610f68b804dc90d42424562b270d67c926fb` |
| `G0_V2.1A_RESEARCH_CYCLE_CLOSURE_20261202.md` | `145df1d3760b029f3d871b209f94c850684e7cfd19947ca593aff7de82cc54e8` |

**Reconciliation result:** `19/19` applicable checklist items PASS; nhánh điều kiện “nếu R03 không giải thích được” là `N/A`. Không còn finding chưa giải thích có ảnh hưởng đến kết luận.

- [x] Batch 1 JSON/report: C2, C4, C5, C6 và R04/Spot Activity khớp.
- [x] R03: hàm, chuỗi đếm, quy tắc merge, missing/fold/embargo và 14/12 khớp code + JSON.
- [x] R06: mapping model, R² theo độ chính xác artifact, absence của `D0 vs Zero` test và giới hạn diễn giải đã ghi rõ.
- [x] C1–C6: target, horizon, comparator, loss, p-value, d_HAC, power verdict và 0/6 khớp.
- [x] 144 evaluations, commit provenance và frozen manifest `6/6 PASS` đã xác minh.
- [x] Frozen G0, JSON, closure verdict và primary evidence không bị sửa trong reconciliation.

**Giới hạn độ phân giải còn lại (không ảnh hưởng phán quyết):** Batch 2 JSON làm tròn return MSE ở 8 chữ số thập phân và không lưu `zero_mse` hay forecast/loss vector. Vì vậy không thể phục hồi pre-round internal precision hoặc thực hiện hậu kiểm `D0 vs Zero` từ artifact này. Các dấu, thứ hạng và giá trị R² làm tròn đều khớp bằng chứng hiện có; không có statistical-significance claim nào được suy ra từ chúng.

**Nguyên tắc phân tách:** báo cáo này mô tả **những gì đã được làm và chưa làm**; các bài báo và giả thuyết giải thích funding/OI→future RV được lưu trong một *literature note* riêng, không trộn với kết quả thực nghiệm v2.1a.
