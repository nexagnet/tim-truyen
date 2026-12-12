# Trải nghiệm đọc (đợt 3)

- **Đọc tiếp**: dải "Đọc tiếp" ở trang chủ và nút "Đọc tiếp chương X" ở trang truyện lấy từ lịch sử đọc trên máy (tài khoản đăng nhập thì lịch sử tự đồng bộ vào máy).
- **Tủ truyện** `/tu-truyen`: Đang đọc, Yêu thích, Đã đọc xong, kèm số chương chưa đọc. Trang chỉ là khung; dữ liệu lấy từ máy người đọc và `GET /api/library/lookup?ids=` (công khai, tối đa 100 truyện, không có dữ liệu riêng của người đọc).
- **Đánh giá sao**: 1 đến 5, mỗi tài khoản một lần cho mỗi truyện (gửi lại thì đổi điểm). Tổng điểm/số lượt lưu ngay trên `novels` (`rating_sum`, `rating_count`). Bảng "Đánh giá cao nhất" dùng trung bình có trọng số (điểm trước 3,5 với 5 phiếu) để một phiếu 5 sao không vượt 50 phiếu 4,8.
- **Xếp hạng 7 và 30 ngày**: bảng `novel_daily_views(novel_id, day, views)`; mỗi người đọc tính một lần mỗi truyện mỗi ngày (cùng khoá với `view_count`), cả ở trang truyện lẫn trang chương.
- **PWA**: `/manifest.webmanifest`, `/sw.js` (phục vụ ở gốc), `/offline`, biểu tượng `static/images/icon-*.png` (cắt từ `logo.png`; đổi logo thì tạo lại). Service worker: tệp tĩnh stale-while-revalidate; chương đang đọc được lưu, trang chương gợi ý 5 chương kế tiếp (trừ khi bật tiết kiệm dữ liệu); không bao giờ lưu `/api`, `/admin`, tài khoản. Đăng xuất xoá chương đã lưu. Đổi `VERSION` trong `sw.js` để xoá mọi cache cũ.
- **Thư báo chương mới (opt-in, email đã xác minh)**: người đọc bật ở `/tai-khoan`. Gửi bằng `python -m scripts.send_digest --send` chạy trên máy ở nhà (mặc định chỉ in thử, không gửi). Chỉ đọc chương đã dịch sẵn, không dịch gì.
- **Web Push**: chưa làm. Cần ký VAPID và mã hoá nội dung bằng thư viện `cryptography` (hiện không có trong `requirements.txt` ghim hash). Thêm thư viện đó là quyết định riêng; trước mắt thư email đảm nhiệm việc báo chương mới.

Migration (tự chạy khi khởi động, chỉ thêm): `novels.rating_sum/rating_count`, `users.digest_enabled/digest_sent_at`, bảng `novel_daily_views`, `novel_ratings`.
