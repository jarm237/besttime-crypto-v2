# P3 — Web-first và Native-PIT-first

Ứng dụng đã triển khai React + TypeScript trên nhánh `feat/p3-product-delivery`. Giao diện chỉ đọc các file JSON do Python P1/P2 tính sẵn, không có API sàn hoặc khả năng đặt lệnh. **PR #3 vẫn là Draft**, chưa merge và chưa hoàn tất kiểm thử dữ liệu thật.

## Tạo báo cáo từ Native-PIT (không cần archive)

~~~powershell
$pitRoot = "D:\YOUR_NATIVE_PIT_ROOT"  # Thư mục chứa manifest.db
python -m pit_research.p3_field_validation --pit-root "$pitRoot"
~~~

Lệnh mặc định lấy thời điểm UTC khi chạy, kiểm tra BTC, ETH và dữ liệu cũ, rồi lưu các JSON tại `p3_field_output/` (được Git bỏ qua). Không có tham số vị thế thì FT-02 là NOT_RUN; muốn kiểm tra vị thế cần truyền rõ thông số giả định, xem hướng dẫn `P3_FIELD_VALIDATION_REPORT.md`.

Archive ZIP là **tùy chọn** (thêm `--exports-root`), chỉ bổ sung dữ liệu lịch sử, không được thay thế giá Native-PIT khi quá hạn hoặc thiếu dữ liệu. Chỉ dùng `--mode historical` để chạy replay từ archive riêng, không coi kết quả là thị trường hiện tại.

## Xem trên React

~~~bash
cd web
npm install
npm run dev
~~~

Mở giao diện Vite, nạp `p3_field_output/FT-01-BTC-full.json` hoặc một file P3 hợp lệ. File người dùng chỉ ở bộ nhớ trình duyệt, không được upload lên máy chủ. Không commit báo cáo vị thế cá nhân hoặc đưa chúng vào `web/public/data/`.

## Kiểm thử

~~~bash
python -m pytest -q tests/
cd web
npm run typecheck
npm test
npm run build
~~~

Bộ xuất JSON: `pit_research/web_export.py`. Hợp đồng TypeScript: `web/src/types/riskContract.ts`. Bộ đọc nến Native-PIT: `pit_research/native_pit_bars.py`.

Đây là code đã xây dựng và kiểm thử tự động; **FT-01..FT-04 với dữ liệu trên máy thật và kiểm tra bằng mắt chưa được thực hiện**, không được coi PR là `P3_ACCEPTANCE_PASS` chỉ vì CI xanh.
