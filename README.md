# VidSnap

Paste a social link, preview the video right in the page, then download it.
VidSnap is a small local web app (Python standard library +
[yt-dlp](https://github.com/yt-dlp/yt-dlp)) for TikTok, Instagram, Douyin,
Xiaohongshu, YouTube, Pinterest, Facebook and more.

## Features

- **Paste and preview**: paste a link anywhere on the page and the video
  opens in an in-page player with a seek bar — no extra clicks needed.
- **Download your way**, grouped in the page:
  - Video: 4K / 2K / HD 1080p / 720p (whatever the source offers) or MOV
  - Audio: MP3 192kbps or 320kbps
  - Image: the video thumbnail
- **No watermark** where the platform serves a clean stream (TikTok,
  Douyin and Xiaohongshu included, via built-in fallbacks).
- **Update notice**: the app checks GitHub Releases and shows a banner
  when a newer version is out.
- **Local only**: the server listens on `127.0.0.1`; nothing is uploaded
  anywhere.

## Download

Grab the ready-made build for your system from the
[latest release](https://github.com/minhquang170405-create/Vidsnap/releases/latest)
(ffmpeg bundled, no Python needed):

| System | Download |
|---|---|
| Windows | [VidSnap.exe](https://github.com/minhquang170405-create/Vidsnap/releases/latest/download/VidSnap.exe) |
| macOS Apple Silicon (M1/M2/M3/M4) | [VidSnap-macos-arm64.zip](https://github.com/minhquang170405-create/Vidsnap/releases/latest/download/VidSnap-macos-arm64.zip) |
| macOS Intel | [VidSnap-macos-intel.zip](https://github.com/minhquang170405-create/Vidsnap/releases/latest/download/VidSnap-macos-intel.zip) |

Run the file and the app opens in your browser. Builds are unsigned, so
the first run needs one extra click:

- **Windows**: SmartScreen → More info → Run anyway.
- **macOS**: unzip, then right-click the `VidSnap-macos-*` file → Open →
  Open again. If macOS still blocks it, allow it under
  System Settings → Privacy & Security → Open Anyway.

## Run from source

```bash
pip install -r requirements.txt
python app.py          # http://127.0.0.1:8000
python app.py 8123     # custom port
```

The server listens on `127.0.0.1` only. If `ffmpeg` is on your PATH,
VidSnap can merge separate video/audio streams for the best quality and
for previews on platforms that split them (e.g. Instagram, TikTok);
without it, it falls back to single-file formats.

## Build

Windows `.exe`:

```powershell
powershell -ExecutionPolicy Bypass -File build-exe.ps1        # lite
powershell -ExecutionPolicy Bypass -File build-exe.ps1 -Full  # + ffmpeg
```

macOS binary (ffmpeg bundled via imageio-ffmpeg):

```bash
bash build-macos.sh
```

yt-dlp goes stale as platforms change, so rebuild periodically. Pushing
a `v*` tag builds the Windows exe and both macOS binaries on GitHub
Actions and attaches them to the release. Bump `VERSION` in `app.py`
to match the tag before publishing, or the update banner will misfire.

## Test

```bash
python -m unittest test_app.py
```
