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

The server listens on `127.0.0.1` only. Set `VIDSNAP_PASSWORD` to require
HTTP Basic Auth on every route (username is ignored, only the password
matters) — recommended when exposing the app publicly, e.g. via
Tailscale Funnel. If `ffmpeg` is on your PATH, VidSnap
can merge separate video/audio streams for the best quality; without it, it
falls back to single-file formats.

## Deploy (Render)

The repo ships a `Dockerfile` (Python + ffmpeg) and a `render.yaml`
blueprint for Render's free web service plan:

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/minhquang170405-create/Vidsnap)

The free instance sleeps after ~15 minutes idle, so the first request
after a break can take about a minute. Note that some platforms rate-limit
or block datacenter IPs, so a link that works locally may fail online.

## Test

```bash
python -m unittest test_app.py
```
