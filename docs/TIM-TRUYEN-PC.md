# Tìm qua video: cài và chạy trên PC ở nhà

Render không mở được YouTube và TikTok, nên mọi việc mở video chạy trên PC ở nhà, như worker dịch. PC đọc và ghi Neon; Render chỉ đọc kết quả. Thiết kế chung ở `docs/TIM-TRUYEN-QUA-VIDEO.md` (mục 3, 5, 12).

Trên PC có hai việc:

| Việc | Lệnh | Khi nào |
| --- | --- | --- |
| Giải trước video viral rồi nạp lên web | radar `discover`, `extract`, `ideas`, `match`, `translations`, `export-solutions`, rồi web `bridge import` | Hằng ngày |
| Giải gấp link người đọc vừa dán | web `python -m app.lookup.bridge run` (gọi radar `vnradar solve`) | Chạy liên tục khi PC bật |

Trong tài liệu này, `<web>` là thư mục repo web (tim-truyen) và `<radar>` là thư mục repo viral-novel-radar. Nên đặt cả hai ở đường dẫn không có dấu cách.

## 1. Cài một lần

1. Kéo bản mới của cả hai repo (máy đã có CD thì tự kéo).
2. Radar, trong `<radar>`:
   ```
   python -m venv .venv
   .venv\Scripts\pip install -e .[asr]
   ```
   `ffmpeg` và `tesseract` phải nằm trên PATH (xem README của radar). Cần sẵn: danh mục (`data/catalog.jsonl` do `python -m scripts.export_catalog` của web ghi), chỉ mục `vnradar index-source`, file Unihan và kho tên nhân vật nếu đã chạy.
3. Web, trong `<web>`: `.venv` như cho worker dịch, `.env` có `DATABASE_URL` trỏ Neon.
4. Thêm hai biến vào `<web>\.env` (chỉ tên biến ở đây, giá trị là đường dẫn trên máy):
   ```
   LOOKUP_SOLVER_CMD=<radar>\.venv\Scripts\vnradar.exe solve --json --links
   ```
   và đặt biến môi trường người dùng Windows `VNR_HOME` là `<radar>`:
   ```
   setx VNR_HOME "<radar>"
   ```
   Cầu nối chạy lệnh radar từ thư mục web; `VNR_HOME` đưa radar về thư mục của nó để đọc đúng `.env` và `data/vnr.db`.
5. Không ghi khóa API, chuỗi kết nối hay mật khẩu vào repo hay vào tài liệu. Chúng chỉ nằm trong `.env` trên máy.

`--links` tra link bản dịch ở các trang dịch (chậm vài chục giây, theo robots.txt). Không thêm `--llm`: cờ đó gọi DeepSeek và tốn tiền, chỉ bật khi chủ hệ thống đồng ý.

## 2. Chạy thử với Neon nhánh phụ trước

1. Trong Neon, tạo nhánh phụ từ nhánh chính (ví dụ `thu-tim-qua-video`) và lấy chuỗi kết nối của nhánh đó.
2. Mở PowerShell trong `<web>`, đặt `DATABASE_URL` của nhánh phụ **chỉ cho cửa sổ này**:
   ```
   $env:DATABASE_URL = "<chuỗi kết nối nhánh phụ>"
   .venv\Scripts\python -m app.lookup.bridge import <radar>\data\solutions.jsonl
   .venv\Scripts\python -m app.lookup.bridge run --once
   ```
   Lệnh đầu in số dòng nhận, bỏ qua, lỗi kèm lý do. Lệnh thứ hai nhận một yêu cầu đang chờ (nếu có) và gọi radar.
3. Thử radar riêng một link: trong `<radar>`, `.venv\Scripts\vnradar.exe solve --json <link YouTube>` phải in đúng một dòng JSON.
4. Chạy web trên máy với nhánh phụ (`uvicorn app.main:app`), mở `/tim-qua-video` và `/admin/tim-qua-video`, dán vài link trong `docs/lookup-gold.jsonl`.
5. Đo: `.venv\Scripts\python -m scripts.lookup_eval` (cần bộ 30 video mẫu đã điền đáp án).
6. Ổn thì xóa nhánh phụ và chuyển sang Neon thật (bỏ `$env:DATABASE_URL`, dùng `.env`).

## 3. Lịch hằng ngày (giải trước)

Một task Windows chạy mỗi sáng, ví dụ 05:30, trong `<radar>` rồi `<web>`:

```
cd <radar>
.venv\Scripts\vnradar.exe discover --kind all
.venv\Scripts\vnradar.exe extract
.venv\Scripts\vnradar.exe ideas --no-use-llm
.venv\Scripts\vnradar.exe match
.venv\Scripts\vnradar.exe translations
.venv\Scripts\vnradar.exe export-solutions --out data\solutions.jsonl
cd <web>
.venv\Scripts\python -m app.lookup.bridge import <radar>\data\solutions.jsonl
```

- `ideas --no-use-llm` chỉ dùng luật, 0 đồng. Bỏ `--no-use-llm` là gọi DeepSeek (mỗi video vài lượt), chỉ khi chủ hệ thống đồng ý.
- `export-solutions` chỉ xuất video có kết quả mới hoặc đổi, nên file nhỏ. Muốn nạp lại hết: thêm `--all`.
- Đáp án do người đọc hoặc người duyệt chốt trên web không bị lần nạp này ghi đè.

Đăng ký task (PowerShell, sửa đường dẫn và giờ; lưu các dòng trên thành `<radar>\tim-qua-video-hang-ngay.ps1` trước):

```
$a = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-ExecutionPolicy Bypass -File <radar>\tim-qua-video-hang-ngay.ps1"
$t = New-ScheduledTaskTrigger -Daily -At 05:30
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "TimTruyen - Giai video hang ngay" -Action $a -Trigger $t -Settings $s
```

## 4. Cầu nối giải gấp (chạy liên tục)

```
cd <web>
.venv\Scripts\python -m app.lookup.bridge run --interval 20
```

Đăng ký chạy khi đăng nhập và tự khởi động lại khi lỗi:

```
$a = New-ScheduledTaskAction -Execute "<web>\.venv\Scripts\python.exe" -Argument "-m app.lookup.bridge run --interval 20" -WorkingDirectory "<web>"
$t = New-ScheduledTaskTrigger -AtLogOn
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 99 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "TimTruyen - Cau noi tim qua video" -Action $a -Trigger $t -Settings $s
```

Khi PC tắt, link người đọc dán nằm trong hàng chờ; web báo "sẽ có kết quả khi máy giải bật lại". Mỗi yêu cầu có lease 10 phút và thử tối đa 3 lần, nên tắt máy giữa chừng không làm mất yêu cầu. Dải trạng thái trên `/admin` có dòng "cầu nối tìm truyện" cho biết lần cuối cầu nối chạy.

## 5. Lịch hằng tuần

```
cd <radar>
.venv\Scripts\vnradar.exe index-source
cd <web>
.venv\Scripts\python -m scripts.export_catalog --out <radar>\data\catalog.jsonl
.venv\Scripts\python -m scripts.export_excerpts --out <radar>\data\excerpts.jsonl --chars 4000
```

`index-source` làm mới chỉ mục tên truyện (chậm, giãn 2 giây mỗi trang). `export_catalog` và `export_excerpts` chỉ đọc Neon. Kho tên nhân vật (`vnradar characters`) tốn tiền DeepSeek nên **không đặt lịch**: chạy tay với trần chi tiêu, như `docs/KHO-TEN-NHAN-VAT.md` của radar.

## 6. Khi có lỗi

| Dấu hiệu | Xem gì |
| --- | --- |
| Yêu cầu mãi "đang chờ" | Task cầu nối có chạy không; dòng "cầu nối tìm truyện" trên `/admin` |
| Yêu cầu "lỗi" | Log của cầu nối: radar thoát mã 2 (link không dùng được), 3 (hết hạn mức DeepSeek trong ngày), hoặc quá 8 phút |
| `bridge import` báo dòng bị từ chối | Lý do in theo từng dòng; dòng khác vẫn được nạp |
| Kết quả sai | Sửa trên `/admin/tim-qua-video`; đáp án người chốt không bị radar ghi đè |
| Trang dịch chặn PC (403, 429, CAPTCHA) | Radar tự bỏ trang đó; không đổi user-agent, không dùng proxy |
