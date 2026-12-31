# VidSnap

Paste a social link, download the video. VidSnap is a small local web app
(Python standard library + [yt-dlp](https://github.com/yt-dlp/yt-dlp)) that
fetches videos from platforms such as TikTok and Instagram.

## Download (Windows)

Grab the ready-made `VidSnap.exe` (full build, ffmpeg bundled) from the
[latest release](https://github.com/minhquang170405-create/Vidsnap/releases/latest):
double-click it and the app opens in your browser — no Python needed.
The exe is unsigned, so Windows SmartScreen may warn on first run
(More info → Run anyway).

## Run from source

```bash
pip install -r requirements.txt
python app.py          # http://127.0.0.1:8000
python app.py 8123     # custom port
```

The server listens on `127.0.0.1` only. Set `VIDSNAP_PASSWORD` to require
HTTP Basic Auth on every route (username is ignored, only the password
matters) if you ever expose it beyond localhost. If `ffmpeg` is on your
PATH, VidSnap can merge separate video/audio streams for the best
quality; without it, it falls back to single-file formats.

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
