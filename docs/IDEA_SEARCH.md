# Tìm truyện theo ý tưởng

Người đọc chỉ nhớ máng máng ("main bị đuổi khỏi tông môn, nuôi một con linh thú biết nói") gõ vào `/tim-theo-y-tuong`. Backend **không có luật hay từ khoá nào**: ý của người đọc và các thẻ truyện được đưa cho Jev (TypeSafe), xác suất Jev trả về là thứ tự kết quả.

## Cách chạy

1. **Lập thẻ (một lần cho mỗi truyện, thủ công, tốn tiền DeepSeek).** Trên PC có `APIKEY_DEEPSEEK`: `python -m scripts.build_search_cards --dry-run`, rồi `--limit 50`. DeepSeek đọc tên và giới thiệu gốc, viết một đoạn tiếng Việt 40 đến 70 từ vào bảng `novel_cards`. Không dịch chương nào, không có đường tự chạy.
2. **Tìm (mỗi lượt, tốn Jev).** Web gửi một câu hỏi `choice` tới `POST /v1/systemone`: `state` là câu người đọc gõ, `criteria` là mọi thẻ cộng một lựa chọn `NONE`. Jev trả xác suất từng lựa chọn. Thứ tự lựa chọn được xáo theo hash của câu hỏi, vì Jev nghiêng về lựa chọn đầu.
3. Thư viện quá một câu hỏi (`IDEA_SEARCH_MAX_OPTIONS`, mặc định 200): chia mảnh, lấy 5 truyện đầu mỗi mảnh, hỏi thêm một vòng chung kết.

Bật bằng cách đặt `JEV_API_KEY` trên máy chủ web. Không có key thì trang báo chưa bật và không hiện liên kết.

## Chi phí mỗi lượt tìm

Jev tính 0,042 USD / 1 triệu token vào, token ra miễn phí. Thẻ khoảng 100 đến 150 token tiếng Việt.

| Thư viện | Token vào mỗi lượt | Chi phí mỗi lượt |
| --- | --- | --- |
| 149 truyện (hiện tại) | ~20 nghìn | ~0,0008 USD |
| 1.000 truyện | ~130 nghìn, 5 câu hỏi + 1 vòng chung kết | ~0,006 USD |

Cùng câu hỏi trong cùng một ngày được lấy từ bộ nhớ đệm, không tốn thêm. Lập thẻ cho 149 truyện khoảng 0,07 USD (giá peak bảo thủ trong cấu hình), một lần.

## Chống đốt tiền

Giới hạn 6 lượt/phút mỗi người (`RateLimiter`), trần `IDEA_SEARCH_DAILY_LIMIT` lượt gọi Jev mỗi ngày (mặc định 2000, tính trong RAM nên khởi động lại thì về 0), trang gửi `X-Robots-Tag: noindex`. Hết trần thì trang báo và tìm theo tên vẫn chạy.

## Đo thật ngày 2026-12-12

153 truyện trên Neon, thẻ `card-v2`, Jev `jev-1.14.0`, mỗi lượt một câu hỏi.

| Bộ câu hỏi | Top 1 | Top 3 | Top 5 | Top 8 (số hiện trên trang) |
| --- | --- | --- | --- | --- |
| 45 câu viết tay từ giới thiệu gốc | 45/45 | 45/45 | 45/45 | 45/45 |
| 153 câu mơ hồ do DeepSeek đóng vai người đọc, chỉ xem giới thiệu gốc | 139 (91%) | 144 (94%) | 146 (95%) | 147 (96%) |

5 câu về truyện không có trong thư viện đều được báo "không chắc". Mỗi lượt tìm tốn khoảng 0,0008 USD, lập thẻ cho cả thư viện khoảng 0,06 USD.

Thẻ `card-v1` chép cả mô-típ ví dụ trong prompt ("hệ thống", "tông môn", "linh thú"): khoảng 57 lượt gắn mô-típ không có căn cứ trong giới thiệu, `card-v2` còn 1. Đếm bằng cách dò chữ Hán tương ứng, nên chỉ là ước lượng. Ai đã lập thẻ v1 thì chạy lại với `--refresh-stale`.

## Giới hạn còn lại

- Cả hai bộ câu hỏi đều sinh từ giới thiệu gốc. Người đọc thật hay nhớ tình tiết trong chương truyện, thẻ không có những tình tiết đó, nên tỉ lệ ngoài đời sẽ thấp hơn số trên.
- Giới thiệu gốc ngắn (17/153 truyện dưới 50 ký tự) cho thẻ nghèo thông tin.
- Mới đo ở cỡ 153 truyện. Khi thư viện vượt `IDEA_SEARCH_MAX_OPTIONS` và phải chia mảnh thì cần đo lại.
- Xác suất của Jev đo độ tập trung, không phải xác suất đúng: giao diện chỉ dùng thứ tự, không hiện phần trăm.
- Câu người đọc gõ đi tới máy chủ Jev ở Mỹ (trang có ghi chú).
