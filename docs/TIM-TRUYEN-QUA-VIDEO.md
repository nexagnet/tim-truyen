# Tìm truyện qua video review: thiết kế chính

Cập nhật: 13/12/2026. Trạng thái: **đã chốt hướng**, đang code theo mục 12. Đây là tài liệu thiết kế chính cho mọi việc "xem video review, muốn biết truyện gì và đọc ở đâu". Khi tài liệu khác nói khác, theo tài liệu này.

**Tài liệu này thay thế:**

| Bản cũ | Phần bị thay | Còn dùng để làm gì |
| --- | --- | --- |
| `docs/TONG-QUAN.md` mục 3.5 và các bước 2 đến 6 của mục 6 | Ý tưởng ban đầu và lộ trình tìm truyện | Mục 3.5 và 6 giờ chỉ trỏ sang đây |
| Bản nháp thiết kế "Tìm Truyện: dán link video, nhận tên truyện" (Claude Doc, 13/12/2026) | Toàn bộ | Lưu làm lịch sử; số liệu thử link được chép sang mục 6 |
| Nghiên cứu "Phương án tìm truyện tốt hơn" (Claude Doc, 13/12/2026) | Phần đề xuất kiến trúc và thứ tự làm | Vẫn là nguồn cho lý do đổi hướng và số liệu nghiên cứu |
| Radar `docs/TIM-TRUYEN-GOC.md` | Không thay | Vẫn là tài liệu của bộ khớp tên truyện gốc (Hán Việt ngược), dùng nguyên trong bước 4 |

---

## 1. Hướng đã chốt

Chưa có dịch vụ nào ở Việt Nam nối trọn từ video review đến link đọc bản dịch tiếng Việt. Hệ thống ghép ba cách đã có người làm ở nơi khác thành một:

1. **Giải trước video viral.** Mỗi ngày quét các kênh review truyện tiếng Việt trên YouTube và TikTok. Lấy tên truyện từ mô tả, bình luận ghim, chữ trên hình và lời đọc, rồi đối chiếu với kho tên truyện (16.122 tên Trung kèm tên Hán Việt, mở rộng dần). Video đã giải được lưu theo mã video.
2. **Danh bạ link bản dịch tiếng Việt, kiểu NovelUpdates.** Mỗi truyện lưu sẵn các link bản dịch tiếng Việt, xếp theo độ đủ chương và tốc độ ra chương, kiểm tra lại mỗi tuần.
3. **Dán link ra ngay.** Video đã giải thì trả kết quả tức thì. Video mới thì đưa vào hàng giải gấp; chưa chắc thì đưa 2 đến 3 tên gần nhất để người đọc chọn, và lựa chọn được lưu lại cho người sau.

Nguyên tắc giữ nguyên từ `docs/TONG-QUAN.md`: web chỉ lưu thông tin mô tả và link, không tải hay chép nội dung chương của trang khác; không tự gọi DeepSeek; không đăng gì lên YouTube/TikTok khi chưa duyệt.

## 2. Ai đã làm gì, mình học gì

| Ai | Họ làm gì | Mình học gì |
| --- | --- | --- |
| NovelUpdates (tiếng Anh) | Danh bạ truyện châu Á đã dịch. Nhóm dịch tự gửi chương; trang từ chối bản dịch máy không biên tập và chương khóa sau đăng nhập hoặc trả phí | Danh bạ link + luật lọc chất lượng là mẫu cho mục 6 |
| Douyin và Fanqie (Trung Quốc) | Người làm video đăng ký một "từ khóa" 4 đến 10 chữ trên nền tảng truyện, kèm tên gốc và tác giả. Người xem gõ từ khóa đó trong app truyện để đọc | Tên nói trong video gốc Trung có thể là **tên do người làm video đặt**, không phải tên thật. Video Việt dịch lại có thể mang tên đó, nên phải kiểm bằng tên nhân vật, không tin tên truyện một mình |
| r/whatsthatbook, chủ đề "Giúp nhau tìm tên phim, nhạc, truyện" trên VOZ | Người thật trả lời, thường sau vài giờ đến vài ngày, có lúc đoán sai | Cộng đồng trả lời được nhưng không ai giữ đáp án. Mục 7 lưu mỗi lựa chọn thành dữ liệu dùng lại |
| MyReelReads, NovelMaps | Dán link BookTok hoặc ảnh chụp, AI nhận bìa và tên sách hiện trên video; thua thì nhờ cộng đồng | Nhu cầu là thật. Các công cụ này dựa vào bìa và tên hiện trên hình, không làm truyện mạng Trung hay tiếng Việt |

## 3. Kiến trúc

### 3.1 Ai chạy gì

| Thành phần | Chạy ở | Làm gì | Không làm gì |
| --- | --- | --- | --- |
| Web Tìm Truyện | Render | Ô dán link, trang kết quả, API tra cứu, ghi yêu cầu giải gấp, nhận lựa chọn của người đọc, trang quản trị duyệt | Không gọi YouTube, TikTok hay trang truyện. Không gọi DeepSeek |
| Neon Postgres | Neon | Các bảng ở mục 4, dùng chung web và PC | |
| Radar | PC ở nhà | Quét video, lấy chữ (phụ đề, lời đọc, chữ trên hình), rút tín hiệu, khớp truyện, tra link bản dịch, kiểm link sống | Không ghi thẳng vào Neon |
| Cầu nối `tim-truyen` | PC ở nhà, chạy như worker dịch hiện nay (`DATABASE_URL`) | Nhận yêu cầu giải gấp từ Neon (có lease), gọi radar, ghi kết quả về Neon; đồng bộ video giải trước và danh bạ link từ radar lên Neon | Không cào gì tự nó |

Lý do tách cầu nối khỏi radar: radar giữ SQLite riêng và có thể chạy không cần Neon; mọi ghi vào Neon đi qua một chỗ trong repo web, nơi đã có migration portable, kiểm tra dữ liệu và test. Cách này giống luồng đề xuất hiện có (`docs/RADAR.md`).

### 3.2 Luồng dữ liệu

```
                 PC Ở NHÀ                                        NEON                     RENDER (web)
 ┌──────────────────────────────────────────┐
 │ radar discover: kênh theo dõi, Shorts,   │
 │   từ khóa, hashtag TikTok, link dán      │
 │        │ chấm viral, lọc loại video       │
 │        ▼                                 │
 │ extract: mô tả, bình luận ghim,          │
 │   phụ đề / lời đọc / chữ trên hình       │
 │        ▼                                 │
 │ signals: tên truyện, tác giả,            │
 │   tên nhân vật Hán Việt                  │
 │        ▼                                 │
 │ match: kho tên + Hán Việt ngược,         │       video_solutions  ◄──── tra theo mã ──── POST /api/lookup
 │   LLM chỉ chọn trong ≤5 ứng viên         │──►    solution_candidates                     (dán link)
 │        ▼                                 │       works, work_names                        │
 │ translations: tra trang dịch đã duyệt,   │──►    vn_sites, vn_links, link_checks ──────► trang kết quả
 │   kiểm link sống hằng tuần               │                                                  │
 └──────────────────────────────────────────┘       lookup_requests  ◄──── chưa có ──────────────┘
          ▲            cầu nối (lease)                     │
          └────────────────────────────────────────────────┘
                                                      reader_choices ◄──── người đọc chọn 1 trong 2-3
```

### 3.3 Khi PC tắt

Web vẫn trả mọi video đã giải và mọi link đã có. Video mới vào `lookup_requests` và nằm chờ; trang kết quả nói thật "máy tìm đang nghỉ, mình sẽ tìm khi máy chạy lại" và cho người đọc để lại đăng nhập để được báo. Dải trạng thái `/admin` (PR #19) thêm dòng "cầu nối tìm truyện" theo lease, giống worker dịch.

## 4. Bảng dữ liệu (Neon)

Tên bảng thật trong mã có tiền tố `lookup_` (ví dụ `lookup_works`, `lookup_video_solutions`, `lookup_requests`), mô hình ở `app/lookup/models.py`. Tất cả là bảng mới, migration chỉ thêm, chạy được trên SQLite lẫn Postgres (`TIMESTAMP`, không `DATETIME`). Dữ liệu trong các bảng này là **dữ liệu không tin cậy** (đến từ video và trang khác): hiển thị bằng auto-escape hoặc `textContent`, link ra ngoài kèm `rel="nofollow noopener noreferrer"`.

| Bảng | Một dòng là | Cột chính |
| --- | --- | --- |
| `works` | Một tác phẩm (truyện gốc) | `id`, `work_key` (dùng `crawler/identity.work_key`), `title_zh`, `title_hv`, `author_zh`, `author_hv`, `origin` (fanqie, qidian, piaotia...), `chapters_origin`, `state`, `novel_id` (nullable, nối truyện sẵn có), `created_at` |
| `work_names` | Một cách gọi truyện | `work_id`, `kind` (`vi_title`, `hv_title`, `zh_title`, `keyword`, `character`, `author`), `name`, `norm` (bỏ dấu, chữ thường, bỏ khoảng trắng thừa), `source` (radar, trang dịch, người duyệt, người đọc), `confirmed` (bool), `weight`. Chỉ mục `(kind, norm)` |
| `video_solutions` | Một video đã xử lý | `platform` (`youtube`, `tiktok`), `video_id`, `url`, `channel_id`, `channel_name`, `title_seen`, `status` (`solved`, `candidates`, `not_found`, `not_novel`), `work_id`, `confidence` (0..1), `evidence` (JSON: tín hiệu nào khớp), `source` (`pre`, `live`, `reader`, `admin`), `viral_score`, `solved_at`, `updated_at`. Duy nhất `(platform, video_id)` |
| `solution_candidates` | Một ứng viên khi chưa chắc | `solution_id`, `work_id`, `rank`, `score`, `reason` (ngắn, tự viết, không chép chữ người khác) |
| `reader_choices` | Một lựa chọn của người đọc | `solution_id`, `work_id` (hoặc null = "không phải truyện nào"), `user_id` (nullable), `voter_hash` (hash IP + ngày, không lưu IP), `created_at`. Duy nhất `(solution_id, voter_hash)` |
| `lookup_requests` | Một yêu cầu giải gấp | `platform`, `video_id`, `url`, `status` (`queued`, `working`, `done`, `failed`), `lease_owner`, `lease_until`, `attempts`, `last_error`, `requested_at`, `notify_user_ids` (JSON). Duy nhất `(platform, video_id)` khi còn mở |
| `vn_sites` | Một trang đọc truyện tiếng Việt | `host`, `name`, `licensed` (bool, chỉ bật sau khi người duyệt kiểm), `enabled`, `robots_ok`, `blocked_since`, `ads_level`, `note`, `approved_at` |
| `vn_links` | Một link đọc một truyện ở một trang | `work_id`, `site_id`, `url` (qua kiểm URL: HTTPS, host thuộc `vn_sites` đang bật), `title_seen`, `author_seen`, `chapters`, `state` (full/ongoing), `kind` (`licensed`, `human`, `convert`, `machine`, `unknown`), `chapters_per_week`, `status` (`alive`, `dead`, `hidden`, `takedown`), `fail_count`, `last_ok_at`, `last_checked_at`, `score` |
| `link_checks` | Một lần kiểm link | `link_id`, `checked_at`, `http_status`, `chapters`, `ok`. Giữ 90 ngày rồi gộp |

Bảng `channels` (kênh theo dõi, tỉ lệ trúng theo kênh) ở lại SQLite của radar; Neon chỉ cần `channel_id` trên `video_solutions`.

Gỡ link vì khiếu nại dùng lại sổ bản quyền (`app/rights.py`): thêm loại đối tượng "link" và "trang", nút gỡ một chạm đặt `vn_links.status = takedown` hoặc tắt cả `vn_sites`.

## 5. Săn video và giải trước (trên PC)

### 5.1 Nguồn video

| Nguồn | Cách đọc | Ghi chú |
| --- | --- | --- |
| Danh sách kênh review và truyện audio chọn tay | YouTube `playlistItems` (1 đơn vị quota) hoặc RSS kênh (không tốn quota, 15 video mới nhất) | Nguồn chính. Bắt đầu với các kênh có video đã giải đúng trong E1–E5 |
| YouTube tìm theo từ khóa | `search.list`, tách Shorts và video dài (đã có) | Từ khóa tốt nhất đo được: "truyện audio huyền huyễn tu tiên" |
| TikTok | Trang công khai của hashtag và kênh đã biết, không đăng nhập; gặp chặn thì dừng | Chưa có API dùng được cho mục đích này |
| Link người đọc dán | `lookup_requests` | Mỗi link dán cũng thêm kênh đó vào danh sách xem xét |
| Bảng xếp hạng Trung (Fanqie, Qidian) | Trang công khai, kiểm điều khoản trước | Không phải video: dùng để thêm sẵn tác phẩm hot vào `works` trước khi video Việt xuất hiện |

### 5.2 Chấm viral và lọc

- Điểm viral = lượt xem mỗi giờ × (1 + mức vượt trung vị 10 video gần nhất của kênh) × (1 + số bình luận xin tên truyện). Shorts và video dài chấm riêng (ngưỡng hiện tại: Shorts 20, video dài 100 lượt/giờ; đo lại sau).
- Lọc sớm trước khi tốn công: phim ngắn, phim, hoạt hình, truyện tranh, truyện Việt tự viết. Trong 58 video có phụ đề lần đo trước, chỉ 4 là truyện chữ dịch từ Trung; đây là chỗ nghẽn lớn nhất.
- Hằng ngày giải tối đa 150 video theo thứ tự điểm viral; còn lại để ngày sau.

### 5.3 Rút tín hiệu, theo thứ tự rẻ trước

1. **Mô tả video**: nhãn "Tên truyện:", "Tác phẩm:", "Tác giả:". Lần đo E1: 63/211 video lộ tên, 52 trong số đó ở mô tả; kiểm tay 14/15 đúng.
2. **Bình luận ghim** và câu trả lời của chủ kênh cho bình luận xin tên.
3. **Chữ trên hình** (OCR khung hình đầu, cuối và khung có chữ lớn).
4. **Lời đọc** (phụ đề có sẵn, nếu không thì faster-whisper trên PC).
5. **Tên nhân vật Hán Việt** trong lời đọc (Lâm Phong, Tiêu Viêm...), đổi ngược ra chữ Hán và dò trong `work_names` loại `character`. Tên hiếm nặng hơn tên phổ biến.

Tên truyện tìm thấy ở bước 1–4 chỉ là ứng viên. Vì tên trong video có thể là tên người làm video tự đặt (mục 2), nó được tính đủ khi khớp thêm tác giả hoặc tên nhân vật.

### 5.4 Khớp và quyết định

- Ứng viên lấy từ `work_names` (khớp `norm` chính xác, rồi gần đúng có chặn), cộng bộ khớp Hán Việt ngược của radar (`docs/TIM-TRUYEN-GOC.md` bên radar: 40/40 khớp đúng khi có tên đúng, 10/10 loại đúng).
- LLM (DeepSeek flash) chỉ được **chọn số thứ tự** trong tối đa 5 ứng viên hoặc trả "không có"; không được tự dịch ngược ra tên Trung. Lần thử trước, 53/58 tên Trung do LLM tự dịch ngược và dẫn tới khớp nhầm.
- Ba mức kết quả:

| Mức | Điều kiện | Web hiển thị |
| --- | --- | --- |
| Chắc chắn (`solved`) | Điểm ≥ 0,9, có ít nhất hai loại chứng cứ độc lập | Một truyện, kèm link đọc |
| Chưa chắc (`candidates`) | Điểm 0,6–0,9, hoặc hai ứng viên gần nhau | 2 đến 3 truyện để người đọc chọn |
| Chưa tìm ra (`not_found`) | Dưới 0,6 | "Chưa tìm ra", mời vào trang "Ai biết tên truyện?" |

Mục tiêu sai: dưới 2% ở mức Chắc chắn.

### 5.5 Giải theo kênh và theo loạt

Kênh review hay làm nhiều phần cho một truyện ("Phần 2", "Tập 15"). Khi một video của loạt đã giải chắc chắn, các video cùng kênh có tiêu đề cùng mẫu được giải theo, với điểm tối đa 0,85 cho đến khi có chứng cứ riêng. Mỗi kênh lưu tỉ lệ đúng; kênh hay sai bị hạ trọng số.

## 6. Danh bạ link bản dịch tiếng Việt

### 6.1 Dữ liệu khởi đầu

- Radar PR #14 (đã merge) tra 4 trang và tìm được link cho **5/8 truyện** thử (Tiên Nghịch, Ngã Dục Phong Thiên, Đại Quản Gia Là Ma Hoàng, Ta Có Thể Thấy Lộ Tuyến Tiến Hóa, Ngự Long Sư); 3 truyện chưa thấy. Ba trang khác bị máy PC chặn. Chưa kiểm chất lượng, nhiều bản có thể là convert.
- Thử tìm web ngày 13/12/2026 với 9 truyện nổi tiếng: tên Hán Việt kèm tác giả, không ngoặc kép thì **0/5** ra trang dịch Việt; tên Hán Việt trong ngoặc kép kèm "truyện dịch đọc online" thì **9/9** ra ít nhất một trang, thường 5 đến 10 trang. Nhiều kết quả là truyện tranh cùng tên; tên dịch có biến thể ("Ta Ở..." và "Ta Tại...").
- Webnovel.vn tự ghi "bản quyền" trên trang của một số truyện (Phàm Nhân Tu Tiên, Vạn Cổ Thần Đế...). Chưa xác minh giấy phép; là ứng viên cho cờ `licensed`, chờ chủ hệ thống kiểm.

### 6.2 Lập danh sách trang

1. Tìm web (ngoặc kép, như trên) để phát hiện trang ứng viên. Việc này chạy trên PC hoặc tay, không chạy trên Render.
2. Mỗi trang ứng viên được kiểm một lần: robots.txt, có ô tìm kiếm hoặc đường dẫn theo tên, có ghi tác giả không, quảng cáo nặng không, có bắt đăng nhập không.
3. Trang chỉ vào `vn_sites` khi người duyệt bật trên `/admin`. **Không bao giờ tự đi theo biểu ngữ "tên miền mới"** của một trang; tên miền mới cũng phải qua duyệt.
4. Trang chặn máy PC (403, 429, CAPTCHA) thì đánh dấu `blocked_since` và bỏ qua; không đổi user-agent, không dùng proxy, không tìm đường vòng.

### 6.3 Gắn link cho một truyện

- Cho mỗi `works` cần link: lần lượt từng tên trong `work_names` loại `vi_title`, `hv_title` (mọi biến thể), rồi tác giả; dùng ô tìm kiếm và đường dẫn theo tên của từng trang đang bật (cách radar PR #14 đang làm). Giãn ít nhất 3 giây mỗi lượt mỗi trang.
- Nhận một trang kết quả khi: trùng tác giả (so `norm`) **hoặc** trùng tên Trung ghi trên trang; và không phải truyện tranh (có chữ "truyện tranh", "chap", hoặc trang toàn ảnh); và không phải đồng nhân hay bản chuyển thể.
- Ghi: link, số chương, tình trạng, ngày chương mới nhất nếu trang ghi, loại bản dịch nếu trang ghi (dịch, convert, AI dịch).

### 6.4 Xếp hạng link

Điểm từng link, cao trước:

1. `licensed` (đã được người duyệt xác nhận) luôn đứng đầu.
2. Còn sống (lần kiểm gần nhất thành công trong 7 ngày).
3. **Độ đủ chương** = số chương bản dịch ÷ số chương truyện gốc (hoặc ÷ bản nhiều chương nhất nếu chưa biết gốc), tối đa 1.
4. **Tốc độ ra chương** = số chương tăng trong 28 ngày ÷ 4 (chương/tuần), chỉ tính khi truyện chưa đủ bộ.
5. Loại bản dịch: người dịch trên convert, convert trên máy dịch.
6. Ít quảng cáo, mở nhanh.

Công thức khởi đầu (chỉnh sau khi có dữ liệu): `score = 100·licensed + 40·alive + 30·đủ_chương + 15·min(chương_tuần/7, 1) + 10·loại + 5·nhẹ`.

### 6.5 Kiểm link sống

| Việc | Tần suất |
| --- | --- |
| Toàn bộ `vn_links` | Mỗi tuần |
| Link của truyện được tra trong 7 ngày qua | Mỗi ngày |
| Trang chủ mỗi `vn_sites` | Mỗi 6 giờ |
| Người đọc bấm "Link hỏng" | Đưa lên đầu hàng kiểm, kiểm trong lần chạy kế tiếp |

Kiểm = mở trang truyện, xác nhận còn tên truyện và đọc số chương; không tải chương. Hỏng 2 lần liên tiếp thì `hidden`; cả trang hỏng thì báo trên `/admin`.

## 7. Ô dán link trên web

### 7.1 Lối vào

- Trang `/tim-qua-video` với một ô dán link, và ô nhỏ trên trang chủ.
- Nút Chia sẻ trên điện thoại: khai `share_target` trong manifest PWA (Chrome Android và Samsung Internet hỗ trợ; iPhone chưa, nên iPhone dùng ô dán).
- Bot Messenger/Zalo: để sau (bước 7 của mục 10).

### 7.2 API

| Đường | Làm gì |
| --- | --- |
| `POST /api/lookup` `{url}` | Chuẩn hóa URL (chỉ host YouTube/TikTok đã biết, rút `video_id`, link rút gọn `vt.tiktok.com` thì ghi nguyên vào hàng đợi để PC mở), tra `video_solutions`. Trả `solved`, `candidates`, `not_found`, hoặc `queued` kèm mã yêu cầu |
| `GET /api/lookup/{platform}/{video_id}` | Trạng thái hiện tại (trang kết quả hỏi lại mỗi 5 giây trong 2 phút, rồi thôi) |
| `POST /api/lookup/{platform}/{video_id}/choose` `{work_id \| none}` | Người đọc chọn trong 2–3 ứng viên |
| `POST /api/lookup-links/{id}/report` | Báo link hỏng (mỗi người một lần mỗi ngày) |
| `POST /api/lookup/{platform}/{video_id}/notify` | Người đã đăng nhập xin được báo khi có kết quả |

Các route này nằm ở `app/routes/public.py`, chỉ đọc và ghi các bảng của mục 4; mọi thao tác duyệt nằm ở `app/routes/admin.py`. Giới hạn bằng `RateLimiter`: 20 lượt tra mỗi giờ mỗi IP, 5 lượt chọn mỗi giờ. Render không gọi ra ngoài.

### 7.3 Lựa chọn của người đọc thành đáp án

- Một lựa chọn chỉ là một phiếu. Video chuyển sang `solved` với `source = reader` khi có **3 phiếu từ 3 người khác nhau** (khác `voter_hash`, ít nhất 1 người đăng nhập) cùng chọn một truyện và không quá 1 phiếu chọn truyện khác; hoặc khi người duyệt xác nhận trên `/admin`.
- Chọn "không phải truyện nào" 3 lần thì đưa video sang trang "Ai biết tên truyện?".
- Khi một lựa chọn được xác nhận, tên truyện và tên nhân vật của video được thêm vào `work_names` (`source = reader`, `confirmed = true`) để lần sau tự khớp.

### 7.4 Trang kết quả

- **Chắc chắn:** tên truyện Việt, tên gốc, tác giả, vì sao biết (một dòng: "mô tả video ghi tên truyện, và tên nhân vật Lâm Phong khớp"), danh sách link theo mục 6.4, nút "Sai truyện", nút "Link hỏng".
- **Chưa chắc:** 2–3 thẻ truyện, mỗi thẻ có lý do ngắn; nút "Đúng truyện này" và "Không phải truyện nào".
- **Đang tìm:** nói thật video chưa có sẵn, PC đang tìm hoặc đang nghỉ.
- **Chưa tìm ra:** mời đưa lên "Ai biết tên truyện?", và gợi ý truyện AI viết cùng thể loại trên web.

Giao diện theo quy tắc `docs/TONG-QUAN.md` mục 4.6: dựng với dữ liệu thật, chụp 1440px và 390px, chủ hệ thống duyệt trước khi merge bố cục.

## 8. Đo bằng bộ 30 video mẫu

### 8.1 Bộ mẫu

File `docs/lookup-gold.jsonl` (repo web) hoặc `docs/gold-template.jsonl` (radar), mỗi dòng một video:

```
{"url": "...", "platform": "youtube", "kind": "short|long|tiktok",
 "answer_title_vi": "...", "answer_title_zh": "...", "answer_author": "...",
 "says_title": true, "is_novel": true, "good_links": ["..."], "note": "..."}
```

Dòng chưa điền `url` được lệnh đo bỏ qua và đếm riêng, nên có thể điền dần. Dùng link đầy đủ, không dùng link TikTok rút gọn. Nếu biết mã truyện trong kho thì thêm `answer_work_key` để so chính xác hơn so theo tên.

Thành phần: 20 YouTube (10 Shorts, 10 video dài), 10 TikTok; ít nhất 8 video **không** nói tên truyện; ít nhất 5 video không phải truyện chữ (để đo từ chối đúng). Lấy trước 13 video có đáp án của E5.

### 8.2 Số đo

| Số đo | Cách tính | Ngưỡng mở rộng |
| --- | --- | --- |
| Đúng ở vị trí 1 | Trên video là truyện chữ có trong kho | ≥ 80% |
| Đúng trong 3 vị trí đầu | Như trên | ≥ 90% |
| Sai ở mức Chắc chắn | Trên mọi video bị xếp Chắc chắn | ≤ 2% |
| Từ chối đúng | Video không phải truyện chữ bị xếp `not_novel` hoặc `not_found` | ≥ 90% |
| Có link đọc sống | Trên video giải đúng | ≥ 70% |
| Thời gian giải một video | Trên PC, trung vị và mức 95% | Ghi lại, chưa đặt ngưỡng |
| Chi phí mỗi video | DeepSeek + nghe | ≤ 0,005 USD |

Sau khi chạy thật cho người đọc, đo thêm hằng tuần trên `/admin`: tỉ lệ trúng sẵn (lượt dán đã có đáp án), tỉ lệ "Sai truyện", tỉ lệ chưa tìm ra theo lý do.

### 8.3 Lệnh

- Radar: `vnradar eval --gold docs/gold-template.jsonl` in bảng số đo trên (chạy trên PC vì cần mạng nhà).
- Web: `python -m scripts.lookup_eval --gold docs/lookup-gold.jsonl` đọc kết quả đã ghi trên Neon và tính lại số đo, để so giữa các lần chạy.

## 9. Chia việc

Theo yêu cầu chủ hệ thống: phần cần PC, mạng nhà hoặc Neon thật do **dự án truyện** làm; phần code được trên cloud do **kênh trợ lý** làm và mở PR.

| Việc | Ai làm | Ở đâu | Phụ thuộc |
| --- | --- | --- | --- |
| A1. Migration các bảng mục 4, model, test (SQLite + Postgres) | Kênh trợ lý | Repo web, PR | Không |
| A2. Chuẩn hóa URL YouTube/TikTok, rút `video_id`, test | Kênh trợ lý | Repo web | Không |
| A3. API `/api/lookup...`, rate limit, chọn, báo hỏng, báo khi xong; test | Kênh trợ lý | Repo web | A1, A2 |
| A4. Trang `/tim-qua-video`, ô trên trang chủ, `share_target`; ảnh chụp 1440/390 bằng dữ liệu mẫu để chủ hệ thống duyệt | Kênh trợ lý | Repo web | A3 |
| A5. Trang quản trị: hàng video chưa chắc, xác nhận lựa chọn, danh sách `vn_sites` (bật/tắt, cờ bản quyền), link bị báo hỏng, gỡ một chạm qua sổ bản quyền | Kênh trợ lý | Repo web | A1 |
| A6. Cầu nối `tim-truyen` trên PC: lease `lookup_requests`, gọi radar, ghi kết quả; đồng bộ giải trước và link; dải trạng thái `/admin` | Kênh trợ lý viết mã + test giả lập | Repo web | A1 |
| A7. Lệnh `scripts/lookup_eval` và file mẫu `docs/lookup-gold.jsonl` (khung, chưa có đáp án) | Kênh trợ lý | Repo web | A1 |
| A8. Radar: lệnh `vnradar solve <url> --json` và `vnradar export-solutions`, tách tín hiệu theo mục 5.3, LLM chỉ chọn, xếp hạng link theo mục 6.4; test bằng dữ liệu giả | Kênh trợ lý | Repo radar, PR | Không |
| P1. Gán đáp án cho 30 video mẫu (mở video thật) | Dự án truyện, chủ hệ thống kiểm | PC | A7 |
| P2. Chạy đo gốc với radar hiện tại, ghi số vào mục 8 | Dự án truyện | PC | P1, A8 |
| P3. Lập danh sách kênh theo dõi và trang dịch ứng viên; kiểm robots từng trang | Dự án truyện | PC | Không |
| P4. Chạy migration A1 trên Neon thật (sau sao lưu nhánh Neon) | Dự án truyện, khi chủ hệ thống đồng ý | PC | A1 merge |
| P5. Cài và chạy cầu nối A6 trên PC, theo dõi lease | Dự án truyện | PC | P4, A6, A8 |
| P6. Chạy săn video hằng ngày và kiểm link hằng tuần (lịch trên PC) | Dự án truyện | PC | P5 |
| P7. Lập kho tên nhân vật cho khoảng 2.000 tác phẩm (`vnradar characters`, DeepSeek; đo lại thì dưới 1 USD, trần cứng 5 USD) | Dự án truyện, **đã duyệt 13/12, trần 5 USD** | PC | Lệnh radar PR 17 |

Thứ tự gợi ý: A1, A2, A8 và P1, P3 chạy song song ngay; rồi A3, A5, A6, A7; rồi P2, P4, P5; A4 sau khi API chạy.

## 10. Thứ tự làm và tiêu chí xong

| Bước | Nội dung | Xong khi |
| --- | --- | --- |
| 0 | Bộ 30 video mẫu và số đo gốc (P1, P2, A7) | Có số đo gốc của radar hiện tại trong mục 8 |
| 1 | Kho video đã giải: bảng, cầu nối, đồng bộ giải trước (A1, A6, A8, P4, P5) | Một video radar đã giải tra được trên web bằng URL, PC tắt vẫn tra được |
| 2 | Ô dán link và hàng giải gấp (A2, A3, A4) | 30 video mẫu dán vào đều ra kết quả hoặc trạng thái chờ đúng |
| 3 | Săn video hằng ngày (P3, P6) | Có số "tỉ lệ trúng sẵn" tuần đầu |
| 4 | Giải tốt hơn: tín hiệu mục 5.3, tên nhân vật, kho mở rộng (A8, P7) | Bộ mẫu đạt ngưỡng mục 8.2 |
| 5 | Danh bạ link và kiểm link (A5, P6) | Mỗi truyện có ít nhất một link sống được kiểm trong 7 ngày, hoặc ghi rõ "chưa có bản dịch" |
| 6 | Người đọc chọn và trang "Ai biết tên truyện?" (A3, A5) | Lựa chọn đủ 3 phiếu tự thành đáp án; có ít nhất một video được giải theo cách này |
| 7 | Mở rộng: TikTok đầy đủ, bot Messenger/Zalo, hợp tác kênh review, nhánh phim ngắn → truyện gốc | Theo số người dùng quay lại |

Bước nào chưa đạt "xong khi" thì chưa mở bước sau nó trong cùng nhánh.

## 11. Rủi ro

| Rủi ro | Cách giảm |
| --- | --- |
| Đầu vào loãng: ít video là truyện chữ dịch từ Trung | Theo dõi kênh chọn tay thay vì tìm chung; lọc sớm; thêm tác phẩm hot từ bảng xếp hạng Trung |
| Tên trong video là tên do người làm video đặt | Không tin tên truyện một mình; cần thêm tác giả hoặc tên nhân vật |
| Khớp nhầm truyện cùng tên, đồng nhân, truyện tranh | Hai loại chứng cứ cho mức Chắc chắn; lọc truyện tranh; nút "Sai truyện" |
| Trang dịch đóng, đổi tên miền, chặn máy | Kiểm định kỳ; không theo "tên miền mới"; trang chặn thì bỏ, không đi vòng |
| Lựa chọn người đọc bị phá | 3 phiếu khác người, có người đăng nhập, giới hạn tần suất, người duyệt có quyền đè |
| PC tắt | Web vẫn trả đáp án có sẵn; hàng đợi bền; dải trạng thái `/admin` |
| Pháp lý khi dẫn link tới trang không phép | Ưu tiên bản có bản quyền; ghi "tham khảo"; gỡ một chạm; không đăng hàng loạt. Không phải tư vấn pháp lý |
| Điều khoản YouTube/TikTok | Chỉ đọc trang công khai và API chính thức; không dùng tài khoản riêng để cào; không tự bình luận |
| Hạn mức miễn phí (Render 5 GB ra/tháng, Neon 100 giờ máy, YouTube 10.000 đơn vị/ngày) | Trang kết quả nhẹ; hỏi trạng thái có giới hạn; quota YouTube ưu tiên `playlistItems` |

## 12. Kế hoạch code (chủ hệ thống duyệt 13/12/2026)

Mỗi PR nhỏ, có test, merge khi CI xanh; merge vào `master` là lên web thật nên PR nào cũng phải để web chạy bình thường khi bảng còn trống. Phần giao diện người đọc theo mục 7.4: ảnh chụp 1440px và 390px gửi chủ hệ thống duyệt trước khi merge.

### 12.1 Repo web (`nexagnet/tim-truyen`)

| PR | Nội dung | File chính | Test |
| --- | --- | --- | --- |
| W1 | Bảng dữ liệu mục 4 và hàm đọc ghi cơ bản. Bảng mới tạo bằng `create_all`, không sửa bảng cũ | `app/lookup/models.py`, `app/lookup/store.py`, đăng ký trong `app/database.init_db` | Tạo bảng trên SQLite; ghi, đọc, ràng buộc duy nhất; chuẩn hóa tên (`norm`) |
| W2 | Chuẩn hóa link video: YouTube (`watch`, `youtu.be`, `shorts`, `live`, `m.`, `music.`), TikTok (`/@kênh/video/<id>`, `vm.`/`vt.` rút gọn giữ nguyên chờ PC mở); từ chối mọi host khác, IP, `http` ép sang `https` | `app/lookup/video_url.py` | Bảng ca thử link đúng, link sai, link độc |
| W3 | API mục 7.2 (router riêng `app/routes/lookup.py`, không có thao tác quản trị): tra, hỏi trạng thái, chọn ứng viên, báo link hỏng, xin báo khi xong; `RateLimiter`; trả JSON đã lọc link qua `vn_sites` đang bật | `app/routes/lookup.py`, `app/lookup/api.py` | Mỗi trạng thái; giới hạn tần suất; đủ 3 phiếu thì thành đáp án; link của trang bị tắt không lộ |
| W4 | Trang quản trị: hàng video chưa chắc và chưa tìm ra, xác nhận hoặc sửa đáp án, danh sách trang dịch (bật/tắt, cờ bản quyền), link bị báo hỏng, gỡ link; dòng "cầu nối tìm truyện" trên dải trạng thái | `app/routes/admin.py`, template admin | Quyền admin, CSRF, mỗi thao tác ghi `audit_logs` |
| W5 | Cầu nối PC: `python -m app.lookup.bridge` nhận `lookup_requests` có lease, gọi lệnh radar cấu hình được (`LOOKUP_SOLVER_CMD`), đọc JSON, ghi kết quả; `python -m app.lookup.bridge import <file.jsonl>` nạp video giải trước và link từ radar | `app/lookup/bridge.py`, `app/lookup/importer.py` | Radar giả (script in JSON); lease hết hạn thì máy khác nhận; dữ liệu xấu bị từ chối từng dòng |
| W6 | Lệnh đo `python -m scripts.lookup_eval` và khung `docs/lookup-gold.jsonl` | `scripts/lookup_eval.py` | Tính đúng các số mục 8.2 trên dữ liệu giả |
| W7 | Trang `/tim-qua-video`, ô trên trang chủ, `share_target`. **Chờ duyệt ảnh chụp** trước khi merge | template, `app/static/js/lookup.js` (chỉ `textContent`) | Render mọi trạng thái; không `innerHTML`; link ngoài có `rel` đúng |

### 12.2 Repo radar (`viral-novel-radar`)

| PR | Nội dung | Test |
| --- | --- | --- |
| R1 | `vnradar solve <url> --json`: giải một video theo mục 5.3–5.4, in JSON đúng khuôn mà W5 đọc (trạng thái, ứng viên, chứng cứ, link) | Dữ liệu video giả, không gọi mạng |
| R2 | `vnradar export-solutions --since <ngày>`: xuất video đã giải trước và link bản dịch thành JSONL cho W5 nạp; điểm link theo mục 6.4 | Như trên |

### 12.3 Khuôn JSON giữa radar và web

Một dòng cho một video:

```
{"platform": "youtube", "video_id": "abc123", "url": "https://...", "channel_id": "...",
 "channel_name": "...", "title_seen": "...", "status": "solved|candidates|not_found|not_novel",
 "confidence": 0.93, "viral_score": 12.5, "evidence": {"description": "...", "characters": ["..."]},
 "candidates": [{"work_key": "...", "title_zh": "...", "title_hv": "...", "title_vi": "...",
   "author_zh": "...", "author_hv": "...", "score": 0.93, "reason": "...",
   "names": [{"kind": "character", "name": "..."}],
   "links": [{"url": "https://...", "host": "...", "chapters": 1200, "state": "full",
     "kind": "convert", "chapters_per_week": 0, "last_update": "2026-12-01"}]}]}
```

Web nhận link chỉ khi host đã có trong `vn_sites` và đang bật; link của host lạ được ghi vào hàng "trang ứng viên" cho người duyệt, không hiện cho người đọc.

### 12.4 Phần chạy trên PC

Khi W1, W5 và R1 đã merge, kèm theo hướng dẫn `docs/TIM-TRUYEN-PC.md`: cài, biến môi trường (không ghi giá trị bí mật vào repo), chạy thử với Neon nhánh phụ trước, rồi Neon thật; lịch chạy hằng ngày và hằng tuần trên Windows.
