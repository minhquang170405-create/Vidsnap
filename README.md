# VidSnap

Paste a social link, download the video. VidSnap is a small local web app
(Python standard library + [yt-dlp](https://github.com/yt-dlp/yt-dlp)) that
fetches videos from platforms such as TikTok and Instagram.

## Run

```bash
pip install -r requirements.txt
python app.py          # http://127.0.0.1:8000
python app.py 8123     # custom port
```

The server listens on `127.0.0.1` only. If `ffmpeg` is on your PATH, VidSnap
can merge separate video/audio streams for the best quality; without it, it
falls back to single-file formats.

## Test

```bash
python -m unittest test_app.py
```
