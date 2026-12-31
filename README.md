# VidSnap

Paste a social link, preview the video right in the page, then download it.
VidSnap is a small local web app (Python standard library +
[yt-dlp](https://github.com/yt-dlp/yt-dlp)) for TikTok, Instagram, Douyin,
Xiaohongshu, Facebook, YouTube, Threads, X, Pinterest, Reddit, Bilibili
and more.

## Features

- **Paste and preview**: paste a link anywhere on the page and the video
  opens in an in-page player — no extra clicks needed to load it.
- **Seek and speed**: drag the seek bar, jump −10s/+10s, and play at
  0.5x, 0.75x, 1x, 1.25x, 1.5x or 2x before deciding to download.
- **Download your way**: best-quality MP4 (HD), a lighter ≤720p copy, or
  MP3 audio. Files save straight to your Downloads folder.
- **No watermark** where the platform serves a clean stream (TikTok,
  Douyin and Xiaohongshu included, via built-in fallbacks).
- **Local only**: the server listens on `127.0.0.1`; nothing is uploaded
  anywhere.

## Download (Windows)

Grab the ready-made `VidSnap.exe` (full build, ffmpeg bundled) from the
[latest release](https://github.com/minhquang170405-create/Vidsnap/releases/latest):
double-click it and the app opens in your browser — no Python needed,
no console window. The exe is unsigned, so Windows SmartScreen may warn
on first run (More info → Run anyway).

## Run from source

```bash
pip install -r requirements.txt
python app.py          # http://127.0.0.1:8000
python app.py 8123     # custom port
```

The server listens on `127.0.0.1` only. If `ffmpeg` is on your PATH,
VidSnap can merge separate video/audio streams for the best quality and
for previews on platforms that split them (e.g. Instagram); without it,
it falls back to single-file formats.

## Build the Windows .exe

```powershell
powershell -ExecutionPolicy Bypass -File build-exe.ps1        # lite
powershell -ExecutionPolicy Bypass -File build-exe.ps1 -Full  # + ffmpeg
```

The lite build has no MP3/HD merge unless ffmpeg is on the user's PATH;
the full build bundles ffmpeg and is much larger. yt-dlp goes stale as
platforms change, so rebuild periodically. Pushing a `v*` tag builds the
full exe on GitHub Actions and attaches it to the release.

## Test

```bash
python -m unittest test_app.py
```
