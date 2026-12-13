# Quảng cáo

Cập nhật 13/12/2026. Giao diện đã có sẵn vị trí quảng cáo, nhưng **mặc định tắt và chưa nhúng script của mạng quảng cáo nào**. Chưa có tài khoản quảng cáo; khi chủ hệ thống có (ví dụ AdSense) thì chỉ cần đặt biến môi trường trên Render.

## Bật quảng cáo

| Biến | Ý nghĩa |
| --- | --- |
| `ADS_ENABLED` | `1` để bật. Mặc định tắt. |
| `ADSENSE_CLIENT` | Mã nhà xuất bản dạng `ca-pub-1234567890123456`. Sai định dạng thì quảng cáo vẫn tắt. |
| `ADS_SLOT_INLINE` | Mã khối quảng cáo (chuỗi số) cho vị trí giữa nội dung. |
| `ADS_SLOT_TOP` | Mã khối cho vị trí dưới thanh đầu trang (chỉ trang Truyện AI viết). |
| `ADS_SLOT_BOTTOM` | Mã khối cho vị trí cuối trang, trên chân trang. |

Vị trí nào không có mã khối thì không hiện. Khi bật, `/ads.txt` tự trả dòng `google.com, pub-…, DIRECT, f08c47fec0942fa0`, và CSP (nếu `CSP_MODE` bật) tự cho phép script và khung quảng cáo của Google. Đổi biến xong chỉ cần khởi động lại, không cần sửa mã. Tắt: bỏ `ADS_ENABLED`.

## Quy tắc đã làm sẵn

- **Không làm chậm trang**: script của mạng quảng cáo chỉ được nạp sau sự kiện `load`, và chỉ khi một vị trí sắp lọt vào màn hình (`IntersectionObserver`, cách 300px). Người bật "Tiết kiệm dữ liệu" không bị tải quảng cáo. Trang không có vị trí nào thì không in cả đoạn nạp.
- **Không xê dịch bố cục**: mỗi vị trí giữ sẵn chiều cao (`site.css`, `.tt-ad`), quảng cáo nạp xong không đẩy chữ. Vị trí không có quảng cáo (`unfilled`) thì tự ẩn.
- **Không che nội dung**: không có quảng cáo nổi, không popup, không dính đáy màn hình. Có nhãn "Quảng cáo".
- **Quản trị không thấy quảng cáo** (tránh bấm nhầm quảng cáo của chính mình, vi phạm chính sách).

## Trang nào được đặt quảng cáo

Chỉ trang **không dẫn link ra trang đọc của bên thứ ba và không chứa nội dung bản quyền**:

| Trang | Vị trí |
| --- | --- |
| Trang chủ `/` | giữa nội dung, cuối trang |
| Truyện AI viết `/truyen-ai` | đầu trang, giữa danh sách, cuối trang |
| Tìm theo ý tưởng `/tim-theo-y-tuong` | cuối trang |

**Không đặt** ở `/tim-qua-video` (kết quả là link sang các trang truyện dịch, có thể là trang lậu), trang truyện và trang đọc chương (`/truyen/…`, vì còn truyện nguồn Trung chưa dọn), tủ truyện, tài khoản, quản trị, trang bản quyền và DMCA. Muốn thêm một trang thì đặt `{% block ad_top %}` hoặc `{{ ad_slot('inline') }}` trong template của trang đó (xem `app/templates/ai_stories.html`) và thêm vào bảng trên. `tests/test_ads.py` giữ danh sách trang bị cấm.

## Việc còn lại khi có tài khoản

1. Đăng ký AdSense cho `tim-truyen.win`, chờ duyệt (cần có truyện AI viết đã đăng làm nội dung thật).
2. Tạo ba khối quảng cáo hiển thị, chép mã vào biến môi trường ở trên.
3. Thêm chính sách quảng cáo vào trang quyền riêng tư (cookie quảng cáo) và hiện thông báo đồng ý cookie nếu cần cho người dùng ở EEA/UK.
