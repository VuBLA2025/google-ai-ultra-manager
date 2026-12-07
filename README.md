# Google AI Ultra Manager

Công cụ giao diện desktop (Tkinter) kết hợp lõi **Ultra one-shot stack** (`ULTRA\免费区`) với quy trình quản lý trực quan theo kiểu `Pro Trial Manager`: quét danh sách Pro Trial miễn phí và gói Google AI Ultra qua Billing 9.1.0, tùy chọn chế độ, sắp xếp thứ tự đăng ký và mở Play Checkout một lần.

**Cần hỗ trợ liên hệ:** Tele [@vubla1205](https://t.me/vubla1205)

## Chức năng chính

- **Chọn thiết bị, kiểm tra môi trường & xóa tài khoản**: Tự nhận diện giả lập (MuMu, LDPlayer, BlueStacks, Android SDK), hiển thị serial + email Google đang đăng nhập, kiểm tra nhanh Python / Frida / ADB / Root / Play Store / Google One / `module_910.apk`, và nút **Xóa tài khoản** đăng xuất nhanh tài khoản Google trên giả lập.
- **3 chế độ quét**:
  - `Ultra 30 TB + Pro Trial (g1.ai.pro)`
  - `Ultra 20 TB + Pro Trial (g1.20tb.v2)`
  - `Chỉ Pro Trial ($0)`
- **Tùy biến & tự co giãn danh sách**:
  - Tự động lọc bỏ gói 15/18 tháng gây lỗi Play (có thể tắt nếu muốn kiểm tra).
  - Tự động đặt Ultra ở dòng cuối cùng để Google Play nhận tier Ultra làm gói hiệu lực chính.
  - Tự động giãn chiều cao bảng và cửa sổ theo số lượng gói (chuyển sang hàng gọn khi có từ 9 gói trở lên và chỉ hiện thanh cuộn khi vượt màn hình).
  - Kéo thả (`⋮⋮`) hoặc nhấn `Alt+Up` / `Alt+Down` để sắp xếp thứ tự, tick/bỏ tick từng gói, nút `Chỉ chọn Pro` / `Đẩy Ultra xuống cuối`.
  - Hỗ trợ nhập thêm SKU tùy chỉnh, cửa sổ **Hàng đợi Google One** cho link mời web, và nút **Donate (QR)** ở góc trên phải.
- **An toàn thanh toán**: Công cụ chỉ gửi giỏ hàng và mở màn hình Play Checkout; hộp thoại xác nhận hiện trước khi mở đơn có Ultra, người dùng tự kiểm tra giá và bấm **Đăng ký** trên giả lập.

## Cách chạy

1. Khởi động giả lập (đã bật **Root** và **ADB debugging**, đã đăng nhập tài khoản Google và cài Google One + Play Store).
2. Chạy `start_ultra_gui.bat` (nếu thiếu `.venv` hoặc `frida`, chạy `setup.bat` trước).
3. Trên giao diện:
   - Chọn thiết bị và (tùy chọn) bấm **Kiểm tra môi trường**.
   - Chọn chế độ (`Ultra 30 TB`, `Ultra 20 TB`, hoặc `Chỉ Pro Trial`).
   - Bấm **Quét gói**.
   - Tick chọn và sắp xếp thứ tự gói, rồi bấm **Mở thanh toán**.
   - Tự bấm **Đăng ký** (2 lần nếu có màn hình xác nhận cuối) trên giả lập và giữ kết nối mạng ổn định trong 15 giây xử lý.
   - Sau khi xong hoặc hủy trên Play, bấm **Kết thúc phiên** để giải phóng kết nối Frida.

## Chạy bằng dòng lệnh / Test

- Quét nhanh CLI: `scan_ultra.bat` (hoặc `python ultra_core.py --scan --mode ultra_30tb`)
- Kiểm tra môi trường CLI: `python ultra_core.py --env`
- Xóa tài khoản Google trên thiết bị qua CLI: `python ultra_core.py --remove-account`
- Chạy unit test: `python -m unittest discover -v`

## Hỗ trợ

- Cần hỗ trợ liên hệ: Tele [@vubla1205](https://t.me/vubla1205)
