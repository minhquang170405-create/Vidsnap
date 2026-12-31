# Build VidSnap.exe (Windows, single file) with PyInstaller.
# Usage:  powershell -ExecutionPolicy Bypass -File build-exe.ps1 [-Full]
#   default : lite build, no bundled ffmpeg (no MP3 / HD merge unless the
#             user already has ffmpeg on PATH)
#   -Full   : bundle ffmpeg.exe from PATH (bigger file, full features)
param([switch]$Full)

Set-Location $PSScriptRoot
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
            [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + $env:Path

python -m pip install --upgrade pyinstaller yt-dlp
if ($LASTEXITCODE -ne 0) { throw "pip install failed ($LASTEXITCODE)" }

$piArgs = @(
  '--onefile', '--windowed', '--clean', '--noconfirm',
  '--name', 'VidSnap',
  '--add-data', 'static;static',
  '--collect-all', 'yt_dlp'
)
if ($Full) {
  $ffmpeg = (Get-Command ffmpeg -ErrorAction Stop).Source
  $piArgs += @('--add-binary', "$ffmpeg;.")
  Write-Host "Bundling ffmpeg: $ffmpeg"
}
$piArgs += 'app.py'

Write-Host "PyInstaller args: $($piArgs -join ' ')"
python -m PyInstaller @piArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }

$exe = Join-Path $PSScriptRoot 'dist\VidSnap.exe'
$size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host "Done: $exe ($size MB)"
