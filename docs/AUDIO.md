# Nghe đọc truyện (giọng VieNeu + giọng thiết bị)

Trang chương có nút tai nghe ở thanh trên. Bấm vào là chữ đang đọc được tô sáng theo tiếng, trang tự cuộn
theo, có tua, tạm dừng, đổi tốc độ. Chi phí máy chủ bằng 0: audio làm sẵn trên PC, phát qua Cloudflare, và
trình duyệt tự lấy; **Render và Neon không chạy thêm gì và không lưu thêm gì**.

```
PC nhà                                                   Người đọc
make_chapter_audio.py  (VieNeu, ffmpeg)                  trang chương (Render, như cũ)
  -> data/audio/<truyện>/<chương>.json  (mốc từng chữ)     |  tts.js lấy bản kê + audio
  -> data/audio/<truyện>/<chương>-<hash>.m4a               v
audio_server.py :8787 -- Cloudflare Tunnel --> https://audio.tim-truyen.win  (Cloudflare cache)
```

Chưa có audio (hoặc PC tắt và Cloudflare chưa cache) thì trang tự dùng giọng tiếng Việt của thiết bị
(`speechSynthesis`), tô từng chữ theo sự kiện boundary. Không bao giờ tạo audio cho chương chưa dịch.

## Dùng trên PC

```bash
pip install vieneu faster-whisper          # faster-whisper không bắt buộc, xem "Độ chính xác"
# cần ffmpeg trong PATH; DATABASE_URL trỏ vào Neon như khi dịch (script chỉ ĐỌC, không ghi gì)

python -m scripts.make_chapter_audio --novel 12 --from 1 --to 20     # một đoạn chương
python -m scripts.make_chapter_audio --all --limit 50                # tối đa 50 chương mỗi lần
python -m scripts.make_chapter_audio --all --dry-run                 # chỉ liệt kê
python -m scripts.audio_server --dir data/audio --port 8787          # phát tệp (chỉ nghe localhost)
python -m scripts.make_chapter_audio --prune                         # xoá audio của truyện đã gỡ / chương đã đổi
```

Chạy lại là an toàn: chương không đổi thì bỏ qua (so hash văn bản), chương dịch lại thì tạo lại và xoá audio cũ.
Script không gọi DeepSeek và không dịch gì; chỉ chương `completed`, loại truyện (`story`), của truyện còn `public`.

## Đưa ra Internet miễn phí (Cloudflare Tunnel + cache)

1. Cài `cloudflared` trên PC, đăng nhập, tạo tunnel: `cloudflared tunnel create audio`.
2. `config.yml`: `ingress: - hostname: audio.tim-truyen.win  service: http://127.0.0.1:8787` rồi `- service: http_status:404`.
3. `cloudflared tunnel route dns audio audio.tim-truyen.win` và chạy `cloudflared tunnel run audio` (cài thành dịch vụ để tự bật).
4. Cloudflare > Caching > Cache Rules: tên máy `audio.tim-truyen.win` → *Eligible for cache*, *Edge TTL: use cache-control from origin*.
   (m4a không nằm trong danh sách đuôi tệp được cache mặc định, nên cần luật này; gói Free có sẵn.)
5. Trên Render đặt `AUDIO_BASE_URL=https://audio.tim-truyen.win`. Để trống = chỉ có giọng thiết bị.

Tệp audio đặt tên theo hash nên cache 30 ngày; bản kê cache 10 phút; trả 404 cache 1 phút (trang chương mà chưa có
audio không làm PC bị gọi liên tục).

## Giới hạn cần biết

- **PC tắt**: chương đã được người nghe trước đó vẫn phát từ cache của Cloudflare (cache gói Free không cam kết giữ mãi);
  chương chưa cache thì tự chuyển sang giọng thiết bị.
- **Giọng thiết bị phụ thuộc máy**: Chrome/Edge/Android thường có giọng tiếng Việt, iPhone/Mac cần tải giọng trong Cài đặt;
  máy không gửi sự kiện boundary thì tô theo ước lượng thời gian (kém chính xác hơn).
- **Tự sang chương sau**: trình duyệt có thể chặn phát tiếng khi mở trang mới mà người dùng chưa chạm; khi đó hiện sẵn nút ▶.
  Safari iPhone bắt buộc phát trong chính lần chạm, nên lần đầu có thể phải bấm ▶ một lần.
- **Dung lượng PC**: AAC 40 kbps ≈ 3,5 MB cho chương khoảng 12 phút (3000 chữ), tức khoảng 3,5 GB cho 1000 chương.
- **Tốc độ tạo**: VieNeu chạy CPU, chậm hơn thời gian thực; nên chạy theo lô `--limit` ban đêm.

## Độ chính xác mốc từng chữ

Mỗi câu được tổng hợp riêng rồi ghép, nên mốc **từng câu** là chính xác đến mili giây. Mốc **từng chữ** trong câu:
`--align estimate` chia theo độ dài chữ và dấu câu (sai vài trăm ms ở câu dài); `--align asr` (mặc định nếu đã cài
`faster-whisper`) nghe lại audio để lấy mốc thật rồi so khớp với văn bản, chỉ trong cửa sổ của từng câu, nên không bao
giờ lệch sang câu khác; chữ không khớp được thì nội suy.

## Định dạng bản kê `<chương>.json`

`{"v":1,"hash":"…","n":<số chữ>,"ms":<độ dài>,"audio":"<chương>-<hash8>.m4a","voice":"…","align":"asr|estimate","t":[mốc bắt đầu từng chữ, ms]}`

Chữ thứ k = chữ thứ k tách theo `\s` của JavaScript trong các `<p>` của `#viewModeVi` (xem `app/audio_tools.py`).
Trình duyệt băm lại văn bản trên trang; khác `hash` (chương đã dịch lại) thì bỏ audio, dùng giọng thiết bị.

## Bản quyền

Truyện đã gỡ thì trang trả 410 và không còn nút nghe, nhưng tệp trên PC/cache vẫn còn cho tới khi chạy `--prune` và
xoá cache Cloudflare cho tên máy audio (Caching > Purge). Làm cả hai sau mỗi lần gỡ truyện. Xem `docs/RIGHTS.md`.
