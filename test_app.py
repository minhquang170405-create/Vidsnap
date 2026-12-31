"""Self-checks for VidSnap:  python -m unittest test_app -v"""
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app


class UrlTests(unittest.TestCase):
    def test_extract_url_from_share_text(self):
        text = "Xem video này hay lắm! https://vt.tiktok.com/ZSabc123/ xem ngay nhé."
        self.assertEqual(app.extract_url(text), "https://vt.tiktok.com/ZSabc123/")

    def test_extract_url_strips_trailing_punctuation(self):
        self.assertEqual(app.extract_url("(https://v.douyin.com/iABC/)."), "https://v.douyin.com/iABC/")

    def test_extract_url_rejects_non_url(self):
        for bad in ("", "   ", "không có link", "www.tiktok.com/@a/video/1"):
            with self.assertRaises(app.InputError):
                app.extract_url(bad)

    def test_validate_url_rejects_bad_schemes_and_internal_hosts(self):
        for bad in ("ftp://example.com/x", "", "http://", "http://localhost:8000/x",
                    "http://127.0.0.1/x", "http://[::1]/x", "http://192.168.1.1/x", "http://10.0.0.5/"):
            with self.assertRaises(app.InputError, msg=bad):
                app.validate_url(bad)

    def test_validate_url_accepts_public_host(self):
        fake = [(2, 2, 6, "", ("93.184.216.34", 0))]
        with mock.patch("app.socket.getaddrinfo", return_value=fake):
            self.assertEqual(app.validate_url("https://www.tiktok.com/@a/video/1"), "https://www.tiktok.com/@a/video/1")

    def test_validate_url_rejects_host_resolving_to_private_ip(self):
        fake = [(2, 2, 6, "", ("10.1.2.3", 0))]
        with mock.patch("app.socket.getaddrinfo", return_value=fake):
            with self.assertRaises(app.InputError):
                app.validate_url("https://evil.example.com/video")

    def test_detect_platform(self):
        cases = {
            "https://www.tiktok.com/@a/video/1": "TikTok",
            "https://vt.tiktok.com/ZSabc/": "TikTok",
            "https://www.instagram.com/reel/abc/": "Instagram",
            "https://www.douyin.com/video/123": "Douyin",
            "https://v.douyin.com/iABC/": "Douyin",
            "https://www.xiaohongshu.com/explore/abc": "Xiaohongshu",
            "https://xhslink.com/a/xyz": "Xiaohongshu",
            "https://www.rednote.com/explore/abc": "Xiaohongshu",
            "https://fb.watch/abc/": "Facebook",
            "https://example.org/video.mp4": "Khác",
        }
        for url, expected in cases.items():
            self.assertEqual(app.detect_platform(url), expected, url)
            self.assertEqual(app.is_xhs(url), expected == "Xiaohongshu", url)


XHS_HTML_STATE = """<html><head><title>x</title>
<meta name="og:title" content="Tiêu đề dự phòng"></head><body>
<script>window.__INITIAL_STATE__={"note":{"noteDetailMap":{"abc":{"note":{
  "title":"Món ngon Hà Nội","desc":"","user":{"nickname":"Bếp Nhà"},
  "imageList":[{"urlDefault":"https://sns-img.example/cover.jpg"}],
  "video":{"capa":{"duration":42},"media":{"stream":{
     "h265":[{"masterUrl":"https://sns-video.example/h265.mp4"}],
     "h264":[{"masterUrl":"https://sns-video.example/h264.mp4","backupUrls":["https://sns-video.example/backup.mp4"]}]
  }}}
}}}},"extra":undefined}</script></body></html>"""


class XhsParseTests(unittest.TestCase):
    def test_parse_state_json(self):
        data = app.parse_xhs(XHS_HTML_STATE)
        self.assertEqual(data["video_url"], "https://sns-video.example/h264.mp4")
        self.assertEqual(data["title"], "Món ngon Hà Nội")
        self.assertEqual(data["uploader"], "Bếp Nhà")
        self.assertEqual(data["thumbnail"], "https://sns-img.example/cover.jpg")
        self.assertEqual(data["duration"], 42)

    def test_parse_og_video_fallback(self):
        html = '<meta property="og:video" content="https://cdn.example/v.mp4"><meta property="og:title" content="T">'
        data = app.parse_xhs(html)
        self.assertEqual(data["video_url"], "https://cdn.example/v.mp4")
        self.assertEqual(data["title"], "T")

    def test_parse_meta_reversed_attribute_order(self):
        html = '<meta content="https://cdn.example/v.mp4" property="og:video">'
        self.assertEqual(app.parse_xhs(html)["video_url"], "https://cdn.example/v.mp4")

    def test_parse_master_url_regex_fallback(self):
        html = '<script>x = {"masterUrl":"https:\\u002F\\u002Fcdn.example\\u002Fv.mp4"}</script>'
        self.assertEqual(app.parse_xhs(html)["video_url"], "https://cdn.example/v.mp4")

    def test_parse_image_note_returns_none(self):
        html = "<html><body>no video here</body></html>"
        self.assertIsNone(app.parse_xhs(html))


DY_HTML = """<html><body><script>window._ROUTER_DATA = {"loaderData":{"video_(id)/page":{"videoInfoRes":{"item_list":[{
  "desc":"Video thử Douyin #test","author":{"nickname":"Tác giả"},
  "video":{"duration":28306,
    "play_addr":{"url_list":["https://aweme.snssdk.com/aweme/v1/playwm/?video_id=abc&ratio=720p&line=0"]},
    "cover":{"url_list":["https://p3.douyinpic.com/cover.webp"]},
    "bit_rate":[]}
}]}}}}</script></body></html>"""

DY_HTML_BITRATES = """<script>window._ROUTER_DATA = {"loaderData":{"video_(id)/page":{"videoInfoRes":{"item_list":[{
  "desc":"d","author":{"nickname":"a"},
  "video":{"duration":1000,"play_addr":{"url_list":["https://x/playwm/low"]},"bit_rate":[
     {"bit_rate":800,"play_addr":{"url_list":["https://x/play/low"]}},
     {"bit_rate":1500,"play_addr":{"url_list":["https://x/play/high"]}}
  ]}}]}}}}</script>"""


class DouyinParseTests(unittest.TestCase):
    def test_parse_router_data_and_strip_watermark(self):
        data = app.parse_douyin(DY_HTML)
        self.assertEqual(data["video_url"], "https://aweme.snssdk.com/aweme/v1/play/?video_id=abc&ratio=720p&line=0")
        self.assertEqual(data["title"], "Video thử Douyin #test")
        self.assertEqual(data["uploader"], "Tác giả")
        self.assertEqual(data["thumbnail"], "https://p3.douyinpic.com/cover.webp")
        self.assertAlmostEqual(data["duration"], 28.306)
        self.assertEqual(data["referer"], "https://www.douyin.com/")

    def test_parse_prefers_highest_bitrate(self):
        self.assertIn("/play/high", app.parse_douyin(DY_HTML_BITRATES)["video_url"])

    def test_parse_photo_post_returns_none(self):
        self.assertIsNone(app.parse_douyin('<script>window._ROUTER_DATA = {"loaderData":{"x":{"videoInfoRes":{"item_list":[{"images":[]}]}}}}</script>'))
        self.assertIsNone(app.parse_douyin("<html>nothing</html>"))

    def test_fetch_douyin_follows_short_link_then_uses_share_page(self):
        calls = []

        def fake_get(url, **kw):
            calls.append(url)
            if "douyin.com/video/123" in url:
                return FakeResp(b"<html>js only</html>", "https://www.douyin.com/video/123")
            return FakeResp(DY_HTML.encode(), "https://www.iesdouyin.com/share/video/123/")

        with mock.patch.object(app, "http_get", side_effect=fake_get):
            data = app.fetch_douyin("https://www.douyin.com/video/123")
        self.assertEqual(calls[1], "https://www.iesdouyin.com/share/video/123/")
        self.assertIn("play/?video_id=abc", data["video_url"])

    def test_fetch_douyin_raises_when_no_video(self):
        with mock.patch.object(app, "http_get", side_effect=lambda url, **kw: FakeResp(b"<html></html>", url)):
            with self.assertRaises(RuntimeError):
                app.fetch_douyin("https://v.douyin.com/abc/")

    def test_is_douyin(self):
        self.assertTrue(app.is_douyin("https://v.douyin.com/abc/"))
        self.assertTrue(app.is_douyin("https://www.iesdouyin.com/share/video/1/"))
        self.assertFalse(app.is_douyin("https://www.tiktok.com/@a/video/1"))


class FormatTests(unittest.TestCase):
    def test_formats_hd(self):
        info = {"formats": [
            {"vcodec": "h264", "width": 1920, "height": 1080},
            {"vcodec": "h264", "width": 1280, "height": 720},
            {"vcodec": "none", "acodec": "aac"},
        ]}
        fmts = app.build_formats(info)
        self.assertEqual([f["kind"] for f in fmts],
                         ["v1080", "v720", "mov", "mp3192", "mp3320"]
                         if app.HAS_FFMPEG else ["v1080", "v720"])
        self.assertEqual(fmts[0]["quality"], "1080p")
        self.assertEqual(fmts[0]["tag"], "HD 1080p")
        self.assertEqual(fmts[1]["quality"], "720p")

    def test_formats_vertical_video(self):
        info = {"formats": [
            {"vcodec": "vp9", "width": 1080, "height": 1920},
            {"vcodec": "vp9", "width": 720, "height": 1280},
            {"vcodec": "vp9", "width": 540, "height": 960},
            {"vcodec": "vp9", "width": 360, "height": 640},
        ]}
        fmts = app.build_formats(info)
        self.assertEqual(fmts[0]["quality"], "1080p")
        self.assertEqual(fmts[1]["kind"], "v720")
        self.assertEqual(fmts[1]["quality"], "720p")

    def test_no_sd_button_when_only_one_quality(self):
        info = {"formats": [{"vcodec": "h264", "width": 576, "height": 1024}, {"vcodec": "h264", "width": 576, "height": 1024}]}
        kinds = [f["kind"] for f in app.build_formats(info)]
        self.assertNotIn("sd", kinds)

    def test_sd_selector_matches_vertical_and_landscape(self):
        sd = app.FORMAT_SELECTORS["sd"]
        self.assertIn("[height>=481][height<=720][aspect_ratio>=1]", sd)
        self.assertIn("[width>=481][width<=720][aspect_ratio<1]", sd)
        self.assertTrue(sd.endswith("/best"))

    def test_formats_sd_only(self):
        info = {"formats": [{"vcodec": "h264", "width": 1280, "height": 720}], "height": 720}
        kinds = [f["kind"] for f in app.build_formats(info)]
        self.assertEqual(kinds, ["v720", "mov", "mp3192", "mp3320"]
                         if app.HAS_FFMPEG else ["v720"])

    def test_formats_no_list(self):
        kinds = [f["kind"] for f in app.build_formats({})]
        self.assertEqual(kinds[0], "video")

    def test_pick_preview_prefers_progressive_under_720(self):
        info = {"formats": [
            {"vcodec": "h264", "acodec": "none", "width": 1080, "height": 1920, "url": "https://v/hd-only"},
            {"vcodec": "h264", "acodec": "aac", "width": 1080, "height": 1920, "url": "https://v/1080"},
            {"vcodec": "h264", "acodec": "aac", "width": 720, "height": 1280, "url": "https://v/720"},
            {"vcodec": "h264", "acodec": "aac", "width": 360, "height": 640, "url": "https://v/360"},
            {"vcodec": "h264", "acodec": "aac", "width": 720, "height": 1280, "url": "https://v/hls", "protocol": "m3u8_native"},
        ]}
        self.assertEqual(app.pick_preview(info)["url"], "https://v/720")

    def test_pick_preview_none_without_progressive(self):
        info = {"formats": [{"vcodec": "h264", "acodec": "none", "url": "https://v/x"}]}
        self.assertIsNone(app.pick_preview(info))
        self.assertIsNone(app.pick_preview({}))


class HelperTests(unittest.TestCase):
    def test_safe_filename(self):
        self.assertEqual(app.safe_filename('a/b:c*?"<>|d', "mp4"), "a b c d.mp4")
        self.assertEqual(app.safe_filename("", "mp4"), "video.mp4")
        self.assertEqual(app.safe_filename("..", "mp4"), "video.mp4")
        self.assertEqual(app.safe_filename("Tiếng Việt có dấu", "mp3"), "Tiếng Việt có dấu.mp3")
        self.assertLessEqual(len(app.safe_filename("x" * 300, "mp4")), 85)

    def test_content_disposition(self):
        cd = app.content_disposition("Bài hay.mp4")
        self.assertIn('filename="B_i_hay.mp4"', cd)
        self.assertIn("filename*=UTF-8''" + urllib.parse.quote("Bài hay.mp4"), cd)
        cd_cn = app.content_disposition("中文视频.mp4")
        self.assertIn('filename="video.mp4"', cd_cn)
        self.assertIn("filename*=UTF-8''" + urllib.parse.quote("中文视频.mp4"), cd_cn)

    def test_friendly_error_maps_known_cases(self):
        self.assertEqual(app.friendly_error(Exception("ERROR: Unsupported URL: https://x")),
                         "Nền tảng hoặc link này chưa được hỗ trợ.")
        self.assertIn("đăng nhập", app.friendly_error(Exception("ERROR: [TikTok] video: Sign in to confirm")))
        self.assertIn("không công khai", app.friendly_error(Exception("ERROR: [Instagram] abc: Video is private")))
        self.assertIn("kết nối", app.friendly_error(Exception("ERROR: Unable to download webpage: timed out")))
        self.assertEqual(app.friendly_error(RuntimeError("Không tìm thấy video nào.")), "Không tìm thấy video nào.")
        self.assertEqual(app.friendly_error(Exception("")), "Có lỗi xảy ra, hãy thử lại.")


class FakeYDL:
    """Stands in for yt_dlp.YoutubeDL in both resolve and download paths."""
    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        if download:
            # Mimic yt-dlp: the audio postprocessor replaces the file with an .mp3
            pp = self.opts.get("postprocessors") or []
            if pp and pp[0].get("preferredcodec") == "mp3":
                path = self.opts["outtmpl"].replace("%(ext)s", "mp3")
                payload = b"ID3FAKEMP3"
            else:
                path = self.opts["outtmpl"].replace("%(ext)s", "mp4")
                payload = b"FAKEVIDEO-BYTES"
            with open(path, "wb") as f:
                f.write(payload)
            return {"title": 'Xin/chào: "video"?'}
        return {
            "title": "Video thử nghiệm",
            "uploader": "bob",
            "thumbnail": "https://img.example/t.jpg",
            "duration": 12.5,
            "formats": [{"vcodec": "h264", "height": 1080, "acodec": "aac"}],
        }


class FakeResp(io.BytesIO):
    def __init__(self, data, url=""):
        super().__init__(data)
        self._url = url

    def geturl(self):
        return self._url


@mock.patch("app.validate_url", side_effect=lambda u: u)
class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.make_server(0)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, path, payload=None, raw=None, method=None):
        data = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method or ("POST" if data is not None else "GET"),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def post_resolve(self, payload=None, raw=None):
        code, _, body = self.request("/api/resolve", payload=payload, raw=raw)
        return code, json.loads(body)

    # ---- static + routing

    def test_index_served(self, _):
        code, headers, body = self.request("/")
        self.assertEqual(code, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn("VidSnap", body.decode("utf-8"))

    def test_unknown_route_404(self, _):
        self.assertEqual(self.request("/nope")[0], 404)
        self.assertEqual(self.request("/api/other", payload={})[0], 404)

    def test_static_traversal_blocked(self, _):
        self.assertEqual(self.request("/../app.py")[0], 404)
        self.assertEqual(self.request("/static/index.html")[0], 404)

    # ---- resolve validation

    def test_resolve_bad_json(self, _):
        code, data = self.post_resolve(raw=b"{not json")
        self.assertEqual(code, 400)

    def test_resolve_non_object_json(self, _):
        code, data = self.post_resolve(raw=b"[1,2]")
        self.assertEqual(code, 400)

    def test_resolve_missing_url(self, _):
        code, data = self.post_resolve({"url": ""})
        self.assertEqual(code, 400)
        self.assertIn("link", data["error"])

    def test_resolve_body_too_large(self, _):
        code, _, _ = self.request("/api/resolve", raw=b"{" + b" " * (app.MAX_BODY + 10) + b"}")
        self.assertEqual(code, 413)

    # ---- resolve yt-dlp path

    def test_resolve_ok(self, _):
        with mock.patch.object(app.yt_dlp, "YoutubeDL", FakeYDL):
            code, data = self.post_resolve({"url": "xem cái này https://www.tiktok.com/@a/video/1 nhé"})
        self.assertEqual(code, 200)
        self.assertEqual(data["platform"], "TikTok")
        self.assertEqual(data["title"], "Video thử nghiệm")
        self.assertEqual(data["uploader"], "bob")
        self.assertEqual(data["url"], "https://www.tiktok.com/@a/video/1")
        self.assertEqual(data["formats"][0]["kind"], "v1080")
        self.assertEqual(data["formats"][0]["quality"], "1080p")

    def test_resolve_playlist_takes_first_entry(self, _):
        class PlaylistYDL(FakeYDL):
            def extract_info(self, url, download=False):
                return {"entries": [{"title": "Bài 1", "formats": []}, None]}
        with mock.patch.object(app.yt_dlp, "YoutubeDL", PlaylistYDL):
            code, data = self.post_resolve({"url": "https://www.instagram.com/p/abc/"})
        self.assertEqual(code, 200)
        self.assertEqual(data["title"], "Bài 1")

    def test_resolve_platform_error_is_422_with_hint(self, _):
        class FailYDL(FakeYDL):
            def extract_info(self, url, download=False):
                raise RuntimeError("ERROR: Unsupported URL: https://example.org/foo")
        with mock.patch.object(app.yt_dlp, "YoutubeDL", FailYDL):
            code, data = self.post_resolve({"url": "https://example.org/foo"})
        self.assertEqual(code, 422)
        self.assertIn("chưa được hỗ trợ", data["error"])

    # ---- resolve xhs path

    def test_resolve_xhs(self, _):
        fake = {"video_url": "https://sns-video.example/v.mp4", "final_url": "https://www.xiaohongshu.com/explore/1",
                "title": "Món ngon", "uploader": "Bếp", "thumbnail": "https://img/c.jpg", "duration": None}
        with mock.patch.object(app, "fetch_xhs", return_value=fake):
            code, data = self.post_resolve({"url": "https://xhslink.com/a/xyz"})
        self.assertEqual(code, 200)
        self.assertEqual(data["platform"], "Xiaohongshu")
        self.assertEqual(data["title"], "Món ngon")
        self.assertEqual([f["kind"] for f in data["formats"]][0], "v1080")

    def test_resolve_xhs_no_video_is_422(self, _):
        with mock.patch.object(app, "fetch_xhs", side_effect=RuntimeError("Không bóc được video từ Xiaohongshu.")):
            code, data = self.post_resolve({"url": "https://xhslink.com/a/xyz"})
        self.assertEqual(code, 422)
        self.assertIn("Xiaohongshu", data["error"])

    # ---- downloads

    def test_download_bad_kind(self, _):
        code, _, body = self.request("/api/download?url=https://www.tiktok.com/@a/video/1&kind=exe")
        self.assertEqual(code, 400)

    def test_download_missing_url(self, _):
        code, _, _ = self.request("/api/download?kind=video")
        self.assertEqual(code, 400)

    def test_download_ytdlp_ok(self, _):
        with mock.patch.object(app.yt_dlp, "YoutubeDL", FakeYDL):
            code, headers, body = self.request(
                "/api/download?url=" + urllib.parse.quote("https://www.tiktok.com/@a/video/1") + "&kind=video")
        self.assertEqual(code, 200)
        self.assertEqual(body, b"FAKEVIDEO-BYTES")
        self.assertEqual(headers["Content-Type"], "video/mp4")
        cd = headers["Content-Disposition"]
        self.assertIn(urllib.parse.quote("Xin chào video.mp4"), cd)
        self.assertIn('filename="Xin_ch_o_video.mp4"', cd)

    def test_download_ytdlp_audio_makes_mp3(self, _):
        captured = {}

        class RecordingYDL(FakeYDL):
            def __init__(self, opts):
                super().__init__(opts)
                captured.update(opts)

        with mock.patch.object(app.yt_dlp, "YoutubeDL", RecordingYDL):
            code, headers, body = self.request(
                "/api/download?url=" + urllib.parse.quote("https://www.tiktok.com/@a/video/1") + "&kind=audio")
        self.assertEqual(code, 200)
        self.assertEqual(body, b"ID3FAKEMP3")
        self.assertEqual(headers["Content-Type"], "audio/mpeg")
        self.assertIn(urllib.parse.quote("Xin chào video.mp3"), headers["Content-Disposition"])
        self.assertEqual(captured["postprocessors"][0]["preferredcodec"], "mp3")
        self.assertEqual(captured["format"], app.FORMAT_SELECTORS["video"] if not app.HAS_FFMPEG else app.FORMAT_SELECTORS["audio"])

    def test_format_sort_prefers_h264(self, _):
        self.assertEqual(app.BASE_OPTS["format_sort"], ["res", "vcodec:h264"])

    def test_download_xhs_video_and_audio(self, _):
        fake = {"video_url": "https://sns-video.example/v.mp4", "final_url": "https://www.xiaohongshu.com/explore/1",
                "title": "Món ngon"}
        with mock.patch.object(app, "fetch_xhs", return_value=fake), \
                mock.patch.object(app, "http_get", side_effect=lambda url, **kw: FakeResp(b"XHSVIDEO", url)):
            code, headers, body = self.request(
                "/api/download?url=" + urllib.parse.quote("https://xhslink.com/a/xyz") + "&kind=video")
        self.assertEqual(code, 200)
        self.assertEqual(body, b"XHSVIDEO")
        self.assertEqual(headers["Content-Type"], "video/mp4")
        self.assertIn(urllib.parse.quote("Món ngon.mp4"), headers["Content-Disposition"])

    @unittest.skipUnless(app.HAS_FFMPEG, "ffmpeg not installed")
    def test_download_xhs_audio_uses_ffmpeg(self, _):
        tmp = tempfile.mkdtemp(prefix="vidsnap-test-")
        self.addCleanup(shutil.rmtree, tmp, True)
        src = os.path.join(tmp, "src.mp4")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                        "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=1",
                        "-shortest", "-c:v", "libx264", "-c:a", "aac", "-pix_fmt", "yuv420p", src],
                       check=True, timeout=60)
        with open(src, "rb") as f:
            mp4 = f.read()
        fake = {"video_url": "https://sns-video.example/v.mp4", "final_url": "https://www.xiaohongshu.com/explore/1",
                "title": "Audio test"}
        with mock.patch.object(app, "fetch_xhs", return_value=fake), \
                mock.patch.object(app, "http_get", side_effect=lambda url, **kw: FakeResp(mp4, url)):
            code, headers, body = self.request(
                "/api/download?url=" + urllib.parse.quote("https://xhslink.com/a/xyz") + "&kind=audio")
        self.assertEqual(code, 200)
        self.assertEqual(headers["Content-Type"], "audio/mpeg")
        self.assertIn(urllib.parse.quote("Audio test.mp3"), headers["Content-Disposition"])
        self.assertGreater(len(body), 1000)
        self.assertTrue(body[:3] == b"ID3" or body[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"))

    # ---- douyin path

    def test_resolve_douyin(self, _):
        fake = {"video_url": "https://cdn/v.mp4", "final_url": "https://www.iesdouyin.com/share/video/1/",
                "title": "Bài Douyin", "uploader": "A", "thumbnail": "https://img/c.jpg", "duration": 12.0}
        with mock.patch.object(app, "fetch_douyin", return_value=fake):
            code, data = self.post_resolve({"url": "https://v.douyin.com/abc/"})
        self.assertEqual(code, 200)
        self.assertEqual(data["platform"], "Douyin")
        self.assertEqual(data["title"], "Bài Douyin")
        self.assertEqual(data["formats"][0]["kind"], "v1080")

    def test_resolve_douyin_falls_back_to_ytdlp(self, _):
        with mock.patch.object(app, "fetch_douyin", side_effect=RuntimeError("Không bóc được video Douyin.")), \
                mock.patch.object(app.yt_dlp, "YoutubeDL", FakeYDL):
            code, data = self.post_resolve({"url": "https://www.douyin.com/video/1"})
        self.assertEqual(code, 200)
        self.assertEqual(data["platform"], "Douyin")
        self.assertEqual(data["title"], "Video thử nghiệm")

    def test_download_douyin_video(self, _):
        fake = {"video_url": "https://cdn/v.mp4", "final_url": "https://www.iesdouyin.com/share/video/1/",
                "title": "Bài Douyin", "referer": "https://www.douyin.com/"}
        seen = {}

        def fake_get(url, **kw):
            seen.update(kw)
            return FakeResp(b"DYVIDEO", url)

        with mock.patch.object(app, "fetch_douyin", return_value=fake), \
                mock.patch.object(app, "http_get", side_effect=fake_get):
            code, headers, body = self.request(
                "/api/download?url=" + urllib.parse.quote("https://v.douyin.com/abc/") + "&kind=video")
        self.assertEqual(code, 200)
        self.assertEqual(body, b"DYVIDEO")
        self.assertEqual(headers["Content-Type"], "video/mp4")
        self.assertIn(urllib.parse.quote("Bài Douyin.mp4"), headers["Content-Disposition"])
        self.assertEqual(seen["headers"]["Referer"], "https://www.douyin.com/")

    def test_download_douyin_falls_back_to_ytdlp(self, _):
        with mock.patch.object(app, "fetch_douyin", side_effect=RuntimeError("Không bóc được video Douyin.")), \
                mock.patch.object(app.yt_dlp, "YoutubeDL", FakeYDL):
            code, _, body = self.request(
                "/api/download?url=" + urllib.parse.quote("https://v.douyin.com/abc/") + "&kind=video")
        self.assertEqual(code, 200)
        self.assertEqual(body, b"FAKEVIDEO-BYTES")

    def test_download_platform_error_is_422(self, _):
        class FailYDL(FakeYDL):
            def extract_info(self, url, download=False):
                raise RuntimeError("ERROR: [TikTok] video: Video is private")
        with mock.patch.object(app.yt_dlp, "YoutubeDL", FailYDL):
            code, _, body = self.request(
                "/api/download?url=" + urllib.parse.quote("https://www.tiktok.com/@a/video/1") + "&kind=video")
        self.assertEqual(code, 422)
        self.assertIn("không công khai", json.loads(body)["error"])


    def get_version(self):
        host, port = self.server.server_address
        conn = http.client.HTTPConnection(host, port, timeout=10)
        conn.request("GET", "/api/version")
        r = conn.getresponse()
        body = r.read()
        conn.close()
        return r.status, json.loads(body)

    # ---- preview

    def test_preview_streams_with_range(self, _):
        seen = {}

        class Upstream(io.BytesIO):
            status = 206
            headers = {"Content-Type": "video/mp4", "Content-Length": "4",
                       "Content-Range": "bytes 2-5/10"}

        def fake_open(req, timeout=None):
            seen["url"] = req.full_url
            seen["range"] = req.headers.get("Range")
            return Upstream(b"2345")

        with mock.patch.object(app, "preview_source",
                               return_value=("https://cdn.example/v.mp4", {"Referer": "https://www.tiktok.com/"})) as src, \
                mock.patch.object(app.urllib.request, "urlopen", side_effect=fake_open):
            host, port = self.server.server_address
            conn = http.client.HTTPConnection(host, port, timeout=10)
            conn.request("GET", "/api/preview?url=" + urllib.parse.quote("https://www.tiktok.com/@a/video/1"),
                         headers={"Range": "bytes=2-5"})
            r = conn.getresponse()
            self.assertEqual(r.status, 206)
            self.assertEqual(r.getheader("Content-Range"), "bytes 2-5/10")
            self.assertEqual(r.getheader("Accept-Ranges"), "bytes")
            self.assertEqual(r.read(), b"2345")
            conn.close()
        src.assert_called_once()
        self.assertEqual(seen["range"], "bytes=2-5")

    def test_preview_missing_url_400(self, _):
        self.assertEqual(self.request("/api/preview")[0], 400)

    def test_resolve_reports_preview_flag(self, _):
        class PreviewYDL(FakeYDL):
            def extract_info(self, url, download=False):
                data = super().extract_info(url, download)
                data["formats"] = [{"vcodec": "h264", "acodec": "aac", "width": 720,
                                    "height": 1280, "url": "https://v/720"}]
                return data
        with mock.patch.object(app.yt_dlp, "YoutubeDL", PreviewYDL):
            code, data = self.post_resolve({"url": "https://www.tiktok.com/@a/video/1"})
        self.assertEqual(code, 200)
        self.assertTrue(data["preview"])

    def test_preview_local_file_range(self, _):
        fd, path = tempfile.mkstemp(suffix=".mp4")
        with os.fdopen(fd, "wb") as f:
            f.write(b"0123456789")
        self.addCleanup(os.unlink, path)
        with mock.patch.object(app, "preview_source", return_value=(path, {"_local_file": "1"})):
            host, port = self.server.server_address
            conn = http.client.HTTPConnection(host, port, timeout=10)
            conn.request("GET", "/api/preview?url=" + urllib.parse.quote("https://www.instagram.com/reels/x/"),
                         headers={"Range": "bytes=2-5"})
            r = conn.getresponse()
            self.assertEqual(r.status, 206)
            self.assertEqual(r.getheader("Content-Range"), "bytes 2-5/10")
            self.assertEqual(r.read(), b"2345")
            conn.close()

    def test_version_reports_update(self, _):
        payload = json.dumps({"tag_name": "v99.0.0", "html_url": "https://github.com/x/releases/v99",
                              "assets": [{"name": "VidSnap.exe",
                                          "browser_download_url": "https://github.com/x/VidSnap.exe"}]}).encode()
        app._UPDATE_CACHE.update(at=0.0, data=None)
        with mock.patch.object(app.urllib.request, "urlopen", return_value=io.BytesIO(payload)), \
                mock.patch.object(app.sys, "platform", "win32"):
            code, data = self.get_version()
        self.assertEqual(code, 200)
        self.assertEqual(data["current"], app.VERSION)
        self.assertEqual(data["latest"], "99.0.0")
        self.assertTrue(data["update_available"])
        self.assertTrue(data["download_url"].endswith("VidSnap.exe"))
        app._UPDATE_CACHE.update(at=0.0, data=None)

    def test_version_check_never_raises(self, _):
        app._UPDATE_CACHE.update(at=0.0, data=None)
        with mock.patch.object(app.urllib.request, "urlopen", side_effect=OSError("offline")):
            code, data = self.get_version()
        self.assertEqual(code, 200)
        self.assertFalse(data["update_available"])
        app._UPDATE_CACHE.update(at=0.0, data=None)


if __name__ == "__main__":
    unittest.main()
