# Ứng dụng Android

App native (Kotlin + Jetpack Compose) trong `android/`, đọc dữ liệu từ web qua `/api/app/v1` (`app/routes/app_api.py`). Không dùng WebView, không cần Play Store: APK build bằng GitHub Actions (`.github/workflows/android.yml`) và phát hành ở GitHub Releases.

## Tải về

`https://github.com/nexagnet/truyen-dich-viet/releases/latest/download/tim-truyen.apk`

Mở file trên điện thoại, cho phép cài ứng dụng từ nguồn này (Android hỏi một lần), bấm Cài. Bản mới cài đè lên bản cũ nếu cùng khoá ký.

## Tính năng

Trang chủ, khám phá (tìm kiếm, thể loại, sắp xếp), trang truyện, đọc chương (cỡ chữ, giãn dòng, nền giấy vàng/đen), tủ truyện và lịch sử (lưu trên máy, cùng định dạng với web nên đồng bộ hai chiều khi đăng nhập), đọc offline (chương đã mở được giữ lại; nút tải 20 chương tiếp), đọc thành tiếng bằng engine TTS của Android và bôi sáng từng chữ (`UtteranceProgressListener.onRangeStart`).

## API cho app

Chỉ đọc, công khai, cùng luật bản quyền với trang web (`rights.listed()` / `rights.readable()`; truyện bị gỡ trả 410):

| Đường dẫn | Nội dung |
| --- | --- |
| `/api/app/v1/meta` | thể loại, kiểu sắp xếp |
| `/api/app/v1/home` | nổi bật, mới dịch, được quan tâm |
| `/api/app/v1/novels?q&genre&sort&board&status&translated&page` | tìm kiếm, thể loại, xếp hạng |
| `/api/app/v1/novels/{id}` | thông tin truyện |
| `/api/app/v1/novels/{id}/chapters?page` | mục lục, 100 chương/trang |
| `/api/app/v1/novels/{id}/chapters/{n}` | chương dạng đoạn văn thuần + chương trước/sau |

Đăng nhập dùng lại `/api/user/login`, `/api/user/me`, `/api/user/sync` (cookie phiên được app giữ lại). Đăng nhập bằng Google và đăng ký (cần Turnstile) vẫn làm trên web.

## Ký APK

Không có khoá trong repo. Workflow ký bằng bốn secret `ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`; thiếu thì ký bằng khoá debug (cài được nhưng không cập nhật đè lên bản ký khoá khác). Đổi khoá = người dùng phải gỡ app cài lại.

## Giới hạn đã biết

- Đọc thành tiếng chạy khi màn hình đang bật (app giữ màn hình sáng). Chưa có dịch vụ nền/thông báo điều khiển, nên tắt màn hình hoặc chuyển app có thể dừng đọc.
- Cần giọng tiếng Việt cài trong điện thoại (Google Text-to-speech). Một số engine không gửi `onRangeStart`; khi đó app chỉ tô sáng cả đoạn.
- Môi trường dev của repo không có Android SDK, nên biên dịch chỉ chạy trên GitHub Actions.
