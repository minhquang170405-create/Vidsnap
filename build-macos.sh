#!/usr/bin/env bash
# Build VidSnap for macOS (single file) with PyInstaller, ffmpeg bundled.
set -euo pipefail
cd "$(dirname "$0")"
python3 -m pip install --upgrade pyinstaller yt-dlp imageio-ffmpeg
FFMPEG="$(python3 -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')"
cp "$FFMPEG" ./ffmpeg-bin
chmod +x ./ffmpeg-bin
python3 -m PyInstaller --onefile --windowed --clean --noconfirm \
  --name VidSnap \
  --add-data "static:static" \
  --add-binary "ffmpeg-bin:ffmpeg" \
  --collect-all yt_dlp \
  app.py
rm -f ./ffmpeg-bin
ls -lh dist/VidSnap
