# Tổng quan hệ thống Tìm Truyện: định hướng, hiện trạng, việc tiếp theo

Cập nhật: 13/12/2026. Đây là điểm bắt đầu cho mọi phiên Claude làm tiếp hệ thống truyện. Đọc hết file này trước, rồi mới đọc tài liệu chi tiết ở mục 8.

Quy ước trong file: "chủ hệ thống" là người sở hữu và duyệt mọi việc tốn tiền hoặc đăng ra ngoài. "PC ở nhà" là máy Windows của chủ hệ thống. Số liệu có ghi nguồn và ngày; số nào chưa kiểm lại được thì ghi rõ "theo báo cáo".

---

## 1. Định hướng sản phẩm (đã chốt 13/12/2026)

1. **Web tim-truyen.win chỉ đăng truyện do AI tự sáng tác** (hệ thống viết truyện NIE). Web không đăng toàn văn truyện dịch, kể cả bản AI dịch.
2. **Truyện dịch: chỉ tìm và dẫn link.** Người đọc xem video review trên TikTok hoặc YouTube, muốn đọc tiếp. Hệ thống trả lời "truyện này tên gì, đọc ở đâu" và dẫn link sang trang có bản dịch. Chỉ lưu thông tin mô tả (tên, tác giả, tên gốc, số chương, tình trạng, link), **không tải, không chép nội dung chương** của trang khác.
3. **Chủ động săn video viral và giải trước.** Hệ thống tự quét video review đang lên, tìm sẵn tên truyện và link đọc, lưu lại. Khi người đọc dán link video, phần lớn trường hợp đã có đáp án sẵn, trả lời ngay.
4. **Trọng tâm hiện tại: tìm truyện và tìm link cho tốt.** Mọi việc khác xếp sau.
5. **Tạm dừng** đọc thành tiếng (TTS/VieNeu) và app Android (chi tiết ở mục 5).
6. Chi phí giữ gần 0: không nâng gói trả phí; DeepSeek, Jev chỉ dùng khi chủ hệ thống duyệt hạn mức.

Lịch sử ngắn để hiểu vì sao đổi hướng: ban đầu web là nơi đọc truyện Trung do DeepSeek dịch. Nghiên cứu ngày 13/12 cho thấy mô hình đăng toàn văn bản dịch không xin phép trùng với các trang lậu đã bị đóng (trang truyện dịch lậu lớn nhất Việt Nam đóng ngày 10/02/2026; Nghị định 341/2025/NĐ-CP có hiệu lực 15/02/2026; đợt truy quét từ tháng 5/2026), và radar cho thấy nhu cầu thật là "video này là truyện gì". Vì vậy web chuyển sang tìm truyện + dẫn link, còn nội dung tự đăng là truyện AI viết.

---

## 2. Kiến trúc hiện tại

### 2.1 Các thành phần

| Thành phần | Chạy ở đâu | Làm gì |
| --- | --- | --- |
| Web Tìm Truyện | Render gói Free, khu vực Singapore, Docker, `--workers 1` | FastAPI + Jinja2. Trang người đọc, đăng nhập (kể cả Google), bình luận, tủ truyện, tìm theo tên và theo ý tưởng (Jev), trang quản trị `/admin` |
| Cơ sở dữ liệu | Neon Postgres gói Free | Dùng chung cho web và PC. Ngủ sau 5 phút không truy vấn; hạn 100 giờ máy/tháng, 0,5–1 GB dữ liệu, 5 GB truyền ra/tháng |
| Cloudflare | Tên miền tim-truyen.win | Proxy + Cache Rule cho khách chưa đăng nhập. Worker `truyen-edge` (thư mục `edge/`) phát trang tĩnh đã có mã nhưng **chưa bật** |
| PC ở nhà | Windows, chạy app Claude để phiên Claude Code làm việc | Cào nguồn Trung (Render bị Cloudflare của nguồn chặn), worker dịch, radar, NIE, VieNeu. Các thread "trên PC" chỉ chạy khi máy bật và app Claude mở |
| GitHub Actions | 3 repo | CI mỗi PR. Web: merge vào `master` + CI xanh là lên web (Render tự deploy). Radar và NIE: PC tự kéo `main` mỗi 10 phút khi đã cài (mục 7) |

### 2.2 Ba repo

| Repo | Nhánh chính | Vai trò |
| --- | --- | --- |
| `nexagnet/tim-truyen` (đổi tên từ `truyen-dich-viet` ngày 13/12; link cũ tự chuyển) | `master` | Web Tìm Truyện, crawler, worker dịch, quản trị, bản quyền, tài liệu này |
| `phungtienviet14-sketch/viral-novel-radar` | `main` | Radar: quét video viral, lấy chữ từ video, rút tên truyện, khớp truyện gốc Trung, tra link bản dịch Việt, đề xuất sang web. Có trang quản lý cục bộ `vnradar web` ở cổng 8765 trên PC |
| `phungtienviet14-sketch/novel-intelligence-engine` (NIE) | `main` | Hệ thống AI tự viết truyện dài. Chạy bằng docker compose trên PC. Chưa nối với web |

### 2.3 Luồng dữ liệu

```
Video TikTok / YouTube (Shorts + video dài)
        │  radar trên PC: discover → extract (phụ đề / ASR / OCR) → ideas → match
        ▼
Tên truyện (Việt) ──► truyện gốc Trung (chỉ mục 16.122 tên) ──► link bản dịch Việt (vnradar translations)
        │
        ├─► proposals.jsonl ──► web /admin/proposals (hàng chờ duyệt, không tự dịch)
        └─► (sắp làm) kho "video đã giải" trên Neon ──► web trả lời người dán link

Web ──export_catalog──► catalog.jsonl ──► radar (biết web đã có truyện nào)

NIE trên PC ──(sắp làm)──► truyện AI viết đăng trên web
```

---

## 3. Hiện trạng từng phần

### 3.1 Web Tìm Truyện (`nexagnet/tim-truyen`)

**Đã merge và lên web** (thứ tự PR):

| PR | Nội dung |
| --- | --- |
| #2 | Tìm truyện theo ý tưởng: thẻ DeepSeek cho mỗi truyện, Jev xếp hạng (`docs/IDEA_SEARCH.md`). Đo thật 9/9 truyện đúng đứng đầu, khoảng 0,001 USD mỗi lượt |
| #3, #4, #5, #8 | Chuẩn bị Cloudflare (IP thật, header cache, robots/sitemap, SEO), URL dạng `/truyen/{slug}-{id}`, xuất trang tĩnh + Worker, giữ đăng nhập sau Worker |
| #6 | Thẻ tìm kiếm không còn bịa mô-típ |
| #7 | Nhận đề xuất từ radar vào hàng chờ duyệt `/admin/proposals`, xuất danh mục JSONL cho radar (`docs/RADAR.md`) |
| #9 | Đợt 1–5 rà soát: bảo mật đăng nhập, giới hạn kích thước, chống spam bình luận, trải nghiệm đọc, SEO, vận hành |
| #10 | Giao diện quản trị mới (7 trang), xác nhận trước khi dịch tốn tiền |
| #11 | Sửa dữ liệu truyện Trung: cào đủ trang, lọc quảng cáo, loại chương không phải truyện, cào định kỳ, lệnh kiểm tra, bìa |
| #12 | Quản lý bản quyền: sổ bản quyền, nút gỡ một chạm, khôi phục, khiếu nại (`docs/RIGHTS.md`) |
| #13 | Tự deploy (CD): merge `master` + CI xanh là lên web (`docs/CI_CD.md`) |
| #14 | Giao diện người đọc mới, logo "Dấu Trang T", viết lại chữ cho người đọc |
| #15 | Sửa JavaScript trang chương và bộ lọc dọn dữ liệu |
| #16 | Chịu nhiều người đọc ở gói miễn phí: nén gzip, cache, gom lượt xem, xuất tĩnh tăng dần (`docs/CHIU_TAI.md`) |
| #18 | Giao diện máy tính: truyện nổi bật đầu trang, lưới bìa, cài đặt quản trị lưu được |
| #19 | Dải trạng thái trên `/admin`: PC, radar, NIE có đang nối không |
| #20 | Đổi hết tên cũ thành "Tìm Truyện", test chặn tên cũ |
| #22 | Nghe đọc truyện: tô từng chữ theo tiếng, giọng thiết bị dự phòng (mã đã vào; phần VieNeu trên PC **tạm dừng**, mục 5) |

**Đang mở:**
- **#17** Bộ lọc giữ dòng chỉ có `？？？`/`！` (sửa nhỏ, 106 test đạt). Có thể merge khi CI xanh.
- **#21** App Android native + API `/api/app/v1`. **Tạm dừng: không merge**, giữ nguyên PR để làm sau.

**Dữ liệu trên Neon** (theo các phiên kiểm 13/12, chỉ đọc):
- 153 truyện (thông tin mô tả), mục lục khoảng 418.344 chương; chỉ khoảng 9% chương có nội dung tiếng Trung (38.992 chương), cào một lần ngày 28/08/2026.
- **Chưa có chương dịch nào được đăng.** 9 chương dịch thử (khoảng 0,07 USD) chưa đăng; tên và giới thiệu của 153 truyện đã được dịch sẵn và đang giữ.
- Lệnh dọn dữ liệu của PR #11 ước tính dọn 3.342 chương ở 59 truyện; **chưa chạy thật** (cần sao lưu Neon trước). Theo định hướng mới, cần quyết lại có còn giữ 153 truyện này không (mục 7).

**Sức chịu tải:** mã PR #16 đã chạy; ước khoảng 300–400 người đọc/ngày ở gói miễn phí. `VIEW_FLUSH_SECONDS=3600` đã đặt trên Render (theo báo cáo dự án truyện). Bật thêm Worker trang tĩnh thì lên khoảng 7.000–9.000 người/ngày (chưa bật, để sau).

**Test:** PR #16 báo 588 test, PR #21 báo 623 test đạt; cổng coverage 80% trong CI.

### 3.2 Radar (`viral-novel-radar`)

**Đã merge:** #1–#10 và #12: lưu bền SQLite, ý tưởng, kịch bản video riêng, ASR (faster-whisper) và OCR (Tesseract) chạy thật, tra truyện gốc bằng Hán Việt ngược, trang quản lý cục bộ, nối ngược web dịch, lọc video không phải truyện chữ, chỉ mục 16.122 tên truyện piaotia, CD trên Windows, quét Shorts riêng với video dài.

**Đang mở, việc đầu tiên nên xử lý:**
- **#14** Tra bản dịch tiếng Việt có sẵn (`vnradar translations`): tra truyenfull.live, truyenhoan.com, wetruyen.com, metruyenchu.com.vn; đọc robots.txt, giãn 3 giây, không đăng nhập, gặp chặn thì bỏ trang đó; chỉ lưu link, số chương, tình trạng, độ tin cậy (bảng `translations`). Chạy thử 8 truyện: 5 có link, 3 chưa thấy. 135 test đạt.
- **#13** Shorts: bỏ video lạc đề (review anime, sách tiếng Anh), ngưỡng viral Shorts 20 view/giờ (đo trên 398 Shorts), lấy tên từ mô tả theo nhãn "Tên truyện:". 129 test đạt.
- **#11** Thử nghiệm E1–E5 (thư mục `experiments/`, kết quả `docs/experiments/KET-QUA-E1-E5.md`).

**Số liệu thật (13/12/2026):**

| Đo | Kết quả |
| --- | --- |
| Lần quét lớn | 211 video từ 134 kênh; 10 kênh nhiều nhất có 56 video, chủ yếu kênh phim |
| Loại video trong 58 video có phụ đề | Chỉ 4 là truyện chữ dịch từ Trung; 36 phim ngắn/phim/hoạt hình; 12 kể lại truyện tranh; 6 truyện Việt hoặc AI |
| Từ khóa | "truyện audio huyền huyễn tu tiên" ra 28 video viral, "review truyện chữ" chỉ ra 2 (đã đổi mặc định) |
| E1: video lộ tên truyện | 63/211, phần lớn ở mô tả (52) chứ không phải bình luận; kiểm tay 14/15 đúng |
| Bộ khớp tên khi có tên đúng | 40/40 khớp đúng, 10/10 loại đúng (bộ 50 tên gán tay); với chỉ mục 16.122 tên: tự khớp đúng 27/40, không nhận sai |
| E3: tên trên trang dịch Việt | 40 tên trên 2 trang, 2 đúng; không trang nào ghi tên gốc tiếng Trung |
| E4: bảng xếp hạng Fanqie | 9/17 tên có bản dịch Việt, chỉ 3/17 có trên piaotia |
| E5: cả luồng | Đúng 3/7 (bản cũ 0/7), từ chối đúng 6/6; chỉ 13 video có đáp án |
| Truyện có tên Trung tin cậy | 9 (4 máy tự khớp, 5 kiểm tay) |

**Kết luận số liệu:** khâu khớp tên đã tốt; **điểm nghẽn là đầu vào** (video đúng loại quá ít, tên truyện không được nói ra) và **nguồn tra quá hẹp** (piaotia thiếu truyện hot của Fanqie/Qidian).

**Chưa làm:** TikTok (mới có dán danh sách URL tay; kế hoạch dùng hashtag và kênh qua trang công khai, không đăng nhập), giao diện radar đầy đủ hơn (đang làm ở dự án truyện), kho "video đã giải", tự kiểm link còn sống.

### 3.3 NIE (hệ thống AI viết truyện)

- Bản harness v2 (thể loại, dàn ý tập/arc, trí nhớ dài, kiểm trạng thái nhân vật, đo chi phí, lệnh viết thử `python -m nie_core.trial`) và CD trên PC đã vào `main` (theo báo cáo: 614 test đạt, `main` ở `856e063`).
- Chạy giả bằng model giả: 5 thể loại × 3 chương và 70 chương chạy ổn; ước khoảng 0,035 USD/chương giờ cao điểm.
- **Viết thử thật 3 chương đã được duyệt** (DeepSeek flash viết, v4-pro chấm, trần 0,5 USD, giờ thấp điểm; thêm tới chương 5 nếu 3 chương dưới 0,25 USD). **Chưa chạy** vì cần phiên trên PC. Chủ hệ thống tự ghi quyền tác phẩm riêng (rights grant) trên PC.
- Chưa nối với web. Đây là nguồn nội dung duy nhất web sẽ tự đăng.

### 3.4 Nghiên cứu "tìm truyện tốt hơn" (xong, 13/12)

Tài liệu đầy đủ (Claude Doc, chỉ chủ hệ thống mở được): https://claude.ai/artifact/STv2ckyEn8DaD82RJiPPRW. Ý chính:
- Đổi thứ tự: lấy tên mà người thật đã nói ra (mô tả, bình luận ghim, câu trả lời trong bình luận) trước, rồi khớp **tên Việt với tên Việt** trên trang dịch Việt, sau cùng mới sang tên gốc Trung.
- Đưa **bảng xếp hạng Trung** (Fanqie 巅峰榜 top 30 ra ngày 1 hằng tháng, Qidian 月票榜) lên làm nguồn biết trước truyện hot.
- Theo dõi danh sách kênh review và truyện audio chọn tay (đọc danh sách video của kênh chỉ tốn 1 đơn vị quota YouTube) thay vì tìm chung bằng từ khóa.
- Nhánh mới đáng thử: **phim ngắn có truyện gốc**. Theo báo cáo chuyển thể IP văn học mạng 2025, khoảng 62–70% phim ngắn nổi bật chuyển thể từ truyện mạng (phần lớn Fanqie). Đường khớp: tên phim lồng tiếng Việt → tên phim Trung → truyện gốc.
- Bỏ nhóm kể lại truyện tranh khỏi radar truyện Trung (nhiều truyện tranh Hàn).

### 3.5 Thiết kế tính năng "dán link video để tìm truyện" (đang làm)

Một thread của kênh trợ lý đang viết bản thiết kế chi tiết (bắt đầu 13/12). Khi xong sẽ có link riêng; phần này sẽ được cập nhật. Ý tưởng đã thống nhất với chủ hệ thống:
1. Người đọc dán link TikTok/YouTube (hoặc Chia sẻ → Tìm Truyện). Hệ thống lấy tiêu đề, mô tả, phụ đề, lời đọc, chữ trên hình, bình luận; trả về 1–3 truyện kèm độ chắc chắn và link đọc.
2. Khóa khớp mạnh nhất: **tên nhân vật đọc theo Hán Việt** (Lâm Phong, Tiêu Viêm...), đổi ngược ra chữ Hán rồi dò trong kho truyện Trung; cộng tên truyện, tác giả.
3. Mỗi video giải một lần, lưu vĩnh viễn; người sau dán cùng video có kết quả ngay. Học theo kênh (kênh review hay lấy truyện từ vài nguồn quen).
4. Giải trước video đang hot của các kênh lớn.
5. Không tìm ra thì đưa vào hàng "Ai biết tên truyện?" cho cộng đồng trả lời, báo người hỏi khi có đáp án.
6. Kéo người đọc tới: hợp tác kênh review gắn link Tìm Truyện vào mô tả; bot Messenger/Zalo nhận link. **Không tự bình luận hàng loạt.**
7. Bắt đầu nhỏ: một ô "Dán link video" và bộ 30 video mẫu; đạt từ 80% đúng mới mở rộng.

Lưu ý kỹ thuật đã kiểm: máy chủ đám mây bị chặn khi lấy phụ đề, lời đọc, bình luận từ TikTok/YouTube, nên phần giải video phải chạy trên PC ở nhà (giống crawler).

---

## 4. Quyết định và quy tắc làm việc

**Ràng buộc kỹ thuật bất biến** nằm ở `CLAUDE.md` (không tự dịch, route quản trị chỉ ở `app/routes/admin.py`, crawler fail-closed, dữ liệu cào là không tin cậy, migration portable, không tăng số worker...). Thêm cho giai đoạn này:

1. **Không gọi DeepSeek tự động.** `auto_translate` vẫn `false`. Mọi việc tốn tiền DeepSeek/Jev cần chủ hệ thống duyệt kèm trần tiền.
2. **Link bản dịch: chỉ thông tin mô tả + link.** Không tải hay lưu nội dung chương của trang khác. Đọc robots.txt, giãn ít nhất 3 giây mỗi lượt, không đăng nhập, gặp chặn thì dừng trang đó, không tìm đường vòng. Ưu tiên nguồn chính thống hoặc miễn phí. Có công tắc gỡ từng link (dùng lại sổ bản quyền).
3. **Không đăng gì ra ngoài khi chưa duyệt:** bình luận, trả lời, video trên YouTube/TikTok luôn là nháp chờ duyệt tay (radar mặc định dry-run, hạn mức ngày, công tắc dừng).
4. **Không dùng tài khoản TikTok/YouTube của chủ hệ thống để cào.** Chỉ đọc trang công khai và API chính thức.
5. **Được tự merge PR và tự deploy khi xong**, với điều kiện CI xanh; sau deploy kiểm lại web thật (`/health/live` trả `release` là commit đang chạy).
6. **Giao diện người đọc:** dựng với dữ liệu thật, chụp màn hình 1440px và 390px, tự rà, gửi chủ hệ thống duyệt **trước** khi merge bố cục.
7. **Việc nhỏ, đảo ngược được thì tự quyết;** việc lớn, tốn tiền, chạm DB thật (xóa, migration trên Neon) thì hỏi. Trước khi xóa dữ liệu trên Neon phải sao lưu (nhánh Neon).
8. **Không ghi khóa, mật khẩu, chuỗi bí mật, tên thật hay đường dẫn máy riêng vào repo** (repo công khai).
9. Viết tài liệu, PR, thông báo bằng tiếng Việt, gọi chủ hệ thống là "bạn".

---

## 5. Việc đã dừng

| Việc | Trạng thái khi dừng | Làm gì bây giờ |
| --- | --- | --- |
| Đọc thành tiếng (TTS) VieNeu trên web | PR #22 đã merge: nút tai nghe, tô chữ theo tiếng, giọng thiết bị dự phòng. Chưa làm: tạo audio VieNeu trên PC, Cloudflare Tunnel cho audio, biến `AUDIO_BASE_URL` | Để nguyên mã. Không dựng Tunnel, không tạo audio, không đặt biến |
| Extension Chrome đọc VieNeu trên trang khác | Đang làm ở một thread của dự án truyện | Dừng, không mở PR mới |
| App Android native | PR #21 mở, APK build được trên Actions, chưa có khóa ký | Không merge, không tạo khóa ký. Giữ PR |
| Đăng truyện dịch (DeepSeek) lên web | 9 chương dịch thử chưa đăng | Không đăng. Web chỉ đăng truyện AI viết |
| Giọng đọc cho video riêng của radar (VieNeu/Piper) | Câu hỏi chọn giọng còn treo | Không cần trả lời lúc này |

---

## 6. Lộ trình ưu tiên tiếp theo: tìm truyện và tìm link

Mỗi bước có tiêu chí xong. Làm theo thứ tự; bước nào chỉ cần mã thì làm trên cloud, bước nào cần mạng nhà (YouTube, TikTok, trang truyện) thì chạy trên PC.

### Bước 0. Dọn trạng thái (nhanh)
- Rà và merge radar #13, #14, #11 nếu CI xanh (xử lý xung đột nếu có). Merge web #17.
- Đóng việc TTS/Android theo mục 5.
- Xong khi: không còn PR treo ngoài #21; README radar và web không còn hứa tính năng đã dừng.

### Bước 1. Bộ đo chuẩn (làm trước mọi cải tiến)
- Bộ 30 video mẫu có đáp án (tên truyện, tên gốc, link đọc đúng), trộn Shorts, video dài, TikTok; gồm cả video không nói tên. Dùng lại `docs/gold-template.jsonl` và 13 video có đáp án của E5 trong radar.
- Lệnh đo in: tỉ lệ ra đúng truyện ở vị trí 1 và trong top 3, tỉ lệ từ chối đúng, tỉ lệ có link đọc còn sống, thời gian giải mỗi video, chi phí.
- Xong khi: có con số gốc cho luồng hiện tại. Ngưỡng để mở rộng: **≥80% đúng ở top 3**.

### Bước 2. Kho "video đã giải" (nền của trả lời tức thì)
- Bảng mới (đặt ở web, trên Neon) theo khóa `nền tảng + mã video`: tên truyện Việt, tên gốc, tác giả, độ tin, nguồn chứng cứ (mô tả, bình luận, tên nhân vật...), danh sách link đọc kèm trạng thái và lần kiểm cuối, trạng thái duyệt. Chỉ thêm cột/bảng, migration portable.
- Radar trên PC ghi vào kho này (qua API quản trị có khóa, giống `/api/admin/proposals/import`, giới hạn kích thước).
- Xong khi: một video radar đã giải tra được trên web bằng URL, không đánh thức radar.

### Bước 3. Ô "Dán link video" trên web
- Trang công khai nhận link TikTok/YouTube, chuẩn hóa URL (rút mã video, chặn URL lạ), tra kho. Có sẵn: trả kết quả ngay. Chưa có: đưa vào hàng đợi cho PC giải, báo "đang tìm", cho người đọc để lại đăng nhập để được báo khi xong. Rate limit, không gọi mạng ngoài từ Render.
- Dữ liệu trả về hiển thị bằng auto-escape/`textContent`, link ngoài `rel="nofollow noopener"`.
- Giao diện theo quy tắc 4.6 (chụp 1440/390, duyệt trước khi merge).
- Xong khi: 30 video mẫu dán vào đều ra kết quả hoặc trạng thái chờ đúng.

### Bước 4. Săn video viral và giải trước (trọng tâm chủ hệ thống nhấn mạnh)
- **Nguồn:** YouTube Shorts và video dài tách riêng (đã có); danh sách kênh review và truyện audio chọn tay, đọc video mới qua `playlistItems` (1 đơn vị quota); TikTok qua hashtag (#reviewtruyen, #truyenaudio...) và kênh đã biết, trang công khai, không đăng nhập, dừng khi bị chặn.
- **Chấm viral:** lượt xem/giờ theo từng loại (Shorts ngưỡng 20, video dài 100, đo lại sau), kèm tốc độ tăng giữa hai lần quét.
- **Lọc sớm:** bỏ phim, truyện tranh, anime, truyện Việt tự viết ngay lúc quét (đã có, tiếp tục chỉnh). Video phim ngắn: thử nhánh "phim ngắn → truyện gốc" (bước 6).
- **Lịch:** quét vài lần mỗi ngày trên PC, giải video mới theo thứ tự viral, giới hạn số lượt DeepSeek mỗi ngày.
- Xong khi: đo được **tỉ lệ có sẵn đáp án** (trong các video người dán, bao nhiêu % đã giải trước). Ghi số này vào file này.

### Bước 5. Giải tên truyện tốt hơn
Theo thứ tự tín hiệu: mô tả và bình luận ghim (nhãn "Tên truyện:", "Tác phẩm:"), câu trả lời trong bình luận, tên truyện nói trong lời đọc, **tên nhân vật Hán Việt**, tác giả; khớp với chỉ mục mở rộng; LLM chỉ được **chọn** trong ≤5 ứng viên hoặc trả không biết; còn lại vào hàng chờ duyệt. Ghi bí danh khi người duyệt xác nhận để lần sau tự khớp.
- Mở rộng chỉ mục ngoài piaotia: bảng xếp hạng Fanqie/Qidian hằng tháng (qua trang công khai, kiểm điều khoản trước), và **tên Việt trên trang dịch Việt** (khớp Việt–Việt, vì tên trong video là tên người dịch Việt đặt).
- Xong khi: bộ đo bước 1 vượt 80% top 3.

### Bước 6. Tìm link bản dịch và giữ link sống
- Dựa trên radar #14. Thêm trang nguồn khi kiểm xong robots và điều khoản. Chủ hệ thống chưa chọn danh sách trang ưu tiên; mặc định: trang miễn phí, nhiều chương, cập nhật đều.
- Chấm độ tin cho từng link: khớp tên và tác giả, số chương, còn truy cập được. Kiểm lại link định kỳ, đánh dấu chết, đổi thứ tự.
- Có công tắc gỡ từng link và từng trang nguồn khi bị khiếu nại.
- Xong khi: mỗi truyện trong kho có ít nhất một link sống được kiểm trong 7 ngày gần nhất (hoặc ghi rõ "chưa có bản dịch").

### Bước 7. Sau khi tìm truyện chạy tốt
- Nối NIE với web: đăng truyện AI viết (sau khi viết thử 3 chương đạt).
- Bật Worker trang tĩnh trên Cloudflare khi lượng người đọc cần.
- Hợp tác kênh review, bot Messenger/Zalo.

---

## 7. Rủi ro và việc chờ chủ hệ thống

**Việc chờ chủ hệ thống tự làm** (không ai làm thay được):
1. **Cloudflare:** tạo Request Header Transform Rule `X-Origin-Verify` với chuỗi bí mật, và dán cùng chuỗi vào biến `CLOUDFLARE_ORIGIN_SECRET` trên Render. Không gấp; chưa làm thì web vẫn chạy.
2. **Mật khẩu admin mới:** đặt `ADMIN_PASSWORD_HASH` trên Render (cách tạo hash: `python -m app.auth hash-password`, hoặc lệnh trong chat dự án truyện).
3. **CD qua GitHub cho web (tùy chọn):** Render Auto-Deploy Off, environment `render-production`, secrets `RENDER_DEPLOY_HOOK_URL`, `RENDER_API_KEY`, `NEON_API_KEY`, vars `RENDER_SERVICE_ID`, `NEON_PROJECT_ID`, `ENABLE_RENDER_CD=true` (`docs/CI_CD.md`). Hiện Render tự deploy mỗi lần merge `master`, chưa có sao lưu Neon tự động trước deploy.
4. **Cài tự cập nhật trên PC** cho radar và NIE (PowerShell 7, lệnh `install` trong `docs/CD.md` của từng repo), nếu dự án truyện chưa làm xong.
5. **Viết thử NIE:** ghi quyền tác phẩm riêng trên PC và để phiên PC chạy 3 chương (đã duyệt trần 0,5 USD).
6. **Bật PC và mở app Claude:** PC mất kết nối lúc 16:10 ngày 13/12; các việc trên PC chỉ chạy tiếp khi máy bật.

**Câu hỏi cần chủ hệ thống trả lời:**
1. **153 truyện cũ trên Neon:** trước đó đã chốt bỏ để cào lại bằng truyện viral. Theo định hướng mới web không đăng truyện dịch, nên cần quyết lại: giữ làm kho thông tin mô tả để khớp, hay xóa sạch (sau sao lưu). Lệnh dọn 3.342 chương (PR #11) và việc dịch tên 153 truyện chờ quyết định này.
2. **Trang nguồn link bản dịch ưu tiên** (dự án truyện đã hỏi lúc 16:12 ngày 13/12). Mặc định nếu không chọn: miễn phí, nhiều chương, cập nhật đều.

**Rủi ro:**
- **Pháp lý:** chỉ dẫn link thường không bị coi là sao chép, nhưng cố ý dẫn tới trang biết là vi phạm vẫn có thể bị coi là hỗ trợ vi phạm. Giảm rủi ro: ưu tiên nguồn chính thống, ghi "tham khảo", có công tắc gỡ link, không đăng hàng loạt. Đây không phải tư vấn pháp lý.
- **Nền tảng:** bình luận kèm link hàng loạt trái điều khoản YouTube/TikTok (xóa bình luận, khóa kênh). YouTube siết kiếm tiền với nội dung sản xuất hàng loạt từ 15/07/2025.
- **Bị chặn:** TikTok và trang truyện có thể chặn hoặc đổi cấu trúc; Render và máy cloud không cào được (chỉ PC nhà). Piaotia khai `ai-train=no` trong robots.txt.
- **Hạn mức miễn phí:** Render 5 GB băng thông ra/tháng (hết là web tắt tới tháng sau), Neon 100 giờ máy/tháng, YouTube 10.000 đơn vị quota/ngày (search.list trần 100 lượt/ngày). Ví DeepSeek còn khoảng 0,9 USD dùng chung web và NIE; Jev khoảng 5 USD.
- **Phụ thuộc PC:** mọi việc cào và giải video cần PC bật; cần cảnh báo trên `/admin` (dải trạng thái PR #19) và hàng đợi bền để không mất việc khi PC tắt.
- **Dữ liệu đầu vào loãng:** chỉ khoảng 7% video "review truyện" là truyện chữ dịch từ Trung; phải lọc sớm và chọn nguồn đúng, nếu không mọi cải tiến khớp tên không có tác dụng.

---

## 8. Tài liệu chi tiết

Web (repo này): `CLAUDE.md` (ràng buộc), `docs/RADAR.md` (nối radar), `docs/RIGHTS.md` (bản quyền, gỡ một chạm), `docs/CHIU_TAI.md` (chịu tải, việc bật Cloudflare), `docs/CI_CD.md` (deploy), `docs/CLOUDFLARE.md`, `docs/STORAGE.md`, `docs/IDEA_SEARCH.md`, `docs/AUDIO.md` (TTS, đang dừng), `docs/OPERATIONS.md`, `docs/BACKUP.md`. Lưu ý: `README.md` và `docs/ARCHITECTURE.md` còn mô tả mô hình dịch cũ và SQLite; số liệu hiện hành lấy theo file này và `CLAUDE.md`.

Radar: `README.md`, `docs/PLAN.md`, `docs/TIM-TRUYEN-GOC.md` (các cách tìm truyện gốc và số liệu), `docs/NOI-VOI-WEB-DICH.md`, `docs/CD.md`, `docs/experiments/KET-QUA-E1-E5.md` (trong PR #11).

NIE: `README` và `docs/operations/CD.md` trong repo NIE.

Khi cập nhật hiện trạng, sửa trực tiếp file này (ghi ngày ở đầu file) để phiên sau không phải gom lại từ đầu.
