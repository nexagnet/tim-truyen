# Nội dung và SEO (đợt 4)

## Tìm kiếm không dấu
`Novel.search_text` giữ bản đã bỏ dấu của tên, tác giả, mô tả (cập nhật tự động khi lưu; `init_db` điền cho truyện cũ). `catalog.search_filter` khớp cả cột này nên gõ "dau pha" vẫn ra "Đấu Phá".

## Việt hoá tên truyện (tốn tiền, chỉ chạy khi chủ duyệt)
```bash
python scripts/vietnamize.py                 # liệt kê ứng viên, KHÔNG gọi API
python scripts/vietnamize.py --preview --limit 10   # gọi DeepSeek, KHÔNG ghi DB
python scripts/vietnamize.py --apply --limit 50 --max-cost-usd 0.5
python scripts/vietnamize.py --unihan        # gợi ý âm Hán Việt từ Unihan (không API)
```
Cần `DEEPSEEK_API_KEY` trong môi trường. Có trần chi phí `--max-cost-usd` (mặc định 0.5). Kết quả ghi vào `novels.title_vi` / `description_vi`; mẫu ưu tiên bản Việt khi có.

## Trang pháp lý
`/gioi-thieu`, `/lien-he`, `/dmca`, `/dieu-khoan`, `/chinh-sach-bao-mat` (nội dung mẫu trong `app/legal.py`, chủ site cần đọc và sửa). Cấu hình: `SITE_NAME`, `CONTACT_EMAIL`.

## Sitemap
`/sitemap.xml` (chỉ mục) → `/sitemap/pages.xml` (trang chính, thể loại, xếp hạng, pháp lý) + sitemap truyện đã dịch. Các route sitemap/robots nhận cả HEAD. Đặt `SITE_URL` để URL tuyệt đối đúng tên miền.

## Trang thể loại
Bộ lọc `?status=`, `?sort=`, `?translated=1`, phân trang giữ nguyên bộ lọc.
