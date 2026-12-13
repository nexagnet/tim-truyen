# Vận hành: giám sát, thống kê, cache, CI (đợt 5)

## Báo động khi web chết (miễn phí)
- Đăng ký UptimeRobot hoặc cron-job.org, thêm monitor HTTP(S) vào `https://<tên-miền>/health/live` mỗi 5 phút, báo qua email. Render gói free ngủ sau ~15 phút không có truy cập: một ping 5 phút cũng giữ web thức (đổi lại tốn giờ miễn phí của Render, 750 giờ/tháng đủ cho một dịch vụ).
- `/health/ready` kiểm tra thêm kết nối database; dùng cho monitor thứ hai.

## Báo lỗi (Sentry, tuỳ chọn)
1. Tạo project Sentry (gói free), lấy DSN.
2. Trên máy chạy web: `pip install sentry-sdk` (không nằm trong requirements vì file bị ghim hash; thêm vào `requirements.in` rồi tạo lại lock nếu muốn cố định).
3. Đặt `SENTRY_DSN`. `SENTRY_TRACES_RATE` mặc định 0. Sự kiện được lọc: bỏ cookie, thân yêu cầu, query, IP và tiêu đề nhạy cảm; không gửi PII.
Không đặt DSN thì không làm gì cả.

## Thống kê truy cập (Cloudflare Web Analytics, không cookie)
Cloudflare → Web Analytics → thêm site → chép token (chuỗi hex) → đặt `CF_ANALYTICS_TOKEN`. Script đã được CSP cho phép. Token sai định dạng bị bỏ qua.
Lưu ý: số "độc giả/ngày" trong app chỉ đếm lượt đi tới máy chủ; Cloudflare cache trang nên số này thấp hơn thật. Dùng Web Analytics cho lưu lượng thật.

## Cache chương đã dịch
`CHAPTER_CACHE_SECONDS` (mặc định 3600) áp cho `/truyen/<slug>-<id>/chuong-<n>`; các trang công khai khác dùng `PUBLIC_CACHE_SECONDS` (300). Người đăng nhập luôn `private, no-store`. Sau khi sửa bản dịch một chương, xoá cache Cloudflare cho URL đó (Caching → Purge) hoặc chờ hết hạn.

## CI GitHub Actions
Mọi lần push trước đây đều "failure" mà không có job nào chạy. Nguyên nhân tìm được: `.github/workflows/ci-cd.yml` dùng `${{ runner.temp }}` ở `env` cấp job, nơi GitHub không cho phép ngữ cảnh `runner`, nên cả file bị từ chối. Đã sửa (`DATA_DIR: /tmp/truyen-tests`) và có test chặn tái phát. Cần xác nhận khi PR này chạy lần đầu: nếu vẫn không có job, kiểm tra Settings → Actions của repo (cho phép Actions, hạn mức phút). Cổng coverage 80% và `pip-audit` sẽ chạy lần đầu sau nhiều tháng, có thể đỏ vì lý do cũ.
