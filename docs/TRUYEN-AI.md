# Truyện AI viết (nối NIE với web)

NIE (`novel-intelligence-engine`) chạy trên PC của chủ site và viết truyện. Web không gọi NIE và NIE không gọi web: chủ site xuất một truyện từ NIE rồi nạp tệp đó vào đây. Không bước nào gọi DeepSeek hay dịch gì.

## Cách nạp

1. Trên PC, xuất truyện từ NIE: `GET http://127.0.0.1:8000/api/v1/writing/projects/{id}/export?format=json` (lưu thành `story.json`).
2. Nạp vào web, một trong hai cách:
   - Máy giữ `DATABASE_URL`: `python -m scripts.import_ai_story story.json`
   - Đã đăng nhập admin: `POST /api/admin/ai-stories/import` với nội dung tệp (cần CSRF như mọi route admin).
3. Nạp lại tệp dài hơn thì truyện được cập nhật, chương mới được thêm, chương không đổi giữ nguyên. Không bao giờ nhân đôi.

Mỗi lần nạp tối đa 300 chương; mỗi chương tối đa 100.000 ký tự.

## Cái gì được đăng

- Truyện thành một dòng `novels` với `source_name = "nie"`, `source_url = "nie://<external_id>"`, `rights_status = "original"` (tự sáng tác), `visibility = "public"`.
- Chương NIE ghi `needs_review: true` (viết ra còn lỗi chưa ai chấp nhận) hoặc thiếu trường này thì **không đăng**; kết quả trả về số `held`. Chương đã đăng từ trước không bị gỡ khi lần xuất sau gắn cờ lại.
- Thể loại NIE đổi sang thể loại của site: tiên hiệp → `vo-hiep`, huyền huyễn → `huyen-huyen`, đô thị hệ thống / tổng tài ngôn tình / trọng sinh → `do-thi`, còn lại → `khac`.
- Truyện hiện trên `/truyen-ai` như mọi truyện đọc được. Trang này chưa lọc riêng truyện AI (còn liệt kê cả truyện dịch đã có chữ Việt); muốn chỉ truyện AI thì thêm điều kiện `source_name = "nie"` ở `ai_stories_view` và `featured_novels`, rồi sửa các test trang chủ đang dựa vào hành vi cũ.

## Cái gì không chạm tới truyện AI

Crawler (đồng bộ nguồn, `scripts/scheduled_sync.py`, khám phá), hàng đợi dịch hàng loạt và `start_translation` đều bỏ qua truyện có `source_name = "nie"`, vì truyện không có nguồn để cào hay bản gốc để dịch. Tệp xuất phải có `format: nie-web-export/1` và `ai_generated: true`, nếu không bị từ chối.

Dải trạng thái trên `/admin` ghi "Hệ thống tự viết truyện (NIE)" là đang nối sau mỗi lần nạp.
