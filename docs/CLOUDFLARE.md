# Đặt Cloudflare phía trước Render

Mục tiêu: người đọc truyện (hầu hết là khách ẩn danh) được phục vụ từ bộ nhớ đệm của Cloudflare, nên Render miễn phí không phải thức dậy và Neon không tốn giờ tính toán cho mỗi lượt xem. **Không bước nào dưới đây tốn tiền.** Mọi biến mặc định giữ nguyên hành vi cũ, nên có thể triển khai mã trước khi cấu hình Cloudflare.

## Biến môi trường mới

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `SITE_URL` | rỗng | Địa chỉ công khai, ví dụ `https://ten-mien.com` (bắt buộc `https://` khi `APP_ENV=production`). Dùng cho canonical, Open Graph, sitemap, `robots.txt`. Để trống thì không có canonical. |
| `TRUST_CLOUDFLARE` | `0` | Đặt `1` để lấy IP khách từ header `CF-Connecting-IP`. Nếu để `0`, mọi khách đi qua Cloudflare bị tính chung một IP và chung một hạn mức rate limit. |
| `CLOUDFLARE_ORIGIN_SECRET` | rỗng | Nếu đặt, chỉ tin `CF-Connecting-IP` khi request mang header `X-Origin-Verify` đúng giá trị này (Cloudflare thêm bằng Transform Rule). Chặn kẻ gọi thẳng vào `*.onrender.com` giả IP. |
| `PUBLIC_CACHE_SECONDS` | `300` | Thời gian CDN được giữ trang công khai (`s-maxage`). `0` tắt hẳn. Trình duyệt luôn kiểm lại (`max-age=0`). |
| `GZIP_MIN_BYTES` | `1024` | Nén gzip trang gửi cho khách chưa đăng nhập, từ cỡ này trở lên. `0` tắt. Trang của người đã đăng nhập và `/admin` không bao giờ nén (tránh tấn công kiểu BREACH đoán token CSRF). |
| `STATIC_CACHE_SECONDS` | `86400` | Trình duyệt và CDN giữ `/static/*` bao lâu. `0` tắt. |
| `VIEW_FLUSH_SECONDS` | `0` | `> 0`: đếm lượt xem trong RAM và ghi một lần mỗi chừng ấy giây, để mỗi lượt đọc không đánh thức Neon. `render.yaml` đặt `3600` (mỗi lần ghi giữ Neon thức ~5 phút; ghi 15 phút/lần tốn ~65 trong 100 giờ máy miễn phí). Mất tối đa chừng ấy giây lượt đếm nếu tiến trình chết đột ngột (tắt bình thường thì ghi hết). |

Vì sao cần ba biến cuối và con số sức chứa: xem `docs/CHIU_TAI.md`.

## Phần mã đã làm

- Trang công khai (trang chủ, truyện, chương, thể loại, xếp hạng) trả `Cache-Control: public, s-maxage=…, stale-while-revalidate=86400` khi khách chưa đăng nhập. Có cookie phiên (admin hoặc độc giả) thì `private, no-store`. Tìm kiếm, `/api/` và xuất file không bao giờ vào cache công khai, trừ `/api/novels/{id}/chapters` (mục lục cho ngăn kéo trang đọc, giống nhau với mọi người).
- `X-Robots-Tag: noindex, nofollow` cho `/admin`, `/api/`, `/tim-kiem`.
- `/robots.txt`, `/sitemap.xml` (mục lục), `/sitemap/novels.xml`, `/sitemap/novel/{id}.xml` (chỉ chương đã dịch xong).
- Chương chưa dịch và truyện chưa có chương dịch: `<meta name="robots" content="noindex,follow">`.
- Mô tả, Open Graph, canonical (giữ `?page=N` của trang liệt kê).

**Lượt xem trên trang do CDN trả lời:** trang truyện và trang chương xuất tĩnh có thêm `/static/js/view-beacon.js`, gửi `POST /api/views/{id}` một lần mỗi ngày mỗi truyện từ trình duyệt. Trang chỉ nằm trong cache Cloudflare (Cache Rule, không qua xuất tĩnh) thì vẫn không được đếm.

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

## Trang tĩnh trên Workers Static Assets (P2)

Trang công khai được xuất sẵn thành file và phát từ mạng Cloudflare; Render chỉ còn nhận trang chưa xuất, tìm kiếm, đăng nhập và mọi thao tác ghi. Gói Free, không R2, không Workers Paid.

1. Xuất trang (trên máy có chuỗi kết nối DB, không gọi mạng ngoài, không dịch, không tính lượt xem):
   `python -m scripts.export_static --out edge/dist --site-url https://ten-mien.com`
   Tối đa 19.000 file (giới hạn Free là 20.000 file/Worker): CSS/JS/ảnh của web trước, rồi trang truyện của mọi truyện đã có chương dịch, rồi các chương của truyện đọc nhiều nhất. Phần còn lại do Render phục vụ.
   Lần chạy sau chỉ dựng lại chương có thay đổi (chữ, tên, chương liền kề, số bình luận, tên truyện, mẫu giao diện); `--full` dựng lại tất cả. Trang bị loại khỏi danh sách (truyện gỡ, chương rút) bị xoá. Kèm theo `_headers` (header bảo mật, thời gian giữ `/static/*`) và `.assetsignore`.
2. Cần làm xong phần trên trước: tên miền có bản ghi proxied (đám mây cam) trỏ về Render. Tùy chọn `wrangler secret put ORIGIN_SECRET` (cùng giá trị `CLOUDFLARE_ORIGIN_SECRET` trên Render).
3. `cd edge && npx wrangler deploy`. Lệnh này gắn Worker vào *route* `tim-truyen.win/*` ghi trong `edge/wrangler.jsonc`, nên web dùng Worker ngay. Sau đó vào Workers & Pages → `truyen-edge` → Settings → Domains & Routes, đặt route thành **Fail open**: khi quá hạn mức ngày, yêu cầu đi thẳng tới Render thay vì báo lỗi 1027.

`/static/*` không chạy qua Worker (`run_worker_first: ["/*", "!/static/*"]`): Cloudflare phát thẳng, miễn phí, không giới hạn, và không tính vào 100.000 yêu cầu/ngày. File tĩnh nào thiếu thì vẫn rơi về Worker rồi Render.

Worker (`edge/src/worker.ts`): khách có cookie `tdv_session`/`tdv_user_session`, yêu cầu có query (`?page=2`), yêu cầu ghi, hoặc trang không có file tĩnh → chuyển tiếp tới Render; còn lại phát file tĩnh.

**Dùng route, không dùng Custom Domain, và không fetch `*.onrender.com` từ Worker.** Fetch sang tên miền khác làm đổi `Host` (đăng nhập, bình luận bị 403) và thay `CF-Connecting-IP` bằng một địa chỉ chung cho mọi khách (cả web chung một hạn mức rate limit).

**Đánh đổi:** mọi yêu cầu trang đi qua Worker nên dùng chung hạn mức 100.000 yêu cầu/ngày của gói Free (không bao giờ tính tiền). Trang đã xuất chỉ đổi khi xuất và deploy lại: trang chủ, trang truyện, xếp hạng giữ nội dung cũ cho tới lúc đó, nên chương mới dịch chưa thấy trong mục lục dù Render đã có. Chương chưa xuất thì Render phục vụ. Lượt xem trên trang tĩnh được đếm qua `view-beacon.js` (một `POST` nhỏ mỗi truyện mỗi ngày, cũng tính vào 100.000 yêu cầu).

**Giữ Render thức (tùy chọn, tắt sẵn):** bỏ chú thích `triggers` trong `edge/wrangler.jsonc` và đặt `KEEP_WARM_URL` = `https://<dịch-vụ>.onrender.com/health/live`. Tốn khoảng 560 trong 750 giờ Render miễn phí mỗi tháng.

**Chưa thử thật** (Worker chưa deploy; `wrangler deploy --dry-run` đọc được cấu hình): `run_worker_first` dạng mảng + `html_handling: drop-trailing-slash`, `_headers` có áp lên trang do Worker lấy từ `ASSETS` hay không (Worker tự thêm header bảo mật cho chắc), route chạy trước tên miền của Render, `CF-Connecting-IP` tới ứng dụng, và độ trễ của Worker.
