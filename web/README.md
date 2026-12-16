# Besttime — giao diện đọc rủi ro thị trường

Ứng dụng React + TypeScript chỉ **đọc và trình bày** dữ liệu đã được Python P1/P2 tính toán. Không tự tính lãi/lỗ, giá thanh lý, các mốc biến động; không kết nối sàn, không có chức năng giao dịch.

## Khởi chạy trên máy

```bash
cd web
npm install
npm run dev
```

Mở địa chỉ Vite hiển thị trong terminal. Kiểm tra trước khi đưa lên PR:

```bash
npm run typecheck
npm test
npm run build
```

## Nạp dữ liệu

1. Đơn giản nhất, chạy `python -m pit_research.p3_field_validation --pit-root <NATIVE_PIT_ROOT>` tại thư mục repo. Lệnh tạo báo cáo JSON từ Native-PIT và không cần archive.
2. Hoặc nếu đã có hai báo cáo P2 cùng snapshot, ghép bằng `python -m pit_research.web_export --market-brief-json market.json --stress-grid-json stress.json --output report.json`.
3. Kéo thả JSON vừa tạo từ `p3_field_output/` (hoặc `report.json`) vào trang web, hoặc bấm **Chọn file báo cáo**. File được đọc trong browser, không upload.
4. Nếu muốn xuất công khai các báo cáo **không có dữ liệu riêng tư**, đặt JSON đã kiểm tra vào `web/public/data/`, rồi thêm tên file vào `web/public/data/index.json`. Không đưa báo cáo vị thế cá nhân vào thư mục này.

`index.json` mặc định rỗng, trang web không có số liệu giả. Nếu thiếu dữ liệu cho cặp đồng tiền/thời gian đã chọn, UI hiện thông báo rõ.

## Lưu ý

- Chọn đồng tiền / thời gian chỉ chuyển giữa các báo cáo **đã nạp**. Không tự tải dữ liệu từ sàn.
- Các số tiền và giá hiển thị đến từ Python. Frontend chỉ định dạng đơn vị theo tiếng Việt.
- Dữ liệu lịch sử không được gọi là dữ liệu trực tiếp.
- Số liệu thiếu hoặc dữ liệu cũ không được chuyển thành 0 hoặc kết luận đầu tư.
- Các báo cáo cá nhân không được lưu vào trình duyệt hay gửi đi; khi tải lại trang cần nạp lại file.
- Chế độ P3.2 chưa có form tính vị thế mới; chỉ xem Position Review đã được Python tính trước.
- `LIVE_TRADING: DISABLED`, `NO_VALIDATED_OPPORTUNITY` luôn phải được giữ nguyên.

## Kiến trúc

```text
P2 Python -> web_export.py -> riskContract.ts (kiểm tra) -> React (trình bày)
```

Giao diện không đọc SQLite, HAR-RV forward outcomes hoặc tài khoản sàn.
