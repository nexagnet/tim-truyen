# Sao lưu và khôi phục Neon (đợt 5)

Mục tiêu: có bản sao ngoài Neon, kiểm tra được, khôi phục được vào một nơi MỚI trước khi đụng bản thật. Chi phí 0: chạy trên PC ở nhà (không dùng R2 hay dịch vụ trả phí).

## Điều kiện
- PC có `pg_dump` và `pg_restore` (cài PostgreSQL client tools, bản chính ≥ bản Neon đang dùng; Windows: bộ cài PostgreSQL, chỉ chọn "Command Line Tools").
- `DATABASE_URL` của Neon trong `.env` hoặc biến môi trường. Mật khẩu được đưa qua biến môi trường `PG*`, không nằm trong tham số lệnh.

## Sao lưu
```bash
python scripts/backup_neon.py backup --out D:\backups\truyen --keep 14
```
Ra file `truyen-YYYYMMDD-HHMM.dump` (nén, định dạng custom). Script tự kiểm tra file đọc được và có bảng; hỏng thì xoá và báo lỗi. Giữ 14 bản mới nhất.
Chạy hằng ngày bằng Task Scheduler (Windows):
```
schtasks /Create /SC DAILY /ST 03:30 /TN "TruyenBackup" /TR "cmd /c cd /d C:\duong\dan\truyen-dich-viet && .venv\Scripts\python.exe scripts\backup_neon.py backup --out D:\backups\truyen --keep 14"
```
Nên chép thư mục đó lên ổ ngoài hoặc Google Drive cá nhân hằng tuần (bản sao ngoài PC). Đừng đưa file dump vào repo hay GitHub Actions artifact: nó chứa tài khoản và email độc giả.

Dung lượng: số liệu STORAGE.md cho thấy nội dung raw là phần lớn; nếu file quá lớn, tăng chỉ số `CRAWLER_RAW_BUDGET_MB` hoặc chỉ giữ dump hằng tuần.

## Kiểm tra bản sao
```bash
python scripts/backup_neon.py verify D:\backups\truyen\truyen-20261212-0330.dump
```
Chạy thử khôi phục mỗi tháng một lần (bên dưới) để chắc bản sao dùng được.

## Khôi phục (luôn vào nơi MỚI)
1. Trong Neon: tạo **branch mới** từ branch chính (hoặc một database trống), lấy chuỗi kết nối của nó.
2. `python scripts/backup_neon.py restore FILE.dump --target-url "<chuỗi kết nối branch mới>"`. Script từ chối nếu đích trùng `DATABASE_URL` đang chạy.
3. Kiểm tra số dòng: `SELECT count(*) FROM novels; SELECT count(*) FROM chapters;`.
4. Muốn chuyển sang bản đã khôi phục: đổi `DATABASE_URL` trên Render (và PC) sang chuỗi mới, deploy lại. Giữ branch cũ vài ngày rồi mới xoá.

## Lớp bảo vệ thứ hai của Neon
- **Branch trước khi deploy lớn**: tạo branch từ branch chính ngay trước khi deploy đợt có migration (bản sao tức thời, miễn phí trong hạn mức). Mọi cột/bảng mới trong PR này chỉ THÊM, không xoá.
- Gói free của Neon có cửa sổ khôi phục theo thời điểm (point-in-time) ngắn; đừng coi nó thay cho file dump.
