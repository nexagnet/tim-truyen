# Quản lý bản quyền và gỡ truyện bằng một nút

Trang quản trị: **`/admin/ban-quyen`**. Biểu mẫu khiếu nại công khai: **`/ban-quyen`**. Mã nguồn: `app/rights.py`.

## Hai cột quyết định mọi thứ

Mỗi truyện (`novels`) có:

| Cột | Giá trị | Ý nghĩa |
| --- | --- | --- |
| `rights_status` | `unknown`, `no_rights`, `requested`, `disputed`, `expired` | **Chưa đủ quyền** — nằm trong phạm vi nút gỡ |
| | `permission`, `licensed`, `partner`, `public_domain`, `original` | **Đủ quyền** — nút gỡ không bao giờ chạm tới |
| `visibility` | `public` | Hiện đủ: trang truyện, chương, tải về |
| | `info` | Chỉ trang thông tin (tên, tác giả, giới thiệu, link bản chính thức); mọi chương trả 410 |
| | `hidden` | Ẩn hẳn: mọi trang và API của truyện trả **410 Gone**, rút khỏi trang chủ, thể loại, xếp hạng, tìm kiếm, sitemap |

Giấy tờ (bên cấp quyền, liên hệ, số hợp đồng, lãnh thổ, từ ngày, đến ngày, phạm vi, link bằng chứng, ghi chú) nằm ở
bảng `novel_rights`. Mọi thay đổi ghi vào `rights_events` (ai, lúc nào, từ gì sang gì).

**Mặc định sau khi nâng cấp:** mọi truyện cũ là `unknown` + `public`. Không truyện nào bị ẩn cho tới khi admin bấm gỡ.

## Nút gỡ

1. Chọn nhóm tình trạng (mặc định cả 5 nhóm chưa đủ quyền) và cách gỡ (ẩn hẳn, hoặc chỉ giữ trang thông tin).
2. Bấm **Xem trước**: thấy số truyện, số chương, số chương đã dịch sẽ bị ẩn, và 50 truyện xem nhiều nhất trong nhóm.
3. Gõ chữ **GỠ** và bấm nút đỏ.

Xác nhận mang một mã vân tay của đúng danh sách lúc xem trước. Nếu thư viện thay đổi giữa hai bước (truyện mới nạp,
ai đó đổi tình trạng), máy chủ từ chối (409) và yêu cầu xem trước lại.

Gỡ **không xoá** chương, bản dịch, bình luận hay lượt xem. Mỗi lần bấm tạo một **đợt gỡ** (`takedown_batches`);
nút **Khôi phục đợt này** đưa từng truyện về đúng chế độ hiển thị trước khi gỡ. Truyện nào đã được đổi tay sau đợt gỡ
thì giữ nguyên lựa chọn mới.

Khi một truyện không còn `public`: hàng đợi dịch của nó bị huỷ, worker dịch bỏ qua nó, đồng bộ nguồn bỏ qua nó,
không thể bắt đầu dịch nó, nó không có trong thư báo chương mới, trong danh mục xuất cho radar, trong bản tĩnh.

## Giấy phép có hạn

Nhập "Đến ngày" và chọn "Khi hết hạn" (ẩn hẳn hoặc chỉ thông tin). Trang quản trị cảnh báo các giấy phép hết hạn
trong 30 ngày. Qua ngày hết hạn (giờ Việt Nam), truyện tự chuyển sang `expired` và chế độ đã chọn. Việc kiểm tra chạy
khi admin mở trang, mỗi vòng đồng bộ của PC, và theo lượt truy cập thật trên web (tối đa 10 phút một lần) — không có
bộ hẹn giờ đánh thức Neon.

## Chế độ chặt

Bật ở trang quản trị. Khi bật, truyện mới nạp (tự khám phá hoặc nạp tay) bắt đầu ở `hidden`, chỉ hiện sau khi admin
ghi nhận bản quyền và bấm "Hiện đủ". Hiện toàn văn một truyện chưa đủ quyền cần xác nhận thêm một lần.

Khi chuyển sang giai đoạn chỉ đăng truyện AI tự viết: đánh dấu các truyện đó `original` (chọn nhiều dòng → "Đặt tình
trạng"), bật chế độ chặt, rồi bấm gỡ.

## Khiếu nại

Trang `/ban-quyen` nhận khiếu nại (họ tên, email, link trang, mô tả, link bằng chứng, xác nhận trung thực), có chống bot
(ô bẫy, Turnstile nếu bật, 3 lần/giờ mỗi người). Khiếu nại **không tự ẩn truyện**, vì ai cũng gửi được: truyện chưa
có quyền chuyển sang `disputed` và hiện trong hàng khiếu nại. Admin **chấp nhận** → truyện thành `no_rights` và ẩn
ngay; **bác** → truyện về lại `unknown` (nếu không còn khiếu nại nào khác). Trang DMCA đã trỏ tới biểu mẫu này.

## Bộ nhớ đệm và bản tĩnh

- Trang 410 trả `s-maxage=300` và `X-Robots-Tag: noindex`, để Google rút trang khỏi chỉ mục.
- **Cloudflare cache:** nếu đặt `CLOUDFLARE_ZONE_ID` và `CLOUDFLARE_API_TOKEN` (token chỉ cần quyền *Zone → Cache
  Purge*), mỗi lần gỡ, khôi phục, đổi hiển thị hay chấp nhận khiếu nại sẽ xoá toàn bộ cache. Không đặt thì bản cũ
  tự hết sau tối đa `CHAPTER_CACHE_SECONDS` (mặc định 1 giờ).
- **Bản tĩnh trên Workers (`scripts/export_static.py`) không phải cache.** Sau khi gỡ, chạy lại xuất tĩnh và
  `wrangler deploy` trên PC; bản xuất mới không còn truyện đã gỡ.
- Chương độc giả đã lưu để đọc offline trên máy họ thì vẫn ở máy họ.

## Sổ bản quyền (CSV)

`/api/admin/rights/export.csv` — một dòng mỗi truyện, mở được bằng Excel (có BOM UTF-8; ô bắt đầu bằng `= + - @`
được đặt dấu `'` phía trước để Excel không chạy như công thức).

## API quản trị

Tất cả dưới `require_admin` (trong `app/routes/admin.py`):

| Phương thức | Đường dẫn | Việc |
| --- | --- | --- |
| GET | `/api/admin/rights/overview` | Số liệu, cảnh báo hết hạn, chế độ chặt, đợt gỡ gần nhất |
| GET | `/api/admin/rights/novels?status=&visibility=&q=&page=` | Sổ bản quyền (`status=not_enough` = cả 5 nhóm) |
| GET / PUT | `/api/admin/rights/novels/{id}` | Xem (kèm lịch sử) / ghi bản quyền một truyện |
| POST | `/api/admin/rights/novels/{id}/visibility` | Đổi hiển thị (`override` để hiện toàn văn khi chưa đủ quyền) |
| POST | `/api/admin/rights/bulk-status` | Đặt tình trạng cho nhiều truyện |
| POST | `/api/admin/rights/takedown/preview` | Xem trước đợt gỡ |
| POST | `/api/admin/rights/takedown` | Gỡ (cần `token` từ xem trước và `confirm_word` = "GỠ") |
| GET | `/api/admin/rights/batches` | Các đợt gỡ |
| POST | `/api/admin/rights/batches/{id}/restore` | Khôi phục một đợt |
| GET | `/api/admin/rights/history` | Nhật ký |
| PUT | `/api/admin/rights/policy` | Bật/tắt chế độ chặt |
| GET | `/api/admin/rights/claims?state=` | Khiếu nại |
| POST | `/api/admin/rights/claims/{id}/resolve` | Chấp nhận / bác khiếu nại |
| GET | `/api/admin/rights/export.csv` | Sổ bản quyền |

## Khi viết mã mới

Mọi danh sách độc giả thấy phải lọc `rights.listed()`; mọi chỗ phục vụ nội dung chương phải lọc `rights.readable()`
hoặc gọi `gone_unless(..., need_text=True)` trong `app/routes/public.py`. Không thêm đường nào dịch hay cào truyện
không ở `public`.
