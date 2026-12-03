---
title: "Funding, Open Interest và future Realized Variance — Literature & Mechanism Note"
date: "2026-12-02"
status: "EXPLORATORY_LITERATURE_REVIEW_NOT_A_NEW_G0_OR_MODEL_TEST"
linked_cycle: "G0_v2.1a_CLOSED"
---

# Funding / Open Interest và future Realized Variance: bằng chứng và cơ chế cạnh tranh

**Mục đích:** giải thích và phản biện tín hiệu quasi-OOS v2.1a mà không mở lại validation, không chọn feature/target mới để tạo confirmatory claims và không đề xuất triển khai một bot giao dịch.

## 1. Dữ kiện cần giải thích

Trong chu kỳ v2.1a đã đóng, thêm nhóm derivatives (funding/OI/perp–spot basis) vào baseline HAR-RV ghi nhận QLIKE giảm khoảng **2,17% ở RV 1d** và **2,32% ở RV 3d** trên WF 2024–2025. Việc cải thiện hướng/lợi suất BTC không được hỗ trợ trong phạm vi thí nghiệm. Đây là **quan sát dự báo**, không phải bằng chứng cơ chế nhân quả và cũng chưa xác nhận độc lập.

Câu hỏi: *Funding/OI chứa thông tin đi trước biến động tương lai, hay chỉ biểu diễn những trạng thái mà biến giá và HAR-RV chưa tóm tắt đủ?*

## 2. Nghiên cứu công khai liên quan

| Nguồn | Nội dung tìm được | Giới hạn đối với v2.1a |
|---|---|---|
| Corsi (2009), *A Simple Approximate Long-Memory Model of Realized Volatility*, J. Financial Econometrics. DOI: https://doi.org/10.1093/jjfinec/nbp001 | HAR-RV mô tả persistence/cascade của volatility qua nhiều horizon | Là cơ sở cho benchmark, không xác nhận incremental funding/OI |
| Da-Hea Kim (2026), *Perpetual futures as predictors of Bitcoin volatility*, Journal of Empirical Finance. https://www.sciencedirect.com/science/article/pii/S0927539826000939 | Nghiên cứu liệu thông tin perpetual (đặc biệt funding-based measures) cải thiện forecast spot volatility; abstract báo cáo lợi ích mạnh hơn từ funding-based predictors so với perp volatility features | Nghiên cứu bên ngoài có target/data/construction khác; không tái lập trực tiếp C4/C5; cần toàn văn để kiểm tra split, PIT, loss |
| *The impacts of futures trading on volatility and volatility asymmetry of Bitcoin returns* (2023). https://www.sciencedirect.com/science/article/pii/S1057521923000133 | Abstract ghi nhận dài hạn volatility **đồng biến với unexpected futures trading volume nhưng nghịch biến với unexpected open interest** | Bác bỏ việc mặc định mọi OI cao đều báo hiệu volatility cao; khác hợp đồng và chế độ dữ liệu có thể cho dấu khác |
| Ruan & Streltsov (2024 draft), *Perpetual Contracts and Market Quality: Evidence from Cryptocurrencies*. https://qihongruan.github.io/papers/perpetuals-compressed.pdf | Nghiên cứu với thay đổi việc niêm yết/ngừng giao dịch perpetual; mô tả tăng spot volume đồng thời widening spreads, hiệu ứng tập trung tại funding windows | Cơ chế market quality/information channel, không phải bằng chứng causal trực tiếp funding→next-day RV của BTC |
| *Liquidation, leverage and optimal margin in bitcoin futures markets* (2021). https://arxiv.org/abs/2102.04591 | Nghiên cứu liquidations/đòn bẩy trên BitMEX, nêu cơ chế rủi ro vị thế có đòn bẩy | Chứng minh liquidation tồn tại không đồng nghĩa funding/OI đo được độ mong manh hoặc dự báo thời điểm shock |
| *Bitcoin price volatility transmission between spot and futures markets* (2024). https://www.sciencedirect.com/science/article/pii/S1057521924001832 | Tác giả nghiên cứu volatility spillovers giữa futures và spot, có bất đối xứng theo sự kiện | Spillover không tự động có tính dự báo ex ante tại mọi venue/horizon |

## 3. Các cơ chế cạnh tranh (không mặc định cơ chế nào đúng)

### H1 — Leverage fragility / liquidation amplification

OI và funding có thể cùng phản ánh mức độ tham gia đòn bẩy và sự lệch vị thế, tạo điều kiện khuếch đại khi có shock. Khi vị thế bị buộc thanh lý, khối lượng bán/mua cưỡng bức có thể tác động giá và realized variance. **Nhưng OI tổng không đo gross leverage, đòn bẩy của từng tài khoản, collateral buffer hay long/short imbalance; funding không phải causal direction label.** Dấu của mối quan hệ có thể thay đổi.

### H2 — Risk-expectation / reverse causality

Khi trader **dự đoán** sắp có biến động, họ tái định vị, phòng hộ và thay đổi basis/funding/OI. Vì vậy derivatives có thể là *sensor* về kỳ vọng rủi ro, không phải nguồn gây ra risk. Một mối tương quan lead-lag có thể tồn tại dù không có causal leverage cascade.

### H3 — Liquidity / arbitrage / information channel

Funding windows và spread có thể đồng biến với market-making risk, sự chuyển dịch giao dịch giữa spot/perp và chi phí arbitrage; tín hiệu funding có thể mang thông tin về friction và adverse selection. Đặc biệt, cơ chế khiến spread mở rộng không cần xảy ra liquidation cascade.

### H4 — Proxy insufficiency in HAR-RV

HAR-RV chủ yếu tổng hợp persistence của RV; các biến khác có thể phản ánh volatility-of-volatility, jump risk, tin tức, cơ chế funding-time, hoặc nonlinearity còn thiếu. Nếu thêm dữ liệu derivatives giúp QLIKE, đó **chưa đủ để kết luận giá trị mới độc lập so với một price-only benchmark mạnh hơn** (ví dụ cùng điều kiện nhưng bổ sung jump/overnight/tail-state; chỉ là ý tưởng lý thuyết, không mở lại G2 này).

### H5 — Data/measurement artifact

OI historical `ARCHIVE_NOT_NATIVE_VINTAGE`, các lần đổi quy ước timestamp, đồng bộ settlement, revisions và log of OI tạo đường rò rỉ/sai đo lường tiềm tàng. Lag `T−15m` bảo thủ giảm rủi ro nhìn trước do interval labels, nhưng không chứng minh bản dữ liệu đã tồn tại đúng thời điểm lịch sử. Dấu hiệu cải thiện QLIKE nhỏ có thể không bền khi đo bằng nguồn PIT-native tương lai.

## 4. Điều gì phân biệt những cơ chế này về lý thuyết?

| Quan sát/kiểm tra cần tìm trong literature | Fragility | Risk-expectation | Liquidity/information | Benchmark misspecification | Measurement |
|---|---|---|---|---|---|
| Bằng chứng liquidation/margin shocks sau khi funding/OI lệch | Phù hợp hơn nếu thấy cascade | Có thể đồng diễn | Không đủ | Không đủ | Không đủ |
| Funding/OI đổi **trước** implied volatility / order-flow stress | Có thể | Cũng có thể | Có thể | Có thể | Cần timestamp đúng |
| Relation tồn tại sau khi conditioning on spot volatility, jumps, volume, spreads | Củng cố incremental content | Vẫn có thể | Vẫn có thể | Yếu đi nếu proxy | Cần đối chiếu vendor |
| Dấu và cường độ không ổn định giữa regimes/venues | Có thể | Có thể | Có thể | Có thể | Có thể |
| Kết quả chỉ xuất hiện với archive mới, không có as-of feed | Không xác nhận | Không xác nhận | Không xác nhận | Không xác nhận | Gợi ý mạnh lỗi measurement |

**Cảnh báo nhân quả:** không có phép kiểm định lead-lag/granger hay ablation đơn lẻ nào tách chắc chắn H1 khỏi H2/H3. Các chứng cứ phân biệt cần thiết kế nhận dạng causal hoặc natural experiment có giả định riêng.

## 5. Kết luận nghiên cứu tài liệu (không phải phán quyết G2)

1. Có cơ sở học thuật trực tiếp cho câu hỏi **funding-based measures có khả năng bổ sung dự báo spot volatility**. Điều này làm phát hiện C4/C5 đáng được diễn giải sâu, **không** biến chúng thành confirmatory results.
2. Không có căn cứ để mặc định `OI↑ ⇒ future RV↑`: bằng chứng published khác cho dấu âm giữa unexpected OI và volatility ở một số thiết kế.
3. Leverage fragility chỉ là **một** cơ chế hợp lý. Funding/OI cũng có thể đo kỳ vọng rủi ro, frictions, arbitrage, hoặc shortcomings của HAR-RV.
4. Nghiên cứu khoa học tiếp theo ở thời điểm này nên là *review/causal identification mapping*, không train hay thay đổi frozen G0. Việc kiểm định mới đòi hỏi một hợp đồng độc lập và outcomes chưa bị dùng để lựa chọn mô hình.
5. Không thể suy ra economic value ở volatility targeting, sizing hay options pricing từ mức giảm 2% QLIKE khi chưa có policy và cost model phù hợp.

## 6. Provenance của tài liệu

Phần **số liệu v2.1a** dựa trên các bản báo cáo user đã cung cấp trong hội thoại; không kiểm thử source JSON từ máy local. Phần **cơ chế và literature** dựa trên các đường dẫn và abstract/working-paper text công khai có ghi ngay bên trên. Các kết luận của bài báo được gán cho tác giả, không coi là kết quả tái lập của besttime-crypto. Cần kiểm tra toàn văn (sample, model, PIT, target, benchmark) trước khi dùng làm bằng chứng quyết định thiết kế một G0 mới.
