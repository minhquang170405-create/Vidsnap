# Build VidSnap.exe (Windows, single file) with PyInstaller.
# Usage:  powershell -ExecutionPolicy Bypass -File build-exe.ps1 [-Full]
#   default : lite build, no bundled ffmpeg (no MP3 / HD merge unless the
#             user already has ffmpeg on PATH)
#   -Full   : bundle ffmpeg.exe from PATH (bigger file, full features)
param([switch]$Full)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
            [Environment]::GetEnvironmentVariable('Path', 'User')

python -m pip install --upgrade pyinstaller yt-dlp

$args = @(
  '--onefile', '--clean', '--noconfirm',
  '--name', 'VidSnap',
  '--add-data', 'static;static',
  '--collect-all', 'yt_dlp'
)
if ($Full) {
  $ffmpeg = (Get-Command ffmpeg -ErrorAction Stop).Source
  $args += @('--add-binary', "$ffmpeg;.")
  Write-Host "Bundling ffmpeg: $ffmpeg"
}
$args += 'app.py'

python -m PyInstaller @args
$exe = Join-Path $PSScriptRoot 'dist\VidSnap.exe'
$size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host "Done: $exe ($size MB)"
