# Video reconstruction tools for the home laptop (P1, branch recon). Safe to run again (skips what is there).
#   powershell -ExecutionPolicy Bypass -File C:\dev\room-planner\worker\setup_recon.ps1
# Puts into C:\dev\_ext (outside the repo):
#   COLMAP 4.2.1 CUDA build (BSD-3)  -> C:\dev\_ext\colmap\bin\colmap.exe
#   FFmpeg 9.1 LGPL shared build     -> C:\dev\_ext\ffmpeg\bin\ffmpeg.exe
# Needs the room worker setup first (worker\setup_local.ps1: Python venv in C:\dev\room-planner\.venv).
$ErrorActionPreference = 'Stop'
$Ext = 'C:\dev\_ext'
$Tools = @(
    @{ Name = 'colmap'; Exe = 'bin\colmap.exe'; Url = 'https://github.com/colmap/colmap/releases/download/4.2.1/colmap-x64-windows-cuda.zip' },
    @{ Name = 'ffmpeg'; Exe = 'bin\ffmpeg.exe'; Url = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-n9.1-latest-win64-lgpl-shared-9.1.zip' }
)
New-Item -ItemType Directory -Force $Ext | Out-Null
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with the progress bar

foreach ($t in $Tools) {
    $dest = Join-Path $Ext $t.Name
    if (Test-Path (Join-Path $dest $t.Exe)) { Write-Host "$($t.Name): already there"; continue }
    Write-Host "$($t.Name): downloading $($t.Url) ..."
    $zip = Join-Path $env:TEMP "$($t.Name)_dl.zip"
    $tmp = Join-Path $env:TEMP "$($t.Name)_dl"
    Invoke-WebRequest -Uri $t.Url -OutFile $zip
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    Expand-Archive -Path $zip -DestinationPath $tmp
    # the zip holds one top folder (or the files directly): find the folder that has the exe
    $exe = Get-ChildItem -Path $tmp -Recurse -Filter (Split-Path $t.Exe -Leaf) | Select-Object -First 1
    if (-not $exe) { throw "$($t.Name): $($t.Exe) not found in the zip" }
    $top = $exe.Directory.Parent.FullName
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    Move-Item -Path $top -Destination $dest
    Remove-Item -Force $zip; Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    Write-Host "$($t.Name): installed in $dest"
}

Write-Host ''
& "$Ext\colmap\bin\colmap.exe" help | Select-Object -First 1
& "$Ext\ffmpeg\bin\ffmpeg.exe" -hide_banner -version | Select-Object -First 1
Write-Host ''
Write-Host 'COLMAP line should NOT say "without GPU support". Run (one line, paths of your files):' -ForegroundColor Cyan
Write-Host '  $env:RECON_ENABLED="1"; C:\dev\room-planner\.venv\Scripts\python.exe C:\dev\room-planner\scripts\recon_360_video.py --tag ceo --video <video.mp4> --spots <photo1.jpg> <photo2.jpg> <photo3.jpg>'
