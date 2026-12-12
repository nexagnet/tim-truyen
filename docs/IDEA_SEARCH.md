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

## Chưa kiểm chứng

- Chưa gọi Jev thật (môi trường dựng không có khoá và bị chặn mạng). Hợp đồng gọi API được dựng theo tài liệu và test bằng `MockTransport`.
- Jev đang early access, không công bố danh sách ngôn ngữ; số liệu tiếng Việt chỉ từ preprint bên thứ ba. Phải thử trên 30 đến 50 truyện đã biết đáp án trước khi tin.
- Xác suất của Jev đo độ tập trung, không phải xác suất đúng: giao diện chỉ dùng thứ tự, không hiện phần trăm.
- Câu người đọc gõ đi tới máy chủ Jev ở Mỹ (trang có ghi chú).
