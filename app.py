"""VidSnap - paste a social link, download the video.

Run:  python app.py [port]     (default 8000, listens on 127.0.0.1 only)
"""
import hashlib
import ipaddress
import json
import mimetypes
import os
import re
import shutil
import socket
import platform
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import yt_dlp

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(HERE, "static", "index.html")
if os.path.isfile(os.path.join(HERE, "ffmpeg.exe")) or os.path.isfile(os.path.join(HERE, "ffmpeg")):
    os.environ["PATH"] = HERE + os.pathsep + os.environ.get("PATH", "")
HAS_FFMPEG = shutil.which("ffmpeg") is not None
VERSION = "1.2.1"  # bump before publishing a new release
GITHUB_REPO = "minhquang170405-create/Vidsnap"
MAX_BODY = 64 * 1024

BASE_OPTS = {
    "quiet": True,
    "no_warnings": True,
    "noprogress": True,
    "noplaylist": True,
    "playlist_items": "1",
    "socket_timeout": 20,
    "retries": 1,
    "extractor_retries": 1,
    "format_sort": ["res", "vcodec:h264"],  # H.264 MP4 plays everywhere; HEVC/VP9 fall back only when nothing else
}

# "SD" = compact copy with a short side <= 720 (covers vertical 720x1280 and
# landscape 1280x720, where filtering on height alone picks the wrong tier).
_SD_VIDEO = "[width<=720][height<=1280]"
_SD_LANDSCAPE = "[height<=720]"
FORMAT_SELECTORS = {
    "video": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
    "sd": (
        f"bestvideo[ext=mp4]{_SD_VIDEO}+bestaudio[ext=m4a]/bestvideo{_SD_VIDEO}+bestaudio"
        f"/best[ext=mp4]{_SD_VIDEO}/best{_SD_VIDEO}"
        f"/bestvideo[ext=mp4]{_SD_LANDSCAPE}+bestaudio[ext=m4a]/bestvideo{_SD_LANDSCAPE}+bestaudio"
        f"/best[ext=mp4]{_SD_LANDSCAPE}/best{_SD_LANDSCAPE}/best"
    ),
}
# Audio is extracted from the video itself: TikTok/IG "bestaudio" can be a short
# music-only track that does not match the clip's real soundtrack.
FORMAT_SELECTORS["audio"] = FORMAT_SELECTORS["video"]


def _tier_selector(cap):
    tiers = [x for x in (2160, 1440, 1080, 720, 480, 360, 240) if x <= cap]
    branches = []
    for i, tier in enumerate(tiers):
        lo = (tiers[i + 1] + 1) if i + 1 < len(tiers) else 1
        land = f"[height>={lo}][height<={tier}][aspect_ratio>=1]"
        vert = f"[width>={lo}][width<={tier}][aspect_ratio<1]"
        for cond in (land, vert):
            branches.append(f"bestvideo[ext=mp4]{cond}+bestaudio[ext=m4a]")
            branches.append(f"bestvideo{cond}+bestaudio")
            branches.append(f"best[ext=mp4]{cond}")
            branches.append(f"best{cond}")
    branches.append("best")
    return "/".join(branches)


FORMAT_SELECTORS["v2160"] = _tier_selector(2160)
FORMAT_SELECTORS["v1440"] = _tier_selector(1440)
FORMAT_SELECTORS["v1080"] = _tier_selector(1080)
FORMAT_SELECTORS["v720"] = _tier_selector(720)
FORMAT_SELECTORS["v480"] = _tier_selector(480)
FORMAT_SELECTORS["mov"] = FORMAT_SELECTORS["v1080"]
FORMAT_SELECTORS["sd"] = _tier_selector(720)
for _br in (128, 192, 320):
    FORMAT_SELECTORS[f"mp3{_br}"] = FORMAT_SELECTORS["video"]
AUDIO_BITRATES = {"audio": "320", "mp3128": "128", "mp3192": "192", "mp3320": "320"}
if not HAS_FFMPEG:
    FORMAT_SELECTORS["video"] = "best[ext=mp4]/best"
    for _k, _cap in (("v2160", 2160), ("v1440", 1440), ("v1080", 1080),
                     ("v720", 720), ("v480", 480), ("mov", 1080), ("sd", 720)):
        _tiers = [x for x in (2160, 1440, 1080, 720, 480, 360, 240) if x <= _cap]
        _branches = []
        for _i, _tier in enumerate(_tiers):
            _lo = (_tiers[_i + 1] + 1) if _i + 1 < len(_tiers) else 1
            _branches.append(f"best[ext=mp4][height>={_lo}][height<={_tier}][aspect_ratio>=1]")
            _branches.append(f"best[ext=mp4][width>={_lo}][width<={_tier}][aspect_ratio<1]")
        FORMAT_SELECTORS[_k] = "/".join(_branches + ["best[ext=mp4]/best"])

PLATFORMS = [
    ("TikTok", ("tiktok.com", "tiktokv.com")),
    ("Instagram", ("instagram.com", "instagr.am")),
    ("Douyin", ("douyin.com", "iesdouyin.com")),
    ("Xiaohongshu", ("xiaohongshu.com", "xhslink.com", "rednote.com")),
    ("Facebook", ("facebook.com", "fb.watch", "fb.com")),
    ("Threads", ("threads.net", "threads.com")),
    ("X / Twitter", ("twitter.com", "x.com", "t.co")),
    ("Pinterest", ("pinterest.com", "pin.it")),
    ("Reddit", ("reddit.com", "redd.it")),
    ("Snapchat", ("snapchat.com",)),
    ("Bilibili", ("bilibili.com", "b23.tv")),
    ("YouTube", ("youtube.com", "youtu.be")),
    ("Likee", ("likee.video",)),
    ("Kuaishou", ("kuaishou.com", "chenzhongtech.com")),
]

URL_RE = re.compile(r"https?://[^\s<>\"']+")
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)


def _version_tuple(text):
    parts = []
    for chunk in re.split(r"[.\-+]", str(text or "").lstrip("vV")):
        if chunk.isdigit():
            parts.append(int(chunk))
        else:
            break
    return tuple(parts) or (0,)


_UPDATE_CACHE = {"at": 0.0, "data": None}


def check_update():
    """Latest GitHub release vs VERSION, cached for an hour. Never raises."""
    now = time.time()
    if _UPDATE_CACHE["data"] is not None and now - _UPDATE_CACHE["at"] < 3600:
        return _UPDATE_CACHE["data"]
    data = {"current": VERSION, "latest": None, "update_available": False,
            "download_url": f"https://github.com/{GITHUB_REPO}/releases/latest"}
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
            headers={"User-Agent": "VidSnap/" + VERSION, "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            rel = json.loads(r.read().decode("utf-8", "replace"))
        latest = str(rel.get("tag_name") or "").lstrip("vV")
        if latest:
            data["latest"] = latest
            data["update_available"] = _version_tuple(latest) > _version_tuple(VERSION)
            assets = rel.get("assets") or []
            if sys.platform == "darwin":
                want = "macos-arm64" if platform.machine() == "arm64" else "macos-intel"
                match = [a for a in assets if want in str(a.get("name", "")).lower()]
            elif sys.platform.startswith("win"):
                match = [a for a in assets if str(a.get("name", "")).lower().endswith(".exe")]
            else:
                match = []
            if match:
                data["download_url"] = match[0].get("browser_download_url") or data["download_url"]
            else:
                data["download_url"] = rel.get("html_url") or data["download_url"]
    except Exception:  # noqa: BLE001 - update check must never break the app
        pass
    _UPDATE_CACHE.update(at=now, data=data)
    return data


class InputError(ValueError):
    """Bad user input -> HTTP 400."""


# ---------------------------------------------------------------- URL handling

def extract_url(text):
    m = URL_RE.search(text or "")
    if not m:
        raise InputError("Chưa có link hợp lệ. Hãy dán link video (bắt đầu bằng http...).")
    return m.group(0).rstrip("),.;!?")


def validate_url(raw):
    p = urllib.parse.urlparse(raw)
    host = (p.hostname or "").lower()
    if p.scheme not in ("http", "https") or not host:
        raise InputError("Link không hợp lệ.")
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise InputError("Link trỏ tới địa chỉ nội bộ, không được phép.")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise InputError("Không phân giải được tên miền của link.")
    for info in infos:
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise InputError("Link trỏ tới địa chỉ nội bộ, không được phép.")
    return urllib.parse.urlunparse(p)


def host_matches(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def detect_platform(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    for name, domains in PLATFORMS:
        if host_matches(host, domains):
            return name
    return "Khác"


def is_xhs(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host_matches(host, ("xiaohongshu.com", "xhslink.com", "rednote.com"))


def is_douyin(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host_matches(host, ("douyin.com", "iesdouyin.com"))


# ---------------------------------------------------------------- yt-dlp path

def pick_thumbnail(info):
    if info.get("thumbnail"):
        return info["thumbnail"]
    for th in reversed(info.get("thumbnails") or []):
        if th and th.get("url"):
            return th["url"]
    return None


def _short_side(f):
    w, h = f.get("width"), f.get("height")
    return min(w, h) if (w and h) else (w or h or 0)


def build_formats(info):
    fmts = info.get("formats") or []
    video = [f for f in fmts if f.get("vcodec") not in (None, "none")]
    best = max([_short_side(f) for f in video] + [_short_side(info)])
    out = []
    for cap, kind in ((2160, "v2160"), (1440, "v1440"), (1080, "v1080"), (720, "v720")):
        if best >= cap:
            label = {2160: "4K", 1440: "2K", 1080: "HD 1080p"}.get(cap, f"{cap}p")
            out.append({"kind": kind, "label": label, "tag": label,
                        "quality": f"{cap}p", "ext": "mp4"})
    if not out:
        label = f"{best}p" if best else "Chất lượng gốc"
        out.append({"kind": "video", "label": label, "tag": label,
                    "quality": f"{best}p" if best else "", "ext": "mp4"})
    if HAS_FFMPEG:
        out.append({"kind": "mov", "label": "MOV", "tag": "MOV", "quality": "1080p", "ext": "mov"})
        for br in (192, 320):
            out.append({"kind": f"mp3{br}", "label": f"MP3 {br}kbps", "tag": f"{br}kbps",
                        "quality": f"{br}kbps", "ext": "mp3"})
    return out


def pick_preview(info):
    """Best progressive (video+audio in one file) stream for in-page preview.

    Prefer the largest short side <= 720 so preview starts fast; fall back to
    the smallest larger one. Returns the format dict or None.
    """
    cands = []
    for f in info.get("formats") or []:
        if not f.get("url"):
            continue
        if f.get("vcodec") in (None, "none") or f.get("acodec") in (None, "none"):
            continue
        proto = (f.get("protocol") or "https").lower()
        if proto not in ("http", "https"):
            continue
        cands.append(f)
    if info.get("url") and info.get("vcodec") not in (None, "none"):
        cands.append(info)
    if not cands:
        return None
    under = [f for f in cands if 0 < _short_side(f) <= 720]
    if under:
        return max(under, key=_short_side)
    return min(cands, key=lambda f: _short_side(f) or 10 ** 9)


_PREVIEW_CACHE = {}
_PREVIEW_LOCK = threading.Lock()


def preview_source(url):
    """(stream_url, headers) for previewing `url`, cached for 10 minutes."""
    now = time.time()
    with _PREVIEW_LOCK:
        for _k in [k for k, v in _PREVIEW_CACHE.items() if time.time() - v[0] > 600]:
            del _PREVIEW_CACHE[_k]
        hit = _PREVIEW_CACHE.get(url)
        if hit and now - hit[0] < 600:
            return hit[1], hit[2]
    if is_xhs(url):
        data = fetch_xhs(url)
        stream, headers = data["video_url"], {"Referer": data.get("final_url") or ""}
    elif is_douyin(url):
        try:
            data = fetch_douyin(url)
            stream = data["video_url"]
            headers = {"Referer": data.get("referer") or "https://www.douyin.com/"}
        except Exception:  # noqa: BLE001 - fall through to yt-dlp
            stream, headers = _preview_ytdlp(url)
    else:
        stream, headers = _preview_ytdlp(url)
    with _PREVIEW_LOCK:
        _PREVIEW_CACHE[url] = (now, stream, headers)
    return stream, headers


def _preview_ytdlp(url):
    with yt_dlp.YoutubeDL({**BASE_OPTS, "skip_download": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    if info and info.get("entries") is not None:
        entries = [e for e in info["entries"] if e]
        info = entries[0] if entries else info
    fmt = pick_preview(info or {})
    if fmt:
        return fmt["url"], dict(fmt.get("http_headers") or {})
    return _preview_merged(url)


def _cleanup_preview_cache(cache, max_age=3600, max_bytes=2 * 1024 ** 3):
    try:
        now = time.time()
        files = []
        for name in os.listdir(cache):
            path = os.path.join(cache, name)
            if not os.path.isfile(path):
                continue
            st = os.stat(path)
            if now - st.st_mtime > max_age:
                os.remove(path)
            else:
                files.append((st.st_mtime, st.st_size, path))
        total = sum(s for _, s, _ in files)
        for _, size, path in sorted(files):
            if total <= max_bytes:
                break
            os.remove(path)
            total -= size
    except OSError:
        pass


def _preview_merged(url):
    """Merge a <=720p copy locally once, then stream that file via Range.

    Used when a platform splits video/audio (Instagram) or its CDN refuses
    direct streaming (TikTok 403).
    """
    if not HAS_FFMPEG:
        raise RuntimeError("Video này không có luồng xem trước, anh tải về rồi xem nhé.")
    cache = os.path.join(tempfile.gettempdir(), "vidsnap-preview")
    os.makedirs(cache, exist_ok=True)
    _cleanup_preview_cache(cache)
    stem = hashlib.sha256(url.encode()).hexdigest()[:24]
    path = os.path.join(cache, stem + ".mp4")
    if not (os.path.isfile(path) and os.path.getsize(path) > 0):
        opts = {
            **BASE_OPTS,
            "format": FORMAT_SELECTORS["sd"],
            "outtmpl": os.path.join(cache, stem + ".%(ext)s"),
            "merge_output_format": "mp4",
            "overwrites": True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.extract_info(url, download=True)
    if not (os.path.isfile(path) and os.path.getsize(path) > 0):
        raise RuntimeError("Không tạo được bản xem trước, anh tải về rồi xem nhé.")
    return path, {"_local_file": "1"}


def resolve_ytdlp(url):
    with yt_dlp.YoutubeDL({**BASE_OPTS, "skip_download": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError("Không lấy được thông tin video.")
    if info.get("entries") is not None:
        entries = [e for e in info["entries"] if e]
        if not entries:
            raise RuntimeError("Không tìm thấy video nào trong link.")
        info = entries[0]
    return {
        "platform": detect_platform(url),
        "title": (info.get("title") or info.get("fulltitle") or "Video").strip(),
        "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "",
        "thumbnail": pick_thumbnail(info),
        "duration": info.get("duration"),
        "formats": build_formats(info),
        "preview": pick_preview(info) is not None or HAS_FFMPEG,
        "url": url,
    }


# ------------------------------------------------------- Xiaohongshu fallback

def http_get(url, timeout=20, headers=None):
    req = urllib.request.Request(url, headers={
        "User-Agent": MOBILE_UA,
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept": "*/*",
        **(headers or {}),
    })
    return urllib.request.urlopen(req, timeout=timeout)


def extract_xhs_state(html):
    m = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\})\s*</script>", html, re.S)
    if not m:
        return None
    try:
        return json.loads(re.sub(r"\bundefined\b", "null", m.group(1)))
    except ValueError:
        return None


def _meta(html, prop):
    patterns = (
        rf'<meta[^>]+(?:name|property)=["\']{prop}["\'][^>]+content=["\']([^"\']+)',
        rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:name|property)=["\']{prop}["\']',
    )
    for pat in patterns:
        m = re.search(pat, html)
        if m:
            return m.group(1)
    return None


def parse_xhs(html):
    """Extract {title, uploader, thumbnail, video_url, duration} from a note page, or None."""
    out = {}
    state = extract_xhs_state(html) or {}
    note = None
    for entry in ((state.get("note") or {}).get("noteDetailMap") or {}).values():
        note = (entry or {}).get("note") or {}
        if note:
            break
    if note:
        out["title"] = note.get("title") or note.get("desc") or ""
        out["uploader"] = ((note.get("user") or {}).get("nickname")) or ""
        images = note.get("imageList") or []
        if images and isinstance(images[0], dict):
            out["thumbnail"] = images[0].get("urlDefault") or images[0].get("url")
        video = note.get("video") or {}
        stream = (video.get("media") or {}).get("stream") or {}
        urls = []
        for codec in ("h264", "h265", "av1"):
            for item in stream.get(codec) or []:
                if isinstance(item, dict):
                    if item.get("masterUrl"):
                        urls.append(item["masterUrl"])
                    urls.extend(item.get("backupUrls") or [])
        if urls:
            out["video_url"] = urls[0]
        capa = video.get("capa")
        if isinstance(capa, dict) and isinstance(capa.get("duration"), (int, float)):
            out["duration"] = capa["duration"]
    if not out.get("video_url"):
        out["video_url"] = _meta(html, "og:video")
    if not out.get("video_url"):
        m = (re.search(r'"masterUrl"\s*:\s*"(https?:[^"]+)"', html)
             or re.search(r'"(?:url|originVideoKey)"\s*:\s*"(https?:[^"]+\.mp4[^"]*)"', html))
        if m:
            out["video_url"] = m.group(1).replace("\\u002F", "/").replace("\\/", "/")
    if not out.get("title"):
        out["title"] = _meta(html, "og:title") or ""
    if not out.get("thumbnail"):
        out["thumbnail"] = _meta(html, "og:image")
    return out if out.get("video_url") else None


def fetch_xhs(url):
    with http_get(url) as r:
        final_url = r.geturl()
        html = r.read(3_000_000).decode("utf-8", "replace")
    data = parse_xhs(html)
    if not data:
        raise RuntimeError(
            "Không bóc được video từ Xiaohongshu. Bài viết có thể là bài ảnh, đã bị xoá, hoặc yêu cầu đăng nhập."
        )
    data["final_url"] = final_url
    return data


def direct_response(platform, data, url):
    formats = [
        {"kind": "v1080", "label": "HD 1080p", "tag": "HD 1080p", "quality": "1080p", "ext": "mp4"},
        {"kind": "v720", "label": "720p", "tag": "720p", "quality": "720p", "ext": "mp4"},
    ]
    if HAS_FFMPEG:
        formats.append({"kind": "mov", "label": "MOV", "tag": "MOV", "quality": "1080p", "ext": "mov"})
        for br in (192, 320):
            formats.append({"kind": f"mp3{br}", "label": f"MP3 {br}kbps", "tag": f"{br}kbps",
                            "quality": f"{br}kbps", "ext": "mp3"})
    return {
        "platform": platform,
        "title": (data.get("title") or f"Video {platform}").strip(),
        "uploader": data.get("uploader") or "",
        "thumbnail": data.get("thumbnail"),
        "duration": data.get("duration"),
        "formats": formats,
        "preview": True,
        "url": url,
    }


def resolve_xhs(url):
    data = fetch_xhs(url)
    return direct_response("Xiaohongshu", data, url)


# ---------------------------------------------------------- Douyin fallback
# yt-dlp's Douyin extractor needs fresh cookies; the mobile share page embeds
# everything in window._ROUTER_DATA, and its "playwm" URL becomes the
# watermark-free file when "playwm" is swapped for "play".

def extract_router_data(html):
    m = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def parse_douyin(html):
    data = extract_router_data(html) or {}
    item = None
    for v in (data.get("loaderData") or {}).values():
        if isinstance(v, dict):
            items = ((v.get("videoInfoRes") or {}).get("item_list")) or []
            if items and isinstance(items[0], dict):
                item = items[0]
                break
    if not item:
        return None
    video = item.get("video") or {}
    urls = []
    for br in sorted(video.get("bit_rate") or [], key=lambda b: (b or {}).get("bit_rate") or 0, reverse=True):
        urls += ((br or {}).get("play_addr") or {}).get("url_list") or []
    urls += (video.get("play_addr") or {}).get("url_list") or []
    urls = [u.replace("playwm", "play") for u in urls if isinstance(u, str) and u.startswith("http")]
    if not urls:
        return None  # photo post / live stream, no video file
    cover = ((video.get("cover") or {}).get("url_list")) or []
    duration = video.get("duration")
    return {
        "video_url": urls[0],
        "title": (item.get("desc") or "Video Douyin").strip(),
        "uploader": ((item.get("author") or {}).get("nickname")) or "",
        "thumbnail": cover[0] if cover else None,
        "duration": duration / 1000 if isinstance(duration, (int, float)) and duration > 0 else None,
        "referer": "https://www.douyin.com/",
    }


def fetch_douyin(url):
    with http_get(url) as r:
        final_url = r.geturl()
        html = r.read(4_000_000).decode("utf-8", "replace")
    if "_ROUTER_DATA" not in html:
        m = re.search(r"/(?:video|note)/(\d+)", final_url) or re.search(r"/(?:video|note)/(\d+)", url)
        if m:
            with http_get(f"https://www.iesdouyin.com/share/video/{m.group(1)}/") as r:
                final_url = r.geturl()
                html = r.read(4_000_000).decode("utf-8", "replace")
    data = parse_douyin(html)
    if not data:
        raise RuntimeError(
            "Không bóc được video Douyin. Link có thể là bài ảnh, video đã bị xoá hoặc yêu cầu đăng nhập."
        )
    data["final_url"] = final_url
    return data


def resolve_douyin(url):
    return direct_response("Douyin", fetch_douyin(url), url)


# ---------------------------------------------------------------- misc helpers

def safe_filename(title, ext):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title or "")
    name = re.sub(r"\s+", " ", name).strip(" .")[:80].strip() or "video"
    return f"{name}.{ext}"


def content_disposition(filename):
    stem, dot, ext = filename.rpartition(".")
    if not dot:
        stem, ext = filename, ""
    ascii_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_") or "video"
    ascii_name = f"{ascii_stem}.{ext}" if ext else ascii_stem
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(filename)}"


ERROR_HINTS = [
    (r"unsupported url", "Nền tảng hoặc link này chưa được hỗ trợ."),
    (r"requested format", "Định dạng này không khả dụng cho video. Hãy chọn định dạng khác."),
    (r"login|cookie|sign in|authentication|rate.?limit|too many requests|age.restricted|confirm your age",
     "Nền tảng yêu cầu đăng nhập hoặc đang giới hạn tần suất. Hãy thử lại sau hoặc dùng link công khai khác."),
    (r"private|not available|unavailable|removed|deleted|404|not found|no video",
     "Video không công khai hoặc đã bị xoá."),
    (r"unable to download webpage|timed out|connection|network|getaddrinfo|ssl|remote end closed|reset",
     "Không kết nối được tới nền tảng. Kiểm tra mạng rồi thử lại."),
]


def friendly_error(exc):
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))
    lines = [ln.strip() for ln in msg.splitlines() if ln.strip()]
    msg = re.sub(r"^ERROR:\s*", "", lines[-1]) if lines else ""
    for pattern, hint in ERROR_HINTS:
        if re.search(pattern, msg, re.I):
            return hint
    if re.search(r"[àáảãạăâđêôơưÀÁẢÃẠĂÂĐÊÔƠƯ]", msg):
        return msg  # already a user-facing Vietnamese message we wrote
    return msg or "Có lỗi xảy ra, hãy thử lại."


# ---------------------------------------------------------------- HTTP server

class Handler(BaseHTTPRequestHandler):
    server_version = "VidSnap/1.0"

    def log_message(self, fmt, *args):
        # windowed exe has no console: sys.stderr is None
        if sys.stderr is not None:
            sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, filename, ctype):
        self._responded = True
        size = os.path.getsize(path)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", content_disposition(filename))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                shutil.copyfileobj(f, self.wfile, 256 * 1024)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            with open(INDEX, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif parsed.path == "/api/download":
            self._handle_download(parsed)
        elif parsed.path == "/api/preview":
            self._handle_preview(parsed)
        elif parsed.path == "/api/thumbnail":
            self._handle_thumbnail(parsed)
        elif parsed.path == "/api/version":
            self._json(200, check_update())
        else:
            self._json(404, {"error": "Không tìm thấy."})

    def do_POST(self):
        if urllib.parse.urlparse(self.path).path != "/api/resolve":
            return self._json(404, {"error": "Không tìm thấy."})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._json(413, {"error": "Yêu cầu quá lớn."})
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw or b"{}")
            if not isinstance(payload, dict):
                raise ValueError
            url = validate_url(extract_url(str(payload.get("url", ""))))
        except InputError as e:
            return self._json(400, {"error": str(e)})
        except ValueError:
            return self._json(400, {"error": "Dữ liệu không hợp lệ."})
        try:
            if is_xhs(url):
                data = resolve_xhs(url)
            elif is_douyin(url):
                try:
                    data = resolve_douyin(url)
                except Exception:  # noqa: BLE001 - yt-dlp still copes with some Douyin links
                    data = resolve_ytdlp(url)
            else:
                data = resolve_ytdlp(url)
        except Exception as e:  # noqa: BLE001 - every failure is reported to the user
            return self._json(422, {"error": friendly_error(e)})
        self._json(200, data)

    # ---- downloads

    def _serve_preview_file(self, path):
        size = os.path.getsize(path)
        start, end, status = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:  # suffix range: last N bytes
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = f.read(min(256 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _handle_thumbnail(self, parsed):
        q = urllib.parse.parse_qs(parsed.query)
        url = (q.get("url") or [""])[0].strip()
        if not url:
            return self._json(400, {"error": "Thiếu link video."})
        try:
            data = resolve_xhs(url) if is_xhs(url) else (resolve_douyin(url) if is_douyin(url) else resolve_ytdlp(url))
            thumb = data.get("thumbnail")
            title = data.get("title") or "thumbnail"
            if not thumb:
                return self._json(422, {"error": "Video này không có ảnh thumbnail."})
            req = urllib.request.Request(thumb, headers={"User-Agent": MOBILE_UA})
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read(10 * 1024 * 1024)
                ctype = resp.headers.get_content_type() or "image/jpeg"
            ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}.get(ctype, "jpg")
            name = safe_filename(f"{title}-thumbnail", ext)
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Disposition", content_disposition(name))
            self.end_headers()
            self.wfile.write(body)
        except Exception as e:  # noqa: BLE001
            return self._json(422, {"error": friendly_error(e)})

    def _handle_preview(self, parsed):
        q = urllib.parse.parse_qs(parsed.query)
        try:
            url = validate_url(extract_url((q.get("url") or [""])[0]))
        except InputError as e:
            return self._json(400, {"error": str(e)})
        try:
            stream, headers = preview_source(url)
        except Exception as e:  # noqa: BLE001
            return self._json(422, {"error": friendly_error(e)})
        if headers.get("_local_file"):
            return self._serve_preview_file(stream)
        req_headers = dict(headers)
        req_headers.setdefault("User-Agent", MOBILE_UA)
        rng = self.headers.get("Range")
        if rng:
            req_headers["Range"] = rng
        req = urllib.request.Request(stream, headers=req_headers)
        try:
            upstream = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 410) and not is_xhs(url):
                try:
                    path, _ = _preview_merged(url)
                except Exception:  # noqa: BLE001 - report the CDN error instead
                    upstream = e
                else:
                    return self._serve_preview_file(path)
            else:
                upstream = e  # forward 416 etc. as-is
        except Exception as e:  # noqa: BLE001
            return self._json(422, {"error": friendly_error(e)})
        with upstream:
            self.send_response(upstream.status)
            for name in ("Content-Type", "Content-Length", "Content-Range"):
                value = upstream.headers.get(name)
                if value:
                    self.send_header(name, value)
            if not upstream.headers.get("Content-Type"):
                self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                shutil.copyfileobj(upstream, self.wfile, 256 * 1024)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _handle_download(self, parsed):
        self._responded = False
        q = urllib.parse.parse_qs(parsed.query)
        kind = (q.get("kind") or ["video"])[0]
        try:
            url = validate_url(extract_url((q.get("url") or [""])[0]))
            if kind not in FORMAT_SELECTORS:
                raise InputError("Định dạng không hợp lệ.")
        except InputError as e:
            return self._json(400, {"error": str(e)})
        try:
            if is_xhs(url):
                self._download_xhs(url, kind)
            elif is_douyin(url):
                try:
                    self._download_douyin(url, kind)
                except Exception:  # noqa: BLE001 - let yt-dlp have a go before giving up
                    if self._responded:
                        raise
                    self._download_ytdlp(url, kind)
            else:
                self._download_ytdlp(url, kind)
        except Exception as e:  # noqa: BLE001
            if not self._responded:
                self._json(422, {"error": friendly_error(e)})

    def _download_ytdlp(self, url, kind):
        if kind in AUDIO_BITRATES and not HAS_FFMPEG:
            kind = "video"
        tmp = tempfile.mkdtemp(prefix="vidsnap-")
        try:
            opts = {
                **BASE_OPTS,
                "format": FORMAT_SELECTORS[kind],
                "outtmpl": os.path.join(tmp, "media.%(ext)s"),
                "merge_output_format": "mp4",
                "overwrites": True,
            }
            if kind in AUDIO_BITRATES:
                opts["postprocessors"] = [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": AUDIO_BITRATES[kind],
                }]
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            if info and info.get("entries") is not None:
                entries = [e for e in info["entries"] if e]
                info = entries[0] if entries else (info or {})
            files = [os.path.join(tmp, n) for n in os.listdir(tmp) if os.path.isfile(os.path.join(tmp, n))]
            if not files:
                raise RuntimeError("Không tải được file video.")
            out_file = files[0]
            if kind == "mov" and HAS_FFMPEG:
                mov_path = os.path.join(tmp, "media.mov")
                subprocess.run(
                    ["ffmpeg", "-y", "-loglevel", "error", "-i", out_file,
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", mov_path],
                    check=True, timeout=600)
                out_file = mov_path
            ext = out_file.rsplit(".", 1)[-1].lower()
            ctype = mimetypes.guess_type(out_file)[0] or "application/octet-stream"
            title = (info or {}).get("title") or "video"
            self._send_file(out_file, safe_filename(title, ext), ctype)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _download_xhs(self, url, kind):
        self._download_direct(fetch_xhs(url), kind)

    def _download_douyin(self, url, kind):
        self._download_direct(fetch_douyin(url), kind)

    def _download_direct(self, data, kind):
        tmp = tempfile.mkdtemp(prefix="vidsnap-")
        try:
            video_path = os.path.join(tmp, "media.mp4")
            headers = {"Referer": data.get("referer") or data.get("final_url") or ""}
            with http_get(data["video_url"], headers=headers) as r, open(video_path, "wb") as f:
                shutil.copyfileobj(r, f, 256 * 1024)
            if os.path.getsize(video_path) == 0:
                raise RuntimeError("Không tải được file video từ Xiaohongshu.")
            out_file, ext = video_path, "mp4"
            if kind in AUDIO_BITRATES:
                if not HAS_FFMPEG:
                    raise RuntimeError("Máy chưa cài ffmpeg nên không tách được âm thanh MP3.")
                out_file = os.path.join(tmp, "media.mp3")
                ext = "mp3"
                subprocess.run(
                    ["ffmpeg", "-y", "-loglevel", "error", "-i", video_path, "-vn",
                     "-b:a", AUDIO_BITRATES[kind] + "k", out_file],
                    check=True, timeout=300,
                )
            elif kind in ("v720", "v480", "mov") and HAS_FFMPEG:
                cap = {"v720": 720, "v480": 480}.get(kind)
                ext = "mov" if kind == "mov" else "mp4"
                out_file = os.path.join(tmp, "converted." + ext)
                vf = []
                if cap:
                    vf = ["-vf", f"scale='if(gt(iw,ih),-2,min({cap},iw))':'if(gt(iw,ih),min({cap},ih),-2)'"]
                subprocess.run(
                    ["ffmpeg", "-y", "-loglevel", "error", "-i", video_path, *vf,
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", out_file],
                    check=True, timeout=600,
                )
            ctype = {"mp3": "audio/mpeg", "mov": "video/quicktime"}.get(ext, "video/mp4")
            self._send_file(out_file, safe_filename(data.get("title") or "video", ext), ctype)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def make_server(port=8000, host="127.0.0.1"):
    return ThreadingHTTPServer((host, port), Handler)


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream is None:  # windowed exe: no console attached
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    frozen = getattr(sys, "frozen", False)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else (8123 if frozen else 8000)
    host = "127.0.0.1"
    server = None
    for candidate in range(port, port + 20):
        try:
            server = make_server(candidate, host)
            port = candidate
            break
        except OSError:
            continue
    if server is None:
        raise SystemExit(f"Khong mo duoc cong {port}-{port + 19}, tat bot VidSnap dang chay roi thu lai.")
    if sys.stdout is not None:
        print(f"VidSnap dang chay tai http://{host}:{port}  (Ctrl+C de dung)")
    if frozen:
        threading.Timer(0.8, webbrowser.open, args=(f"http://127.0.0.1:{port}",)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
