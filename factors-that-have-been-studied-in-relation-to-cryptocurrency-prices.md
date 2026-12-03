# Các yếu tố đã được nghiên cứu liên quan tới giá cryptocurrency: tổng quan tài liệu đến 25/11/2026

## Phạm vi và cách đọc bằng chứng

Báo cáo này chỉ trả lời một câu hỏi: **những yếu tố nào đã được nghiên cứu là có quan hệ với mức giá, lợi suất, biến động, thanh khoản hoặc quá trình hình thành giá của cryptocurrency?** Tôi không kết hợp các yếu tố, không xây feature set, không đề xuất mô hình dự báo, chiến lược giao dịch, backtest hay roadmap cho besttime-crypto v2.

Việc gọi một biến là “yếu tố ảnh hưởng đến giá” cần rất thận trọng. Literature crypto sử dụng ít nhất năm loại bằng chứng khác nhau: quan hệ đồng thời với return; khả năng dự báo return tương lai; price discovery ở tần suất cao; risk premium trong cross-section; và tác động lên volatility/liquidity nhưng không nhất thiết lên hướng giá. Chỉ các thiết kế như natural experiment, high-frequency identification, instrumental variable hoặc một số event study có kiểm soát tốt mới tiến gần hơn tới diễn giải nhân quả. VAR, Granger causality, portfolio sorts và correlation chủ yếu cho thấy quan hệ dự báo hoặc thống kê, không tự chứng minh nhân quả. Điều này đặc biệt quan trọng vì nhiều biến crypto—volume, sentiment, active addresses, hashrate, ETF flows—**cũng phản ứng ngược lại với giá**. citeturn307982view0turn699718search5turn584870search1

Tôi ưu tiên bài peer-reviewed, NBER/BIS/IMF và working paper có thiết kế rõ ràng. Working paper 2026 chưa peer review được ghi riêng. Với phần lớn bài bên dưới tôi xác minh metadata và abstract từ trang nhà xuất bản hoặc repository; những kết luận chi tiết chỉ được dùng khi abstract/full text xác nhận. Paper về macroeconomic announcements 2015–2025 của Kroner, Mohammed & Vega được đọc trực tiếp từ PDF; nhiều paper Elsevier/OUP chỉ có abstract và metadata khả dụng trong lần kiểm tra này. citeturn307982view0

Một bản đồ sơ bộ của literature như sau:

| Nhóm | Yếu tố cụ thể đã được nghiên cứu | Đại lượng kết quả chính | Loại bằng chứng nổi bật |
|---|---|---|---|
| Cung–cầu/thị trường | signed order flow, volume, liquidity, spread, depth | return, price impact, liquidity | microstructure, VAR |
| Giá quá khứ | momentum, reversal, size, market factor | future return/cross-sectional return | portfolio sorts, factor pricing |
| Derivatives | futures basis/carry, leverage, funding, liquidations, options IV/jumps | crash risk, basis, volatility, price discovery | panel, structural/econometric |
| Network/on-chain | active addresses, transaction count, network size, hashrate | price, return, expected return | VAR, IV, factor pricing |
| Supply/tokenomics | halving, unlocks, issuance | abnormal return | event study, synthetic control |
| Stablecoins | transfers, Tether flows, stablecoin routing | BTC return/volume/price alignment | event study, blockchain/microstructure |
| Macro | FOMC, yields, CPI, NFP, risk appetite | BTC/ETH return, volatility | high-frequency identification |
| Liên thị trường | equity risk, financial-market shocks | return/volatility connectedness | factor/connectedness models |
| Tổ chức | spot Bitcoin ETF/ETP flows | BTC return, fund flows | regressions; một IV working paper |
| Attention/sentiment | Google searches, Twitter/StockTwits, news sentiment | return, volatility, volume | regressions, VAR, cross-sectional sorts |
| Regulation/events | bans, securities treatment, enforcement, hacks | abnormal return, volatility | event studies |
| Market-wide factors | market, size, momentum, liquidity risk, idiosyncratic risk | cross-sectional expected returns | asset-pricing tests |

## Yếu tố nội sinh từ giao dịch, thanh khoản và cấu trúc thị trường

### Order flow và mất cân bằng mua–bán

Đây là một trong những nhóm bằng chứng trực tiếp nhất về **quá trình hình thành giá**, thay vì chỉ là correlation giữa hai chuỗi daily.

Makarov & Schoar nghiên cứu thị trường Bitcoin đa sàn và cho thấy common component của signed order flow giải thích khoảng **50% variation của returns ở tần suất 5 phút và 1 giờ, và tới khoảng 85% ở daily frequency** trong mẫu của họ. Ước lượng price pressure ở daily frequency cho thấy một net purchase tương đương 10.000 BTC liên hệ với khoảng 4% return; phần lớn tác động daily được ước lượng là permanent. Đây là contemporaneous price impact, không phải dự báo rằng order flow hôm nay sẽ làm giá ngày mai tăng một lượng cố định. citeturn702793search3

Alexander, Heck, Kaeck & Riordan dùng dữ liệu Coinbase và Binance và nhận thấy **limit-order submissions/cancellations xảy ra thường xuyên hơn market orders và tổng đóng góp của chúng cho price discovery lớn hơn**; đồng thời integration giữa các sàn có thể đứt gãy ở cực ngắn hạn. Bản peer-reviewed mới năm 2026 sử dụng full tick-by-tick order books tiếp tục cho thấy fragmentation rất rõ ở millisecond horizons nhưng các thị trường thường hội tụ ở khoảng một giây. citeturn702793search0turn702793search2

Điều này hỗ trợ một kết luận hẹp: **order flow, book activity và market depth là yếu tố của price formation ở horizon rất ngắn**. Nó không chứng minh rằng một snapshot order-book bất kỳ có predictive information bền ở horizon dài.

### Liquidity, illiquidity và liquidity risk

Liquidity có ít nhất ba vai trò khác nhau trong literature.

Brauneis et al. dùng BTC/USD order-book data trên ba sàn và tìm thấy liquidity hiện tại phụ thuộc đáng kể vào chính liquidity quá khứ, market-wide crypto liquidity, volatility và Bitcoin blockchain transaction fees. Đây chủ yếu là nghiên cứu về **determinants of liquidity**, không phải direction của BTC. citeturn115419search7

Một nghiên cứu Finance Research Letters về năm crypto vốn hóa lớn tìm thấy **volatility của liquidity có quan hệ dương với expected returns**, ngoại trừ Bitcoin; tác giả diễn giải đây là liquidity-risk premium. citeturn115419search6

Một nghiên cứu peer-reviewed 2026 trên 1.347 crypto trong 2014–2024 tiếp tục báo cáo volatility của Amihud illiquidity ratio được định giá trong cross-section: equal-weighted weekly return tăng từ khoảng 1,01% ở nhóm VOL thấp lên 2,77% ở nhóm VOL cao, và high-minus-low three-factor alpha tới khoảng 1,70%/tuần trong specification được báo cáo. Đây là **cross-sectional premium**, không có nghĩa một đồng coin trở nên illiquid hôm nay thì giá ngày mai nhất định tăng. citeturn663108search10

### Momentum và reversal

Liu, Tsyvinski & Wu tìm thấy ba factor—**crypto market, size và momentum**—giải thích phần đáng kể của cross-sectional expected crypto returns trong dữ liệu của họ; kết quả sau đó được xuất bản trên *Journal of Finance*. citeturn663108search0turn663108search13

Một nghiên cứu độc lập trên 78 cryptocurrencies cũng tìm thấy returns giảm theo size và tăng theo momentum, với momentum mạnh hơn ở small caps. citeturn663108search1

Nhưng hiệu ứng không đồng nhất theo horizon và liquidity. Zaremba et al., với hơn 3.600 crypto từ 2015–2021, báo cáo **daily reversal** trong phần lớn cross-section: coins có previous-day return thấp sau đó outperform coins có previous-day return cao. Tuy nhiên những coin lớn và thanh khoản cao lại thể hiện daily momentum. citeturn663108search3

Do đó “past return” là một yếu tố có bằng chứng mạnh trong literature, nhưng **dấu của quan hệ phụ thuộc horizon và liquidity regime**; không thể đơn giản ghi “momentum → giá tăng”.

### Market, size, volatility và jump risk

Market-wide crypto factor là một nguồn variation rất lớn. IMF ước lượng một thành phần chung giải thích khoảng **80% biến động giá trong cross-section crypto** trong nghiên cứu của họ; sensitivity của thành phần này với equity markets tăng cùng giai đoạn institutional participation gia tăng. citeturn307982view1

Literature asset-pricing cũng xem market capitalization, volatility, idiosyncratic risk và jump risk là candidate priced factors. Một nghiên cứu trên hơn 4.000 crypto 2015–2022 tìm thấy low-idiosyncratic-risk anomaly; tuy nhiên tác giả đồng thời nhấn mạnh trading frictions và margin-call risk làm các long-short paper portfolios khó khai thác thực tế. citeturn663108search11

Những kết quả này liên quan tới **expected return across coins**, không tương đương dự báo directional BTC/USD.

## Derivatives, leverage và price discovery

### Futures basis / crypto carry

Schmeling, Schrimpf & Todorov của BIS nghiên cứu BTC và ETH futures và ghi nhận carry lịch sử trung bình trên 10% annualized, có lúc tới khoảng 60%. Họ tìm thấy traditional interest-rate differentials giải thích rất ít variation của carry; thay vào đó, trend-chasing/leveraged upside demand và giới hạn arbitrage capital phù hợp hơn với dữ liệu. Đáng chú ý, **carry cao dự báo xác suất crash trong tương lai cao hơn** trong sample của nghiên cứu. citeturn115419search8

Đây là bằng chứng quan trọng vì basis không chỉ là “chi phí futures”: nó phản ánh trạng thái leverage, speculative demand và arbitrage capacity. Tuy nhiên dự báo được báo cáo là về **crash risk**, không phải một mapping cố định từ basis sang next-period return.

### Funding rates và perpetual basis

Funding được thiết kế để kéo perpetual futures về gần spot nhưng hiệu quả thực tế phụ thuộc market conditions và leverage constraints. Working paper 2026 trên 200 Binance USDT-margined perpetuals báo cáo rằng cùng một funding template không tạo cùng feedback giữa các coin; basis reversals liên hệ với directional liquidations và funding caps đi cùng persistent price gaps. Đây là working paper, chưa nên đặt ngang mức bằng chứng với một bài peer-reviewed lâu năm. citeturn702793search7

Vì vậy, literature coi funding/basis là **trạng thái của leverage và limits to arbitrage**, chứ chưa có bằng chứng đủ để gọi raw funding rate là một universal directional predictor.

### Liquidations và leverage

Nghiên cứu BitMEX của Cheng et al. báo cáo forced liquidation rất lớn trong sample của họ: daily long-liquidations/outstanding futures khoảng 3,51%, short khoảng 1,89%; các trader bị liquidated dùng leverage trung bình cực cao. Đây là evidence về cấu trúc tail risk và feedback của margin system, không phải một causal estimate rằng liquidation luôn làm giá tiếp tục theo cùng hướng. citeturn702793search6

Các case-study mới hơn về liquidation cascades năm 2025–2026 cho thấy futures, basis, mark price, liquidity và spot có thể tách nhau mạnh trong stress events. Vì các paper này là SSRN working papers/case studies với số event hạn chế, chúng hữu ích cho cơ chế microstructure nhưng bằng chứng generalizable yếu hơn. citeturn702793search10turn702793search11

### Options, implied volatility, skew và jumps

Options literature cho thấy BTC có pronounced jumps, stochastic volatility và đặc điểm implied-volatility khác equity index options. Hou et al. trong *Journal of Financial Econometrics* cho thấy jumps và cojumps quan trọng đối với việc định giá Bitcoin options và ghi nhận price jumps có quan hệ contemporaneous bất đối xứng với volatility jumps. citeturn702793search4

Loại bằng chứng này chủ yếu nói về **distribution của future returns, volatility và tail risk**, không chứng minh IV hoặc skew riêng lẻ luôn dự báo hướng spot.

### Order-flow toxicity

Một paper peer-reviewed năm 2025 sử dụng VPIN và high-frequency BTC data tìm thấy order-flow toxicity có predictive relation với future price jumps; jump size và VPIN cũng có persistence. Đây là bằng chứng về **jump/volatility risk** hơn là directional return. citeturn702793search1

## Blockchain, token supply, stablecoins và network fundamentals

### Active addresses, transaction activity và network size

Liu & Tsyvinski tìm thấy crypto returns có exposure tới **network factors** đại diện cho user adoption, trong khi production factors không có sức giải thích tương tự trong specification của họ. citeturn584870search3

Koutmos nghiên cứu BTC 2013–2017 bằng bivariate VAR giữa returns, transaction counts và unique addresses. Quan hệ là hai chiều, nhưng **return shocks giải thích transaction activity nhiều hơn chiều ngược lại**. Một transaction-activity shock tạo phản ứng BTC return khoảng +0,30% vào ngày thứ ba trong impulse-response của sample, sau đó có reversal. Do đó active addresses/transactions không nên được diễn giải đơn giản là exogenous fundamentals. citeturn699718search5

Cross-sectional literature cũng có bằng chứng rằng tỷ lệ active-addresses/network-value liên quan đến subsequent returns. Một nghiên cứu trên 652 crypto báo cáo nhóm có active-address/network-value cao hơn mang weekly returns cao hơn khoảng 2,1 percentage points so với nhóm thấp tương đương size; nhưng nguồn này là conference/working-paper evidence, không mạnh bằng peer-reviewed evidence. citeturn699718search9

Một paper về blockchain characteristics sau đó được peer review tìm thấy **network size và computing power comove với crypto prices**, và aggregate network/computing-power factors giải thích expected-return variation ít nhất ngang market/size/momentum trong specification của tác giả. citeturn663108search8turn663108search9

### Hashrate và mining cost: bằng chứng trái chiều đặc biệt quan trọng

Đây là ví dụ tốt về việc correlation dễ bị nhầm thành causal driver.

Một số valuation literature cũ tìm thấy price và cost/hashrate cùng chuyển động hoặc cointegrated. citeturn594706search0turn594706search11

Nhưng các nghiên cứu nhận dạng tốt hơn đặt nghi vấn mạnh. Shanaev et al. dùng instrumental variables trên sáu proof-of-work coins và **không tìm thấy positive causal effects của hashrate hoặc transaction count như các simple cost/Metcalfe models dự đoán**. citeturn594706search5

Fantazzini & Kolodin cũng tìm thấy chiều Granger/causality chủ yếu chạy **từ Bitcoin price tới hashrate**, với lag khoảng một đến sáu tuần, không phải ngược lại. citeturn594706search4

Kubal & Kristoufek nghiên cứu hệ nội sinh price–hashrate; còn Marthinsen & Gordon kết luận mining costs không tạo price floor và cost movements phần lớn theo sau price. citeturn594706search0turn594706search3

Vì vậy, bằng chứng hiện tại **không ủng hộ mạnh cách diễn giải “hashrate tăng → BTC price phải tăng”**. Hashrate vẫn có quan hệ kinh tế với mạng lưới, nhưng direction và causal status là tranh luận mở.

### Bitcoin halving

Halving là supply shock protocol-level có timing xác định trước, nên vấn đề nhận dạng rất khác một supply shock bất ngờ.

Một peer-reviewed event study mới báo cáo cumulative average abnormal return khoảng **−7,55% trong cửa sổ [−5,+5] quanh các halving** trong mẫu đa-crypto của họ, cùng evidence về volume và reversal; điều này không hỗ trợ câu chuyện đơn giản “halving → immediate positive return”. citeturn594706search6

Một nghiên cứu synthetic-control 2025 tìm thấy evidence về positive effect khoảng ba tháng sau halving 2024, nhưng **không thu được causal estimate robust và statistically significant cho halving 2020**. citeturn594706search8

Bằng chứng về halving vì thế mixed và bị giới hạn bởi số event BTC cực nhỏ.

### Token unlocks / vesting

Đây là một literature rất mới và chưa ổn định.

Kim (SSRN 2026) dùng **52 major Binance-listed unlock events trong 2023–2025** và báo cáo 46/52 có negative return trong 72 giờ, mean return −16,97%, đồng thời underperform BTC với tỷ lệ tương tự. Tác giả gọi nghiên cứu là preliminary và một số pattern được nhận diện post hoc. citeturn699718search4

Một nghiên cứu SSRN độc lập khác tháng 10/2026 dùng **913 scheduled cliff unlocks** lại không tìm thấy detectable three-day abnormal return sau khi điều chỉnh token-specific drift: estimate −0,14%, 95% CI từ −0,81% tới +0,53%; effect cũng không scale rõ theo unlock size hoặc illiquidity. citeturn699718search3

Vì vậy, token unlock là ví dụ điển hình nơi **bằng chứng hiện có mâu thuẫn**. Chưa thể coi scheduled unlock là một causal negative-price factor đã được thiết lập.

### Stablecoin issuance và flows

Griffin & Shams nghiên cứu Tether trong boom 2017 và tìm thấy Tether purchases tập trung sau market downturns, sau đó Bitcoin tăng đáng kể; các pattern tập trung ở một entity và phù hợp với supply-based interpretation của tác giả. Đây là một paper gây tranh luận, và identification dựa trên blockchain pattern chứ không phải randomized shock. citeturn699718search1

Ante, Fiedler & Strehle phân tích **1.587 stablecoin transfers ≥$1 triệu** từ tháng 4/2019–3/2020 và tìm thấy abnormal BTC volume và return sau một số loại large transfers; effect phụ thuộc sender/receiver là exchange, treasury hay unknown address. citeturn699718search0turn699718search8

Microstructure evidence 2026 cũng cho thấy dislocations trong USDT trading routes được điều chỉnh qua BTC legs, với price alignment chịu ảnh hưởng bởi finite order-book depth và triangular arbitrage. Đây là working-paper evidence, nhưng nó cho thấy stablecoin state có thể tham gia trực tiếp vào **price transmission**, không chỉ là aggregate stablecoin supply. citeturn699718search6

Do đó “stablecoin supply” không nên được xem là một biến duy nhất: issuance, treasury-to-exchange flow, peg dislocation và trading-route liquidity là các cơ chế khác nhau.

## Macro, thị trường truyền thống, tổ chức và dòng vốn

### Chính sách tiền tệ Mỹ

Đây là một trong những nhóm có bằng chứng nhận dạng mạnh nhất hiện nay.

Che, Copestake, Furceri & Terracciano của IMF tìm thấy Fed tightening làm giảm latent crypto factor thông qua risk-taking channel, trong khi crypto-equity correlation tăng cùng institutional participation. citeturn307982view1

Quan trọng hơn, một nghiên cứu 2026 của Kroner, Mohammed & Vega dùng minute data bao phủ hơn 90% global crypto trading activity, 2015–2025, và high-frequency event windows quanh FOMC, CPI và NFP. Họ tìm thấy contractionary monetary-policy shocks gây **immediate significant declines trong BTC và ETH**; CPI/NFP surprises làm yields tăng—ví dụ inflation cao hơn kỳ vọng hoặc employment mạnh hơn kỳ vọng—cũng gây price declines. Volatility, volume và spread tăng mạnh lúc announcement rồi thường trở về gần bình thường sau khoảng 15–30 phút. citeturn307982view0

Thiết kế narrow-window quanh timestamp công bố làm giảm đáng kể reverse causality và omitted-variable contamination, nên nhóm bằng chứng này gần với causal interpretation hơn daily correlation studies. citeturn307982view0

Literature cũ hơn đôi khi không tìm thấy phản ứng BTC đáng kể với nhiều scheduled macro announcements. Ví dụ Lyócsa et al. với sample sớm hơn tìm thấy volatility phản ứng mạnh hơn với regulation và exchange hacks, trong khi nhiều U.S. macro releases không có effect rõ; consumer-confidence announcements là một ngoại lệ. citeturn176033search3

Sự khác biệt giữa hai thế hệ kết quả phù hợp với hypothesis rằng crypto đã trở nên tích hợp hơn với traditional risk markets theo thời gian, nhưng đây là diễn giải dựa trên juxtaposition của studies, không phải một causal result tự thân. citeturn307982view0turn307982view1

### Equity markets, risk-off shocks và cross-market spillovers

IMF evidence cho thấy return/volatility spillovers giữa crypto và traditional financial assets tăng trong stress episodes; chiều truyền dẫn có thể đảo khi financial markets gặp stress. citeturn584870search4turn584870search6

Crypto vì thế không có một quan hệ cố định với equities. Liu & Tsyvinski trong sample sớm hơn thấy crypto returns ít exposure tới traditional equity/macro factors, trong khi các studies mới hơn ghi nhận integration mạnh hơn. citeturn584870search7turn307982view1

Đây là bằng chứng rõ rằng **sample period là một điều kiện của kết luận**.

### Bitcoin spot ETF / ETP flows

Sau khi U.S. spot Bitcoin ETFs xuất hiện, institutional flows trở thành một nhóm dữ liệu mới.

Oefele, trong *Economics Letters* 2025, nghiên cứu năm đầu Bitcoin spot ETP và tìm thấy quan hệ chủ yếu chạy mạnh từ **BTC price changes sang subsequent fund flows**: trung bình price move 3,4% liên hệ với khoảng 0,2% net flow trong regression của paper. Kết quả cảnh báo không được mặc định ETF flow luôn là exogenous driver. citeturn584870search1

Một SSRN working paper 2026 sử dụng five largest U.S. spot Bitcoin ETFs 1/2024–4/2025 và instrumental-variable design ước lượng $100 triệu net inflow liên quan đến khoảng **74 bps same-day BTC price impact** dưới IV, so với 53 bps OLS; tác giả cũng tìm thấy bidirectional feedback giữa flows và returns. Vì đây là working paper của một independent researcher, bằng chứng cần được xem là preliminary dù identification tốt hơn simple correlation. citeturn584870search2

Kết luận literature ở thời điểm cutoff là: ETF flows có quan hệ rất mạnh với BTC price, nhưng **endogeneity hai chiều là vấn đề trung tâm**.

## Attention, sentiment, news, regulation và sự kiện

### Google searches / investor attention

Liu & Tsyvinski là một trong những nghiên cứu nền tảng tìm thấy proxies của investor attention forecast future crypto returns. citeturn115419search5

Smales tìm thấy Google Search Volume tăng liên hệ với **higher returns, higher volatility và lower liquidity**, đặc biệt trong COVID period. citeturn176033search6

Một nghiên cứu cross-sectional 2024 báo cáo coins có abnormal Google search volume cao sau đó có higher returns, volatility và trading volume; effect mạnh hơn ở larger cryptocurrencies. citeturn176033search5

Tuy nhiên internet-search attention cũng có kết quả khác nhau theo specification. Figà-Talamanca & Patacca tìm thấy search volume chủ yếu tác động conditional variance trong khi trading-volume attention measures liên quan cả mean và variance. citeturn115419search3

Do đó attention có evidence tương đối rộng, nhưng **không phải mọi attention proxy đều mang cùng information content**.

### Social-media sentiment

Guégan & Renault dùng gần một triệu StockTwits messages 2017–2019. Sentiment có statistically significant relation với BTC returns chỉ tới khoảng **15 phút**; effect biến mất ở frequencies thấp hơn và magnitude quá nhỏ để tạo economic profit theo đánh giá của authors. citeturn176033search4

Một working paper 2024 trên Twitter tìm thấy abnormal attention của investor ticker tweets liên hệ với contemporaneous và one-day-ahead cross-sectional crypto performance, trong khi official-channel tweets không tạo cùng return predictability. citeturn115419search0

Một SSRN paper tháng 9/2026 đưa ra phản chứng mạnh cho simple sentiment-leading-price story: trên daily BTC data 2024–6/2026, text-derived sentiment không Granger-cause returns, trong khi return movement dự báo sentiment; sentiment chỉ giải thích 0,6% ten-day forecast-error variance và không cải thiện OOS forecast. Vì đây là single-author working paper, kết quả nên được coi là phản chứng preliminary chứ chưa phải consensus. citeturn115419search4

### News sentiment

News sentiment có bằng chứng mạnh hơn đối với **volatility** so với direction.

Một peer-reviewed study sử dụng 17.490 Bitcoin news articles từ 2012–2021 tìm thấy psychological và financial news sentiment cải thiện explanation/forecasting của Bitcoin volatility; effects khác nhau theo medium- và long-term horizons. citeturn176033search1

Một nghiên cứu khác trên 24.316 Bitcoin news items tìm thấy negative và positive information flows có quan hệ khác nhau với volatility dynamics. citeturn176033search2

Nghiên cứu 2026 trên 10 major crypto cũng tìm thấy news-media sentiment spillovers rộng và mạnh hơn social-media sentiment spillovers, với BTC là net sentiment transmitter nổi bật. citeturn176033search0

Vì vậy sentiment/news không nên mặc nhiên được xếp vào “direction predictor”; một phần literature phù hợp hơn với **volatility, attention và contagion**.

### Regulation

Regulation có evidence khá rõ rằng **loại sự kiện quan trọng hơn nhãn “regulation” chung**.

Auer & Claessens tìm thấy market valuations, volumes và user activity phản ứng mạnh với regulatory news; bans và securities-law treatment có adverse effects lớn nhất trong sample, trong khi news về specific legal frameworks có thể đi cùng market gains. citeturn773140search9

Chokor & Alfieri, với event study 2015–2019 trên bảy major cryptocurrencies, tìm thấy news làm tăng xác suất regulation adoption liên hệ với negative abnormal returns; magnitude khác nhau theo liquidity/information asymmetry. citeturn773140search0

MiCA evidence mới hơn lại yếu hơn nhiều. Một event study peer-reviewed 2026 kiểm tra tám implementation milestones và sau non-parametric robustness chỉ giữ được một robust effect: khoảng **+7,42% BTC supply held on exchanges** sau Council adoption; không có consistent price effect trên phần lớn indicators. citeturn773140search2

Đáng chú ý, một SSRN study 2026 trên 266 SEC/CFTC enforcement actions tìm thấy **positive BTC abnormal returns** quanh enforcement announcements, trái với simple “more regulation = lower price” story; authors diễn giải như improved-market-integrity signal. Các major altcoins không có robust response tương tự. citeturn773140search6

Bằng chứng vì thế chỉ hỗ trợ **regulatory-event heterogeneity**, không hỗ trợ một dấu giá chung.

### Exchange hacks, security events và technological events

Lyócsa et al. tìm thấy Bitcoin realized volatility và jump component phản ứng đặc biệt mạnh với **exchange hacking attacks**, mạnh hơn phần lớn scheduled macro news trong sample của họ. citeturn176033search3

Một multi-event study 2026 trên BTC, ETH, BNB, XRP, DOGE và TRX cũng báo cáo regulatory, security, technological và market-structure events có phản ứng khác nhau về return/variation; tuy nhiên event classification và relatively small event count làm causal interpretation yếu hơn high-frequency identified macro shocks. citeturn773140search5

## Danh mục yếu tố và mức độ bằng chứng hiện có

Bảng dưới đây **không phải bảng xếp hạng để xây mô hình**. “Mạnh” chỉ có nghĩa literature có nhiều bằng chứng hoặc identification tương đối tốt cho loại quan hệ được ghi, không có nghĩa factor đó luôn dự báo được giá.

| Yếu tố | Literature cho thấy gì | Đối tượng | Nature of evidence | Độ chắc hiện tại |
|---|---|---|---|---|
| Signed order flow | tác động trực tiếp lên price formation | BTC | microstructure | **Mạnh** citeturn702793search3turn702793search2 |
| Limit-order activity/cancellations | đóng góp price discovery lớn | BTC | full order book | **Mạnh ở ultra-short horizon** citeturn702793search0turn702793search2 |
| Liquidity/illiquidity | liên quan expected return và risk premium | BTC + cross-section | asset pricing | **Khá mạnh nhưng heterogeneous** citeturn115419search6turn663108search10 |
| Market factor | common variation lớn | crypto market | PCA/factor model | **Mạnh** citeturn307982view1turn663108search0 |
| Size | small coins historically different expected return | altcoins | factor pricing | **Khá mạnh** citeturn663108search0turn663108search1 |
| Momentum/reversal | tồn tại nhưng đổi dấu theo liquidity/horizon | broad crypto | sorts/factors | **Mạnh nhưng conditional** citeturn663108search3turn115419search5 |
| Futures basis/carry | leverage/attention/arbitrage scarcity; high carry predicts crash risk | BTC/ETH | BIS empirical | **Mạnh** citeturn115419search8 |
| Funding | phản ánh perp-spot feedback và leverage | altcoin/BTC perps | working paper | **Trung bình/preliminary** citeturn702793search7 |
| Liquidations | quan trọng trong stress/cascades | BTC/perps | empirical/case studies | **Mạnh về tail mechanics, yếu hơn về direction** citeturn702793search6turn702793search10 |
| Options IV/jumps | chứa thông tin volatility/tail risk | BTC | option econometrics | **Khá mạnh về volatility** citeturn702793search4 |
| Active addresses | relation với price/returns, nhưng feedback hai chiều | BTC/cross-section | VAR/factor | **Trung bình** citeturn699718search5turn699718search9 |
| Transactions/network size | relation với price/expected return | PoW/broad crypto | VAR/factor | **Mixed** citeturn584870search3turn594706search5 |
| Hashrate/mining cost | comovement nhưng causal direction thường price→hashrate | PoW/BTC | IV/system models | **Không ủng hộ simple causal-price story** citeturn594706search3turn594706search4turn594706search5 |
| Halving | abnormal returns quanh event nhưng causal evidence mixed | BTC/PoW | event/synthetic control | **Mixed** citeturn594706search6turn594706search8 |
| Token unlock | preliminary negative effect vs large-sample null evidence | altcoins | event studies | **Mâu thuẫn/yếu** citeturn699718search4turn699718search3 |
| Stablecoin transfers | một số large flows đi cùng BTC abnormal return/volume | BTC | blockchain event study | **Trung bình** citeturn699718search0 |
| Tether supply/flows | evidence lịch sử mạnh nhưng disputed/endogenous | BTC | blockchain forensic | **Trung bình/tranh luận** citeturn699718search1 |
| FOMC/yield shocks | contractionary shocks làm BTC/ETH giảm tức thời | BTC/ETH | high-frequency identification | **Rất mạnh** citeturn307982view0 |
| CPI/NFP surprises | surprises làm yields tăng → immediate price declines | BTC/ETH | high-frequency identification | **Mạnh trong sample mới** citeturn307982view0 |
| Equity/risk-off state | crypto ngày càng đồng biến với risk assets | broad/BTC/ETH | IMF/factor | **Khá mạnh, time-varying** citeturn307982view1turn584870search4 |
| ETF/ETP flows | strong BTC association, feedback hai chiều | BTC | regressions/IV WP | **Mạnh về association; causal magnitude chưa settled** citeturn584870search1turn584870search2 |
| Google attention | relation với returns/volatility/volume | BTC + cross-section | regressions/sorts | **Khá mạnh nhưng proxy-dependent** citeturn176033search5turn176033search6 |
| Social sentiment | predictive at some short horizons; many null/weak results longer-term | BTC/altcoins | regressions/Granger | **Mixed** citeturn176033search4turn115419search4 |
| News sentiment | strongest evidence for volatility | BTC + majors | HAR/VAR | **Khá mạnh cho volatility** citeturn176033search1turn176033search2 |
| Regulation | sign depends strongly on event type/era | BTC/ETH/altcoins | event studies | **Real effect, sign heterogeneous** citeturn773140search0turn773140search2turn773140search6 |
| Exchange hacks | strong volatility/jump response | BTC | event/news study | **Khá mạnh về volatility** citeturn176033search3 |

Các nhóm này cũng cho thấy một điểm quan trọng về thuật ngữ: một factor có thể **thực sự quan trọng với giá** nhưng không phải directional predictor. Order flow tham gia hình thành giá; IV phản ánh distribution/tail risk; liquidity có thể tạo risk premium; regulation tạo event response; macro shocks có causal intraday effects; network variables có thể chủ yếu phản ứng lại price. Trộn các loại quan hệ này dưới nhãn chung “yếu tố làm giá tăng/giảm” sẽ làm sai nội dung của chính các paper. citeturn307982view0turn699718search5turn594706search4

## Tài liệu gốc tiêu biểu và giới hạn của tổng quan

Các nguồn nền tảng/đại diện được xác minh trong review này gồm:

- Liu, Y. & Tsyvinski, A. (2021), **“Risks and Returns of Cryptocurrency,” Review of Financial Studies 34(6), 2689–2727**, DOI [10.1093/rfs/hhaa113](https://doi.org/10.1093/rfs/hhaa113). Network factors, momentum, investor attention. citeturn115419search5
- Liu, Y., Tsyvinski, A. & Wu, X. (2022), **“Common Risk Factors in Cryptocurrency,” Journal of Finance 77(2), 1133–1177**; NBER WP 25882, DOI [10.3386/w25882](https://doi.org/10.3386/w25882). Market, size, momentum. citeturn663108search0
- Makarov, I. & Schoar, A. (2020), **“Trading and Arbitrage in Cryptocurrency Markets,” Journal of Financial Economics**. Cross-exchange segmentation, signed order flow, price impact. citeturn702793search3
- Schmeling, M., Schrimpf, A. & Todorov, K. (2023), **“Crypto Carry,” BIS Working Paper 1087**. Futures basis, leverage demand, arbitrage constraints, crash risk. citeturn115419search8
- Che, N.X., Copestake, A., Furceri, D. & Terracciano, T. (2023), **“The Crypto Cycle and US Monetary Policy,” IMF WP/23/163**, DOI [10.5089/9798400245411.001](https://doi.org/10.5089/9798400245411.001). Monetary tightening and common crypto factor. citeturn307982view1
- Kroner, T.N., Mohammed, I.S. & Vega, C. (2026 working paper/conference manuscript), macro-news high-frequency study over 2015–2025. FOMC/CPI/NFP, BTC/ETH price discovery. Full PDF was available for this review. citeturn307982view0
- Brauneis, A., Mestel, R., Riordan, R. & Theissen, E. (2022), **“Bitcoin Unchained: Determinants of Cryptocurrency Exchange Liquidity,” Journal of Empirical Finance 69**, DOI [10.1016/j.jempfin.2022.08.004](https://doi.org/10.1016/j.jempfin.2022.08.004). citeturn115419search7
- Koutmos, D. (2018), **“Bitcoin Returns and Transaction Activity,” Economics Letters**, DOI [10.1016/j.econlet.2018.03.021](https://doi.org/10.1016/j.econlet.2018.03.021). Bidirectional BTC/network activity. citeturn699718search5
- Ante, L., Fiedler, I. & Strehle, E. (2021), **“The Impact of Transparent Money Flows: Effects of Stablecoin Transfers on the Returns and Trading Volume of Bitcoin,” Technological Forecasting & Social Change**, DOI [10.1016/j.techfore.2021.120851](https://doi.org/10.1016/j.techfore.2021.120851). citeturn699718search0
- Griffin, J.M. & Shams, A., **“Is Bitcoin Really Un-Tethered?”** Stablecoin/Tether blockchain-flow evidence; SSRN [3195066](https://ssrn.com/abstract=3195066). citeturn699718search1
- Guégan, D. & Renault, T. (2021), **“Does Investor Sentiment on Social Media Provide Robust Information for Bitcoin Returns Predictability?” Finance Research Letters**, DOI [10.1016/j.frl.2020.101494](https://doi.org/10.1016/j.frl.2020.101494). citeturn176033search4
- Figà-Talamanca, G. & Patacca, M. (2019), **“Does Market Attention Affect Bitcoin Returns and Volatility?” Decisions in Economics and Finance**, DOI [10.1007/s10203-019-00258-7](https://doi.org/10.1007/s10203-019-00258-7). citeturn115419search3
- Chokor, A. & Alfieri, E. (2021), **“Long and Short-Term Impacts of Regulation in the Cryptocurrency Market,” Quarterly Review of Economics and Finance 81**, DOI [10.1016/j.qref.2021.05.005](https://doi.org/10.1016/j.qref.2021.05.005). citeturn773140search0
- Lyócsa, Š., Molnár, P., Plíhal, T. & Širaňová, M. (2020), **“Impact of Macroeconomic News, Regulation and Hacking Exchange Markets on the Volatility of Bitcoin,” Journal of Economic Dynamics and Control 119**, DOI [10.1016/j.jedc.2020.103980](https://doi.org/10.1016/j.jedc.2020.103980). citeturn176033search3
- Kubal, J. & Kristoufek, L. (2022), **“Exploring the Relationship Between Bitcoin Price and Network’s Hashrate Within Endogenous System,” International Review of Financial Analysis 84**, DOI [10.1016/j.irfa.2022.102375](https://doi.org/10.1016/j.irfa.2022.102375). citeturn594706search0
- Shanaev, S. et al., **“The Marginal Cost of Mining, Metcalfe’s Law and Cryptocurrency Value Formation: Causal Inferences from the Instrumental Variable Approach,”** SSRN [3432431](https://ssrn.com/abstract=3432431). citeturn594706search5
- Oefele, N. (2025), **“One Year of Bitcoin Spot ETPs: A Brief Market and Fund Flow Analysis,” Economics Letters**, DOI [10.1016/j.econlet.2025.112304](https://doi.org/10.1016/j.econlet.2025.112304). citeturn584870search1
- Kim, H. (2026), **“The 72-Hour Shock?”**, SSRN [6632838](https://ssrn.com/abstract=6632838). Preliminary token-unlock evidence. citeturn699718search4
- Albiez, G. (2026), **“Does Modigliani-Miller Fail in Crypto? Token Supply Shocks, Thin Liquidity, and Market Capitalization,”** SSRN working paper. Large-sample counterevidence on token unlocks. citeturn699718search3

Phạm vi tìm kiếm bao gồm literature về price/return, volatility, microstructure, derivatives, blockchain/network, mining, tokenomics, stablecoins, macro, cross-market spillovers, ETFs, attention/sentiment, news, regulation và security events. Tôi không áp quota số paper cố định và không loại một nhóm chỉ vì dữ liệu khó lấy hoặc besttime-crypto v1 đã từng thử. Các nguồn 2026 chưa peer-reviewed được giữ lại để phản ánh frontier literature nhưng được phân biệt rõ với peer-reviewed evidence. citeturn699718search3turn699718search4turn584870search2

Giới hạn lớn nhất của review là literature crypto có **sample instability** rất cao: kết quả từ 2013–2018 có thể khác rõ 2021–2026 vì market structure, institutional participation, derivatives và regulation thay đổi. Thứ hai, nhiều bài dùng cùng hoặc gần cùng price/network datasets nên số lượng paper không đồng nghĩa số replication độc lập. Thứ ba, phần lớn nghiên cứu vẫn là observational; các bằng chứng nhân quả tương đối đáng tin cậy nhất trong tập nguồn này đến từ high-frequency macro identification, một số IV designs và event designs có counterfactual rõ, trong khi sentiment, on-chain activity, ETF flows và tokenomics thường gặp endogeneity/reverse-causality đáng kể. citeturn307982view0turn594706search5turn584870search1turn699718search5