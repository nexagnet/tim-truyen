"""Phát thư mục audio (scripts/make_chapter_audio.py) cho trình duyệt. Chạy trên PC, chỉ nghe localhost.

    python -m scripts.audio_server --dir data/audio --port 8787

Cloudflare Tunnel (miễn phí) đưa cổng này ra tên miền riêng, ví dụ https://audio.tim-truyen.win, và
Cloudflare cache giữ các tệp audio nên PC tắt thì chương đã nghe vẫn phát được. Xem docs/AUDIO.md.

Chỉ phục vụ `<số>/<số>.json` và `<số>/<số>-<hash>.m4a|mp3`; có Range (tua được, Safari bắt buộc),
CORS cho trang đọc lấy bản kê, và Cache-Control: tệp audio đặt tên theo hash nên giữ lâu được.
"""
from __future__ import annotations

import argparse
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROUTE = re.compile(r"^/(\d{1,9})/(\d{1,9}(?:-[0-9a-f]{8})?\.(?:json|m4a|mp3))$")
TYPES = {".json": "application/json; charset=utf-8", ".m4a": "audio/mp4", ".mp3": "audio/mpeg"}
AUDIO_CACHE = "public, max-age=2592000, immutable"      # tên tệp có hash nội dung nên không bao giờ đổi
MANIFEST_CACHE = "public, max-age=600"                   # chương dịch lại thì bản kê đổi, tối đa 10 phút


def parse_range(header: str | None, size: int):
    """(bắt đầu, kết thúc gồm) từ tiêu đề Range; None nếu không có; 'bad' nếu không thoả được."""
    if not header:
        return None
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not match or size <= 0:
        return "bad"
    first, last = match.groups()
    if first == "" and last == "":
        return "bad"
    if first == "":                                      # bytes=-500: 500 byte cuối
        length = int(last)
        return (max(0, size - length), size - 1) if length else "bad"
    start = int(first)
    end = min(int(last), size - 1) if last else size - 1
    return (start, end) if start <= end and start < size else "bad"


def resolve(root: Path, url_path: str) -> Path | None:
    match = ROUTE.match(url_path.split("?", 1)[0])
    if not match:
        return None
    target = root / match.group(1) / match.group(2)
    return target if target.is_file() else None


class Handler(BaseHTTPRequestHandler):
    root: Path = Path("data/audio")
    server_version = "audio/1"

    def _headers(self, status, size, content_type, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Expose-Headers", "Content-Length, Content-Range")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Range")
        self.send_header("Access-Control-Max-Age", "86400")
        self.end_headers()

    def _serve(self, send_body: bool):
        path = resolve(self.root, self.path)
        if path is None:
            self._headers(HTTPStatus.NOT_FOUND, 0, "text/plain", {"Cache-Control": "public, max-age=60"})
            return
        size = path.stat().st_size
        kind = TYPES[path.suffix]
        cache = MANIFEST_CACHE if path.suffix == ".json" else AUDIO_CACHE
        window = parse_range(self.headers.get("Range"), size)
        if window == "bad":
            self._headers(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, 0, kind, {"Content-Range": f"bytes */{size}"})
            return
        start, end = window if window else (0, size - 1)
        status = HTTPStatus.PARTIAL_CONTENT if window else HTTPStatus.OK
        extra = {"Cache-Control": cache}
        if window:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        self._headers(status, end - start + 1, kind, extra)
        if send_body:
            with path.open("rb") as handle:
                handle.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = handle.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

    def do_GET(self):
        self._serve(True)

    def do_HEAD(self):
        self._serve(False)

    def log_message(self, fmt, *args):  # yên lặng: tunnel gọi liên tục
        pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", default="data/audio")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args(argv)
    Handler.root = Path(args.dir).resolve()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Phát {Handler.root} tại http://127.0.0.1:{args.port}  (Ctrl+C để dừng)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
