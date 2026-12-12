# Đặt Cloudflare phía trước Render

Mục tiêu: người đọc truyện (hầu hết là khách ẩn danh) được phục vụ từ bộ nhớ đệm của Cloudflare, nên Render miễn phí không phải thức dậy và Neon không tốn giờ tính toán cho mỗi lượt xem. **Không bước nào dưới đây tốn tiền.** Mọi biến mặc định giữ nguyên hành vi cũ, nên có thể triển khai mã trước khi cấu hình Cloudflare.

## Biến môi trường mới

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `SITE_URL` | rỗng | Địa chỉ công khai, ví dụ `https://ten-mien.com` (bắt buộc `https://` khi `APP_ENV=production`). Dùng cho canonical, Open Graph, sitemap, `robots.txt`. Để trống thì không có canonical. |
| `TRUST_CLOUDFLARE` | `0` | Đặt `1` để lấy IP khách từ header `CF-Connecting-IP`. Nếu để `0`, mọi khách đi qua Cloudflare bị tính chung một IP và chung một hạn mức rate limit. |
| `CLOUDFLARE_ORIGIN_SECRET` | rỗng | Nếu đặt, chỉ tin `CF-Connecting-IP` khi request mang header `X-Origin-Verify` đúng giá trị này (Cloudflare thêm bằng Transform Rule). Chặn kẻ gọi thẳng vào `*.onrender.com` giả IP. |
| `PUBLIC_CACHE_SECONDS` | `300` | Thời gian CDN được giữ trang công khai (`s-maxage`). `0` tắt hẳn. Trình duyệt luôn kiểm lại (`max-age=0`). |

## Phần mã đã làm

- Trang công khai (trang chủ, truyện, chương, thể loại, xếp hạng) trả `Cache-Control: public, s-maxage=…, stale-while-revalidate=86400` khi khách chưa đăng nhập. Có cookie phiên (admin hoặc độc giả) thì `private, no-store`. Tìm kiếm, `/api/`, xuất file không bao giờ vào cache công khai.
- `X-Robots-Tag: noindex, nofollow` cho `/admin`, `/api/`, `/tim-kiem`.
- `/robots.txt`, `/sitemap.xml` (mục lục), `/sitemap/novels.xml`, `/sitemap/novel/{id}.xml` (chỉ chương đã dịch xong).
- Chương chưa dịch và truyện chưa có chương dịch: `<meta name="robots" content="noindex,follow">`.
- Mô tả, Open Graph, canonical (giữ `?page=N` của trang liệt kê).

**Hệ quả cần biết:** lượt xem do CDN trả lời không chạm tới ứng dụng, nên bộ đếm `view_count` sẽ thấp hơn thực tế. Muốn số chính xác thì cần một lời gọi đếm nhẹ từ trình duyệt (chưa làm).

## Phần người dùng phải làm trên Cloudflare (chưa làm)

1. Có tên miền (mua tại Cloudflare Registrar hoặc nơi khác), thêm vào Cloudflare, trỏ nameserver.
2. Render: thêm *Custom Domain*, rồi tạo bản ghi CNAME trỏ về `*.onrender.com`, bật proxy (đám mây cam).
3. SSL/TLS: chế độ **Full (strict)**.
4. Transform Rule (Modify Request Header): thêm `X-Origin-Verify` = chuỗi bí mật ngẫu nhiên; đặt cùng giá trị vào `CLOUDFLARE_ORIGIN_SECRET` trên Render, cùng với `TRUST_CLOUDFLARE=1` và `SITE_URL`.
5. Cache Rule: *Cache eligibility = Eligible for cache*, tôn trọng `Cache-Control` của origin, **bỏ qua cache** khi có cookie `tdv_session` hoặc `tdv_user_session`. Cache trang HTML trên gói Free bằng Cache Rule: **chưa thử thật**, cần kiểm tra bằng `cf-cache-status: HIT` sau khi bật.
6. Tùy chọn: WAF rate limiting (gói Free cho 1 luật theo IP).

## Địa chỉ trang đọc (P1)

- Truyện: `/truyen/{slug}-{id}`; chương: `/truyen/{slug}-{id}/chuong-{n}`. Số `id` là khóa thật, `slug` chỉ để đẹp và cho công cụ tìm kiếm: sai hoặc cũ slug thì tự chuyển 301 về slug hiện tại (đổi tên truyện không làm hỏng liên kết).
- Địa chỉ cũ `/novel/{id}` và `/novel/{id}/chapter/{n}` chuyển 301 sang địa chỉ mới, giữ nguyên `?page=`. Xuất file vẫn ở `/novel/{id}/export/...`.
- Mỗi trang truyện có JSON-LD `Book` và `BreadcrumbList`; trang chương có `BreadcrumbList`. Dữ liệu cào được thoát `<`, `>`, `&` nên không thể đóng thẻ `<script>`.
