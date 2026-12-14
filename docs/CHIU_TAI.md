# Chịu nhiều người đọc với chi phí gần 0 đồng

Tài liệu này trả lời câu hỏi: web tim-truyen.win chịu được bao nhiêu người đọc mỗi ngày mà vẫn ở gói miễn phí, chỗ nào nghẽn trước, và nên dựng theo hướng nào. Số liệu hạn mức đọc từ trang chính thức ngày 13/12/2026; số đo là đo thật trên mã trong repo.

## Tóm tắt

- **Hiện nay** web chịu được khoảng **100–200 người đọc/ngày**. Thứ hết trước là **5 GB băng thông ra mỗi tháng của Render**: khi hết, Render tắt web tới tháng sau. Ngay sau đó là giờ máy của Neon.
- **Hướng đề xuất (B):** trang truyện và trang chương xuất sẵn thành file, Cloudflare phát thẳng cho khách. Render chỉ còn lo đăng nhập, bình luận, tìm kiếm, quản trị. Sức chứa khoảng **7.000–9.000 người đọc/ngày** ở 0 đồng; quá mức đó web vẫn chạy (chuyển sang đường thường) chứ không sập.
- PR này đã làm phần mã không cần tài khoản: nén trang, cho trình duyệt giữ CSS/JS/ảnh, giảm dữ liệu đọc từ Neon, gom lượt xem, xuất tĩnh tăng dần, Worker phát file tĩnh không tốn hạn mức. Chỉ riêng phần này (chưa bật Cloudflare) đã nâng lên khoảng **300–400 người đọc/ngày**.
- Những việc bạn cần bật trong tài khoản nằm ở cuối tài liệu.

Một "người đọc/ngày" ở đây là một người mở khoảng 11 trang trong ngày (1 trang truyện + 10 chương).

## Hạn mức gói miễn phí (đọc ngày 13/12/2026)

| Dịch vụ | Hạn mức quan trọng | Khi vượt | Nguồn |
| --- | --- | --- | --- |
| Render Free | 750 giờ/tháng; ngủ sau 15 phút không có khách, mất ~1 phút để dậy; 512 MB RAM; **5 GB băng thông ra/tháng** | Không có thẻ: dịch vụ bị tắt tới tháng sau | render.com/docs/free, render.com/pricing, render.com/docs/outbound-bandwidth |
| Neon Free | **100 giờ máy (CU-giờ)/tháng/dự án** (máy 0,25 CU thức được ~400 giờ, tức ~13 giờ/ngày); 1 GB dữ liệu; **5 GB truyền ra/tháng**; tự ngủ sau 5 phút không truy vấn, không tắt được | Máy bị tạm dừng tới tháng sau, dữ liệu không mất | neon.com/faqs/free-plan-limits-and-quotas |
| Cloudflare Workers Free | 100.000 yêu cầu/ngày (đặt lại 0h UTC, tức 7h sáng Việt Nam); 10 ms CPU/yêu cầu; 20.000 file tĩnh/Worker, 25 MiB/file; 100 Worker/tài khoản | Lỗi 1027, trừ khi route đặt **Fail open** (đi thẳng tới Render) | developers.cloudflare.com/workers/platform/limits |
| Workers Static Assets | **Yêu cầu tới file tĩnh miễn phí, không giới hạn.** Chỉ yêu cầu chạy mã Worker mới tính vào 100.000 | — | developers.cloudflare.com/workers/static-assets/billing-and-limitations |
| Cloudflare Cache Rules | 10 luật ở gói Free | — | developers.cloudflare.com/cache/how-to/cache-rules |
| Cloudflare R2 / KV / D1 | R2 10 GB, 10 triệu lượt đọc/tháng; KV 100.000 lượt đọc, 1.000 lượt ghi/ngày; D1 5 triệu dòng đọc/ngày | Lỗi tới khi đặt lại | developers.cloudflare.com/r2/pricing, /kv/platform/limits, /d1/platform/pricing |
| Oracle Always Free | Máy ARM tổng **2 OCPU / 12 GB RAM** (trước đây 4/24); 200 GB đĩa; 10 TB truyền ra/tháng | Máy rảnh 7 ngày liền (CPU, mạng, RAM đều dưới 20%) có thể bị thu hồi | docs.oracle.com, trang Always Free Resources |

Mức dùng thật của Neon tính tới 13/12 (đọc qua API, không chạy truy vấn nào): khoảng 2,5 trong 100 giờ máy và 713 MB trong 5 GB truyền ra. Web lúc kiểm có 153 truyện, chưa có chương nào dịch xong, nên lượng đọc hiện còn nhỏ.

## Đo thật một lượt đọc

| Thứ gửi đi | Chưa nén | Nén gzip |
| --- | --- | --- |
| Trang chương | 128 KB | 25 KB |
| Trang chủ | 101 KB | 22 KB |
| Trang truyện | 146 KB | 24 KB |
| app.css | 117 KB | 18 KB |
| lucide.min.js | 349 KB | 81 KB |
| logo.png | 621 KB (nay 41 KB) | — |

Trước PR này: ứng dụng không nén và không cho trình duyệt giữ file tĩnh. Mỗi lượt xem chương còn đọc từ Neon cả nội dung tiếng Trung và tiếng Việt của **3 chương** (chương đang đọc và hai chương liền kề), khoảng 60 KB, chỉ để lấy hai đường link. Mỗi lượt xem cũng ghi bộ đếm, nên lần nào cũng đánh thức Neon.

## Sức chứa từng cách

**Hiện tại: ~100–200 người/ngày.**
- Render: một người đọc tốn khoảng 1,5–2,5 MB (11 trang chưa nén + ~1 MB CSS/JS/ảnh lần đầu). 5 GB ÷ 2,5 MB ≈ 2.000 người-ngày/tháng ≈ 70 người/ngày; nếu Render tự nén ở tầng proxy (tài liệu không nói rõ có tính băng thông sau nén không) thì khoảng 250.
- Neon truyền ra: ~0,8 MB/người → ~200 người/ngày.
- Neon giờ máy: mỗi lượt đọc đánh thức Neon 5 phút. Có người đọc rải rác hơn ~13 giờ/ngày là hết 100 giờ trước cuối tháng, bất kể bao nhiêu người.

**Chỉ mã trong PR này, chưa bật gì: ~300–400 người/ngày.** Trang nén còn ~25 KB, file tĩnh tải một lần mỗi ngày, logo nhỏ lại: ~0,45 MB/người → 5 GB ≈ 370 người/ngày. Neon chỉ còn đọc chữ tiếng Việt của một chương (~15 KB/lượt) → ~1.000 người/ngày. Lượt xem ghi mỗi giờ một lần thay vì mỗi lượt đọc. Giờ máy Neon vẫn là rủi ro nếu người đọc rải đều cả ngày.

**A. Cloudflare proxy + Cache Rule: ~1.000–3.000 người/ngày.** Cloudflare giữ bản sao trang cho khách chưa đăng nhập. Render và Neon chỉ làm việc khi bản sao hết hạn hoặc chưa có. Chương ít người đọc thường bị Cloudflare bỏ khỏi bộ nhớ đệm, nên vẫn có dòng yêu cầu lọt về Render suốt ngày và Neon gần như thức cả ngày: giờ máy Neon là giới hạn.

**B. Trang tĩnh trên Workers Static Assets (đề xuất): ~7.000–9.000 người/ngày.**
- CSS, JS, ảnh: Cloudflare phát thẳng, miễn phí, không giới hạn, không chạy Worker.
- Mỗi trang HTML qua Worker một lần: 100.000 ÷ (11 trang + 1–2 lượt đếm xem) ≈ 7.700 người/ngày.
- Vượt 100.000 trong ngày: route đặt Fail open nên yêu cầu đi thẳng về Render (qua Cache Rule nếu có), tức là lùi về cách A, không báo lỗi.
- Render chỉ còn đăng nhập, bình luận, tìm kiếm, quản trị và chương chưa xuất. Neon chỉ thức khi có thao tác ghi, chương chưa xuất, và lần ghi lượt xem mỗi giờ (~2 giờ máy/ngày ≈ 17 trong 100 giờ/tháng).
- Giới hạn 20.000 file: đủ cho ~18.800 chương đọc nhiều nhất. Chương còn lại do Render phục vụ. Thư viện vượt mức này thì có thể chia thêm Worker cho từng nhóm truyện (100 Worker × 20.000 file), nhưng việc đó phức tạp hơn, chỉ làm khi cần.
- Mở rộng thêm nếu cần (chưa làm): cho trang chương đi thẳng từ file tĩnh với mọi người, kể cả người đã đăng nhập. Khi đó trang chương không tốn hạn mức Worker nữa, sức chứa lên hàng chục nghìn người/ngày, đổi lại người đã đăng nhập thấy thanh trên cùng như khách cho tới khi JavaScript sửa lại.

**C. Máy Oracle Always Free: hàng chục nghìn người/ngày.** Chạy cả web lẫn Postgres trên một máy 2 OCPU / 12 GB, Cloudflare phía trước. Không còn giới hạn giờ máy hay 5 GB nào. Đổi lại:
- Đăng ký cần thẻ để xác minh (không bị trừ tiền nếu chỉ dùng Always Free), và vùng Singapore hay báo hết máy.
- Máy rảnh 7 ngày liền có thể bị thu hồi.
- Bạn tự lo sao lưu, cập nhật bảo mật, và chỉ có một máy, hỏng là ngừng.

**Đã loại:** viết lại toàn bộ trên Workers + D1 (giới hạn 10 ms CPU, phải viết lại gần như cả web); Vercel Hobby (chỉ cho dùng phi thương mại, web có hộp ủng hộ); Netlify (tính theo credit, khó đoán).

## So sánh

| | Hiện tại | A. Cache Rule | B. Trang tĩnh (đề xuất) | C. Oracle |
| --- | --- | --- | --- | --- |
| Người đọc/ngày ở 0 đồng | 100–200 | 1.000–3.000 | 7.000–9.000 | hàng chục nghìn |
| Quá tải thì sao | Render tắt tới tháng sau | Neon dừng tới tháng sau | Lùi về A, không lỗi | Chậm dần |
| Việc phải làm | — | Vài cài đặt Cloudflare | Cài đặt + xuất và deploy từ PC khi có chương mới | Dựng và tự quản một máy |
| Rủi ro chính | Băng thông | Giờ máy Neon | Trang mới chưa xuất thì chưa thấy; 20.000 file | Thu hồi máy, tự vận hành |

## Đề xuất

Làm **B** bây giờ, vì nó dùng tài khoản Cloudflare bạn đã có, không đổi nơi đặt dữ liệu, và khi quá tải thì web chậm đi chứ không tắt. Bật Cache Rule (cách A) cùng lúc làm lưới an toàn. Giữ **C** làm bước sau, khi số chương dịch vượt xa 19.000 hoặc khi người đọc thường xuyên vượt ~8.000/ngày.

Trang tĩnh chỉ đổi khi PC xuất và deploy lại, nên quy trình là: PC dịch xong một mẻ → chạy lệnh xuất (lần sau chỉ dựng lại chương thay đổi, nhanh và ít tốn truyền ra của Neon) → `wrangler deploy`. Có thể gắn bước này vào lịch chạy sẵn trên PC.

## Mã đã làm trong PR này

- `app/delivery.py`: nén gzip trang cho khách chưa đăng nhập (người đã đăng nhập và trang quản trị không nén, để không lộ token CSRF qua kiểu tấn công BREACH); `/static/*` cho trình duyệt giữ 1 ngày.
- `app/routes/public.py`: trang chương không còn đọc nội dung hai chương liền kề, và không đọc chữ tiếng Trung khi web không hiển thị nó. API mục lục chương được Cloudflare giữ bản sao.
- `app/view_counter.py`: khi `VIEW_FLUSH_SECONDS > 0`, lượt xem đếm trong RAM (mỗi người một lần mỗi truyện mỗi ngày, như cũ) và ghi một lần; tắt máy bình thường thì ghi nốt; ghi lỗi thì giữ lại cho lần sau.
- `POST /api/views/{id}` + `static/js/view-beacon.js`: trang tĩnh vẫn được đếm lượt xem.
- `scripts/export_static.py`: chép CSS/JS/ảnh vào bản xuất, gắn bộ đếm lượt xem, viết `_headers` và `.assetsignore`; xuất tăng dần (chỉ dựng lại chương thay đổi, xoá trang bị gỡ); `--full` để dựng lại tất cả.
- `edge/`: `/static/*` không chạy qua Worker (không tốn hạn mức); Worker thêm header bảo mật cho trang tĩnh; tùy chọn giữ Render thức bằng lịch chạy (tắt sẵn).
- `logo.png` thu từ 621 KB xuống 41 KB (hiển thị ở 40 px).
- `render.yaml`: `VIEW_FLUSH_SECONDS=3600`.

## Chưa thử thật

- Worker chưa deploy. `wrangler deploy --dry-run` đọc được cấu hình, nhưng `run_worker_first` dạng mảng, Fail open và header của trang tĩnh cần kiểm sau khi deploy.
- Không rõ Render tính 5 GB trước hay sau khi nén. Sau khi bật, xem mục Bandwidth trong bảng điều khiển Render vài ngày để biết.
- Cache Rule cho HTML trên gói Free: cần thấy `cf-cache-status: HIT` sau khi bật.
- Trang tĩnh bỏ qua phần sau dấu `?` của địa chỉ, nên Worker chuyển mọi địa chỉ có `?` (ví dụ `?page=2`) về Render. Giữ nguyên điều đó khi sửa Worker.

## Việc bạn cần bật trong tài khoản

Không việc nào tốn tiền. Theo thứ tự:

1. **Cloudflare, tên miền:** bản ghi trỏ về Render ở chế độ proxy (đám mây cam); SSL/TLS chọn **Full (strict)**.
2. **Cloudflare, Transform Rule:** thêm header `X-Origin-Verify` với một chuỗi bí mật ngẫu nhiên.
3. **Render, biến môi trường:** `TRUST_CLOUDFLARE=1`, `CLOUDFLARE_ORIGIN_SECRET` (đúng chuỗi ở bước 2), `SITE_URL=https://tim-truyen.win`, `VIEW_FLUSH_SECONDS=3600` (có sẵn trong `render.yaml` nếu Render đọc file này).
4. **Cloudflare, Cache Rule:** cho phép giữ bản sao, tôn trọng `Cache-Control` của web, **bỏ qua** khi có cookie `tdv_session` hoặc `tdv_user_session`.
5. **PC:** cài Node.js nếu chưa có, đăng nhập Cloudflare một lần (`npx wrangler login`), rồi chạy
   `python -m scripts.export_static --out edge/dist --site-url https://tim-truyen.win` và `cd edge && npx wrangler deploy`.
   Tùy chọn: `npx wrangler secret put ORIGIN_SECRET` (cùng chuỗi ở bước 2).
6. **Cloudflare, Worker `truyen-edge`:** Settings → Domains & Routes, đặt route `tim-truyen.win/*` thành **Fail open**.
7. **Tùy chọn, giữ Render thức:** bỏ chú thích `triggers` trong `edge/wrangler.jsonc` và đặt `KEEP_WARM_URL` = địa chỉ `https://<tên-dịch-vụ>.onrender.com/health/live`. Tốn khoảng 560 trong 750 giờ Render mỗi tháng.

Sau mỗi mẻ dịch: chạy lại lệnh xuất và `wrangler deploy` ở bước 5.

## Máy thu thập dữ liệu AI (14/12/2026)

Băng thông Render thật từ 13/12 là khoảng 110 MB mỗi giờ, phần lớn không phải người đọc. Nhật ký ngày 14/12 cho thấy hai máy thu thập đọc lần lượt từng chương: một địa chỉ nằm trong dải mà OpenAI công bố cho GPTBot (khoảng 2 trang mỗi giây), và nhiều địa chỉ IPv6 của Meta. Ở mức đó 5 GB hết trong khoảng hai ngày.

`BLOCKED_BOTS` (mặc định là danh sách máy thu thập dữ liệu huấn luyện AI) làm hai việc: `robots.txt` bảo chúng dừng, và web trả về một dòng 403 dài ~50 byte trước mọi việc khác, kể cả khi chúng không đọc `robots.txt`. Googlebot, Bingbot và `facebookexternalhit` (ảnh xem trước khi chia sẻ link) vẫn vào được. Muốn mở lại cho tất cả: đặt `BLOCKED_BOTS=` (rỗng).

Nếu đã bật Cloudflare proxy, bật thêm Security → Bots → **Block AI bots** (miễn phí) để chúng bị chặn ngay ở Cloudflare, không tới Render.
