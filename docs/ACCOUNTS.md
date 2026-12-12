# Tài khoản người đọc: Google, email, TOTP admin

Mọi tính năng dưới đây tắt cho tới khi đặt biến môi trường tương ứng; tắt thì web chạy như cũ.

## Đăng nhập Google
Biến: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (tuỳ chọn `GOOGLE_REDIRECT_URI`).
Bước người dùng phải làm (mình không tạo OAuth client thật):
1. Google Cloud Console > APIs & Services > Credentials > Create OAuth client ID (Web application).
2. Authorized redirect URI: `https://<tên miền>/dang-nhap/google/callback` (hoặc đúng giá trị `GOOGLE_REDIRECT_URI`).
3. Màn hình đồng ý OAuth: loại External, scope `openid email profile`.
4. Đặt hai biến trên Render rồi redeploy.

Mã: `app/google_oauth.py`. Luồng code của Google, kiểm `state`, `nonce`, `iss`, `aud`, `exp`, chỉ nhận email đã xác minh. Không tự gộp theo email: lần đầu đăng nhập Google luôn tạo tài khoản mới (tên `g_xxxxxxxxxx`), tài khoản mật khẩu cũ liên kết bằng nút "Liên kết Google" ở `/tai-khoan`.

## Email và quên mật khẩu
Biến: `MAIL_FROM` cùng một trong `RESEND_API_KEY` hoặc `BREVO_API_KEY` (gói miễn phí đều đủ). Địa chỉ gửi phải thuộc tên miền đã xác minh ở nhà cung cấp.
- Email là tuỳ chọn, duy nhất, phải xác minh (mã một lần 30 phút) trước khi dùng để đặt lại mật khẩu.
- Mã đặt lại lưu dạng băm, dùng một lần, hết hạn 30 phút; đặt lại xong mọi thiết bị bị đăng xuất. Câu trả lời của `/api/user/password/forgot` luôn giống nhau dù email có hay không.
- Chưa đặt khoá email thì trang `/quen-mat-khau` báo tính năng chưa bật.

## Admin xác thực 2 bước
```
python -m app.totp new
```
In ra `ADMIN_TOTP_SECRET=...` và địa chỉ `otpauth://`. Cách thêm vào Google Authenticator: "+" > "Nhập khoá thiết lập" > dán khoá (loại theo thời gian), hoặc tạo mã QR từ địa chỉ otpauth bằng công cụ bất kỳ rồi quét. Đặt biến trên Render; đăng nhập admin sẽ hỏi thêm mã 6 số. Đổi khoá làm mọi phiên admin cũ hết hiệu lực. Mất điện thoại: xoá biến `ADMIN_TOTP_SECRET` trên Render để đăng nhập lại bằng mật khẩu, rồi tạo khoá mới.

## Hồ sơ
`/tai-khoan`: đổi tên hiển thị và biểu tượng, thêm/đổi email, đổi mật khẩu (các thiết bị khác bị đăng xuất), đăng xuất mọi thiết bị, xoá tài khoản (xoá dữ liệu đồng bộ; bình luận giữ lại với tên "Người dùng đã xoá").

## Migration
Chỉ thêm cột/bảng, chạy tự động khi web khởi động (`migrate_comments`, `migrate_accounts`, `create_all`): `users.email`, `users.email_verified_at`, `comments.user_id`, `comments.parent_id`, bảng `user_identities`, `email_tokens`, `comment_reports`. Nếu `users` đã có hai email trùng thì bỏ qua chỉ mục duy nhất và ghi cảnh báo (hiện chưa có cột nào nên không xảy ra).
