# Cào định kỳ và kiểm tra dữ liệu gốc

Dữ liệu tiếng Trung chỉ có giá trị khi được cào lại thường xuyên: truyện đang ra có chương mới,
và chương cũ có thể được nguồn sửa. Lượt cào định kỳ **chỉ cào, không bao giờ dịch**.

## Một lượt cào

```
python -m scripts.scheduled_sync --dry-run          # xem thứ tự sẽ cào
python -m scripts.scheduled_sync --novels 30        # cào 30 truyện, truyện được đọc nhiều trước
```

Thứ tự: lượt xem, lượt lưu tủ, yêu cầu dịch, đánh giá của độc giả, rồi đề cử tháng của nguồn.
Truyện đã hoàn thành bị bỏ qua (thêm `--include-finished` để cào cả).

Lịch sự với nguồn:

| Giới hạn | Mặc định | Đổi ở đâu |
|---|---|---|
| Khoảng cách tối thiểu giữa hai request | 1 giây (2 giây khi chạy theo lịch) | env `CRAWLER_MIN_INTERVAL_SECONDS` (0.5–30) |
| Nghỉ giữa hai truyện | 10 giây (15 theo lịch) | `--pause` |
| Số chương gốc tối đa mỗi truyện mỗi lượt | 60 | env `CRAWLER_MAX_RAW_PER_SYNC` |
| Thời lượng tối đa một lượt | 50 phút | `--max-minutes` |
| Số trang tối đa một chương | 10 | `MAX_CHAPTER_PAGES` trong `app/crawler/base.py` |

Chương nhiều trang được ghép đủ mới lưu. Thiếu một trang thì chương đó báo lỗi và
không lưu gì (lượt sau thử lại). Chương lưu từ trước mà bị cắt được đánh dấu "chờ cào lại"
và không được gửi đi dịch cho tới khi cào đủ.

## Đặt lịch trên Windows (Task Scheduler)

1. Mở PowerShell trong thư mục repo (đã có `.venv` và file `.env` với `DATABASE_URL`).
2. `powershell -ExecutionPolicy Bypass -File deploy\windows\register-scheduled-sync.ps1`
   (mặc định 6 tiếng một lần từ 03:00; đổi bằng `-EveryHours 12 -Start 02:30`).
3. Kiểm tra: mở Task Scheduler, tìm "TruyenDichViet - Cao dinh ky", bấm Run, xem
   `logs\scheduled-sync-YYYYMMDD.log`.
4. Gỡ: `Unregister-ScheduledTask -TaskName "TruyenDichViet - Cao dinh ky" -Confirm:$false`.

Task chỉ chạy khi có mạng, không chạy chồng hai lượt, tự dừng sau 55 phút. Máy tắt thì
lượt bị lỡ chạy bù khi máy bật lại. Mỗi lượt kết thúc bằng `check_raw_data`, nên log luôn
có số liệu mới nhất.

## Kiểm tra dữ liệu

```
python -m scripts.check_raw_data          # vài giây, chỉ đếm bằng SQL
python -m scripts.check_raw_data --full   # đọc mọi chương, chạy bộ lọc thật (chậm)
```

Trang quản trị: **Dữ liệu gốc** (`/admin/data-check`) hiện cùng số liệu và danh sách
"Lời tác giả", "Ảnh minh hoạ", "Chờ cào lại" để xem và đổi tay. Mã thoát 1 khi có chương
bị cắt, chờ cào lại, truyện thiếu bìa, hoặc quá `--stale-days` ngày không cào.

## Dọn dữ liệu đã cào trước bộ lọc

```
python -m scripts.clean_raw_content --report clean-report.md   # chạy thử, ghi báo cáo đầy đủ
python scripts/backup_neon.py backup --out D:/backups            # sao lưu trước
python -m scripts.clean_raw_content --apply                     # ghi (tự sao lưu các dòng đổi)
python -m scripts.clean_raw_content --restore backups/clean-raw-....jsonl.gz   # khôi phục nếu cần
```

Mẫu quảng cáo nằm trong `app/crawler/ad_patterns.toml`; thêm mẫu không cần sửa code.
Bìa: `python -m scripts.fix_covers` (chạy thử) rồi `--apply`.
