# Nối với viral-novel-radar

Radar tìm truyện qua video review, tra truyện gốc tiếng Trung rồi **đề xuất** sang đây. Nối hai chiều, không có chỗ nào tự dịch.

```
truyen-dich-viet --export_catalog--> catalog.jsonl --> radar (tra truyện gốc, biết truyện nào đã có bản dịch + URL)
radar --proposals.jsonl--> import_proposals / POST /api/admin/proposals/import --> hàng chờ duyệt (/admin/proposals)
```

## Chiều đi: danh mục cho radar (chạy ở máy giữ DATABASE_URL)
```
python -m scripts.export_catalog --out catalog.jsonl --site-url https://<tên-miền>
```
Mỗi dòng: `title_zh, title_vi, author, blurb, site, url, novel_id, total_chapters, translated_chapters, web_path, web_url`.
Chạy lại sau mỗi lần nạp/dịch thêm để radar thấy bản dịch mới.

## Chiều về: đề xuất vào hàng chờ
- File: `python -m scripts.import_proposals proposals.jsonl` (radar: `vnradar handoff --jsonl proposals.jsonl`).
- Hoặc admin: `POST /api/admin/proposals/import` `{"rows":[...]}` (tối đa 100 dòng, tổng body ≤ 64 KB).
- URL nguồn phải qua `canonical_url()` (HTTPS, host trong `CRAWLER_ALLOWED_HOSTS`); dòng sai được báo, không làm hỏng cả lô.
- URL đã có trong thư viện hoặc đã đề xuất (kể cả đã bị loại) thì bỏ qua.

## Duyệt
`/admin/proposals`: Duyệt / Loại, rồi "Nạp mục lục" (gọi đúng đường `/api/novels/crawl`: lấy thông tin + danh sách chương).
**Không bước nào gọi DeepSeek.** Dịch vẫn là thao tác riêng ở trang truyện (`auto_translate` vẫn `false`).
