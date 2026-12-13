# CSP và các công tắc bảo mật

| Biến | Mặc định | Tác dụng |
| --- | --- | --- |
| `CSP_MODE` | `off` | `report-only`: gửi `Content-Security-Policy-Report-Only` có `script-src` + nonce, trình duyệt báo vi phạm về `/api/csp-report` (ghi vào log, không chặn gì). `enforce`: chặn thật. |
| `TURNSTILE_SITEKEY`, `TURNSTILE_SECRET` | trống | Bật Cloudflare Turnstile cho form bình luận và đăng ký. Thiếu secret thì tắt, chạy như cũ. Lỗi mạng khi xác minh thì từ chối (fail-closed). |
| `SHOW_RAW_TEXT` | `0` | `1` mới hiện nguyên tác tiếng Trung ở trang đọc và cho tải bản raw. |

## Bật CSP an toàn

1. Đặt `CSP_MODE=report-only`, đọc log vài ngày (`CSP report:`).
2. Phần lớn báo cáo đầu tiên sẽ là `onclick=...` viết thẳng trong template: nonce chỉ che được thẻ `<script>`, không che trình xử lý sự kiện nội tuyến. Chuyển chúng sang `addEventListener` (hoặc thuộc tính `data-*` như `app.js` đã làm) rồi mới `enforce`.
3. Trang công khai được Cloudflare giữ cache vài phút, nên nonce trong HTML được dùng lại giữa nhiều người. Với `enforce`, nonce chỉ chặn được script chèn từ bên ngoài khi trang không bị cache; nếu cần chặn chắc, đặt `PUBLIC_CACHE_SECONDS=0` hoặc chuyển script nội tuyến ra file `/static`.

## Mật khẩu admin

`ADMIN_PASSWORD_HASH` phải là hash PBKDF2 (`python -m app.auth hash-password`). Chuỗi sai định dạng làm web ghi cảnh báo khi khởi động và từ chối mọi lần đăng nhập admin, nhưng web vẫn chạy.

## Kiểm tra tác giả

`python -m scripts.check_authors` liệt kê tác giả gắn với nhiều truyện khác tên để admin xem lại. Chỉ báo, không sửa.
