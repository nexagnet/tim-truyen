"""Chuẩn hóa link video YouTube và TikTok người đọc dán vào.

Chỉ nhận host đã biết; mọi host khác, địa chỉ IP, cổng lạ hay thông tin đăng nhập
trong link đều bị từ chối. Web không mở link này: nó chỉ rút mã video để tra bảng.
Link rút gọn của TikTok (vm., vt., /t/) không cho biết mã video, nên được giữ
nguyên dạng chuẩn để máy ở nhà mở ra khi giải.
"""
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

MAX_INPUT = 2000
_URL_IN_TEXT = re.compile(r"(?:https?://)?(?:[a-z0-9-]+\.)*(?:youtube\.com|youtu\.be|tiktok\.com)/[^\s<>\"']*", re.I)
_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_TT_ID = re.compile(r"^\d{15,25}$")
_TT_SHORT = re.compile(r"^[A-Za-z0-9]{5,20}$")
_TT_USER = re.compile(r"^@[A-Za-z0-9._]{1,40}$")

YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"}
TIKTOK_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}
TIKTOK_SHORT_HOSTS = {"vm.tiktok.com", "vt.tiktok.com"}


class BadVideoURL(ValueError):
    """Link không phải video YouTube/TikTok dùng được. message là câu cho người đọc."""


@dataclass(frozen=True)
class VideoRef:
    platform: str       # youtube | tiktok
    video_id: str       # mã video; với link rút gọn TikTok là "s:" + mã rút gọn
    url: str            # link chuẩn, luôn https
    short: bool = False  # True khi cần máy ở nhà mở link để biết mã video

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.video_id}"


def extract_url(text: str) -> str:
    """Lấy link đầu tiên trong đoạn chữ dán vào (ứng dụng hay chèn chữ trước link)."""
    text = (text or "").strip()
    if not text:
        raise BadVideoURL("Bạn chưa dán link video.")
    if len(text) > MAX_INPUT:
        raise BadVideoURL("Đoạn dán vào quá dài.")
    match = _URL_IN_TEXT.search(text)
    if not match:
        raise BadVideoURL("Mình chỉ đọc được link YouTube hoặc TikTok.")
    start = match.start()
    before = text[start - 1] if start else " "
    found = match.group(0).rstrip(".,;:!?)]}")
    starts_with_scheme = re.match(r"^https?://", found, re.I) is not None
    # Link phải đứng riêng: "user@youtube.com", "javascript:...//youtube.com" thì không.
    if not (before.isspace() or before in "([<\"'“" or (before == ":" and starts_with_scheme)):
        raise BadVideoURL("Link này có phần lạ, mình không đọc.")
    if not re.match(r"^https?://", found, re.I):
        found = "https://" + found
    return found


def parse_video_url(text: str) -> VideoRef:
    raw = extract_url(text)
    parts = urlsplit(raw)
    if parts.scheme.lower() not in ("http", "https"):
        raise BadVideoURL("Mình chỉ đọc được link YouTube hoặc TikTok.")
    if parts.username or parts.password or parts.port:
        raise BadVideoURL("Link này có phần lạ, mình không đọc.")
    host = (parts.hostname or "").lower().rstrip(".")
    path = parts.path or "/"
    if host in YOUTUBE_HOSTS:
        return _youtube(host, path, parts.query)
    if host in TIKTOK_HOSTS or host in TIKTOK_SHORT_HOSTS:
        return _tiktok(host, path)
    raise BadVideoURL("Mình chỉ đọc được link YouTube hoặc TikTok.")


def _youtube(host, path, query) -> VideoRef:
    segments = [s for s in path.split("/") if s]
    video_id = None
    if host.endswith("youtu.be"):
        video_id = segments[0] if segments else None
    elif segments[:1] == ["watch"]:
        video_id = (parse_qs(query).get("v") or [None])[0]
    elif len(segments) >= 2 and segments[0] in ("shorts", "live", "embed", "v"):
        video_id = segments[1]
    if not video_id or not _YT_ID.match(video_id):
        raise BadVideoURL("Link YouTube này không trỏ tới một video.")
    return VideoRef("youtube", video_id, f"https://www.youtube.com/watch?v={video_id}")


def _tiktok(host, path) -> VideoRef:
    segments = [s for s in path.split("/") if s]
    if host in TIKTOK_SHORT_HOSTS:
        code = segments[0] if segments else ""
        if not _TT_SHORT.match(code):
            raise BadVideoURL("Link TikTok rút gọn này không đúng dạng.")
        return VideoRef("tiktok", f"s:{code}", f"https://{host}/{code}/", short=True)
    if len(segments) >= 2 and segments[0] == "t" and _TT_SHORT.match(segments[1]):
        return VideoRef("tiktok", f"s:{segments[1]}", f"https://www.tiktok.com/t/{segments[1]}/", short=True)
    if len(segments) >= 3 and segments[1] == "video" and _TT_USER.match(segments[0]) and _TT_ID.match(segments[2]):
        return VideoRef("tiktok", segments[2], f"https://www.tiktok.com/{segments[0]}/video/{segments[2]}")
    if len(segments) >= 2 and segments[0] == "v":
        video_id = segments[1].removesuffix(".html")
        if _TT_ID.match(video_id):
            return VideoRef("tiktok", video_id, f"https://www.tiktok.com/@/video/{video_id}")
    raise BadVideoURL("Link TikTok này không trỏ tới một video.")
