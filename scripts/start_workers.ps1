# 집 PC: 방 작업자(Windows) + 가구 작업자(WSL Ubuntu) + Syncthing + 영상 작업자를 한 번에 켭니다. (12/24, 12/25)
# 바탕화면 [작업자 켜기] 아이콘 -> scripts\start_workers.bat -> 이 파일.
# 1) 최신 코드 받기(git pull)  2) 이미 켜진 작업자는 건너뜀(두 번 켜지면 같은 작업을 둘이 가져감)
# 3) 각 작업자를 제목 붙은 창으로 켬. 끄기: 그 창에서 Ctrl+C 또는 창 닫기.
$ErrorActionPreference = 'Continue'
$repo = 'C:\dev\room-planner'
Set-Location $repo

Write-Host '[1/5] 최신 코드: start_workers.bat이 이 파일을 열기 전에 받았습니다 (git pull).'
Write-Host ('  브랜치: ' + (git -C $repo branch --show-current))

Write-Host '[2/5] 방 작업자...'
$room = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
  Where-Object { $_.CommandLine -like '*local_worker.py*' }
if ($room) {
  Write-Host '  이미 켜져 있어 건너뜁니다.'
} else {
  $cmd = "`$Host.UI.RawUI.WindowTitle = '방 작업자 (집 PC)'; Set-Location '$repo'; & '$repo\.venv\Scripts\python.exe' worker\local_worker.py"
  Start-Process powershell -ArgumentList '-NoExit', '-Command', $cmd
  Write-Host '  켰습니다 (새 창).'
}

Write-Host '[3/5] 가구 작업자 (WSL Ubuntu)...'
# WSL 기본 배포판이 Ubuntu가 아닐 수 있음(Docker Desktop을 쓰면 docker-desktop이 기본) -> Ubuntu를 직접 지정
$distro = (wsl.exe -l -q) | ForEach-Object { ($_ -replace "`0", '').Trim() } | Where-Object { $_ -like 'Ubuntu*' } | Select-Object -First 1
if (-not $distro) {
  Write-Host '  WSL에서 Ubuntu를 찾지 못했습니다 (wsl -l -q). 가구 작업자는 건너뜁니다.' -ForegroundColor Yellow
} else {
  Write-Host "  배포판: $distro"
  wsl.exe -d $distro -e pgrep -f furniture_worker.py *> $null
  if ($LASTEXITCODE -eq 0) {
    Write-Host '  이미 켜져 있어 건너뜁니다.'
  } else {
    # 끝의 exec bash: 작업자가 멈추거나 오류가 나도 창이 남아 메시지를 볼 수 있음
    # one argument string, no double quotes inside the bash command (Start-Process splits on them)
    $wslCmd = 'cd ~/room-planner && git pull --ff-only; ~/rp-venv/bin/python worker/furniture_worker.py; echo; echo 가구 작업자가 멈췄습니다 - 위 메시지를 확인하세요; exec bash'
    Start-Process wsl.exe -ArgumentList ('-d ' + $distro + ' -e bash -lc "' + $wslCmd + '"')
    Write-Host '  켰습니다 (새 창).'
  }
}

Write-Host '[4/5] Syncthing (사무실 PC에서 영상 받기)...'
if (Get-Process syncthing -ErrorAction SilentlyContinue) {
  Write-Host '  이미 켜져 있어 건너뜁니다.'
} elseif (Get-Command syncthing -ErrorAction SilentlyContinue) {
  Start-Process syncthing -ArgumentList '--no-browser' -WindowStyle Minimized
  Write-Host '  켰습니다 (작게 접힌 창). 설정 화면: http://127.0.0.1:8384'
} else {
  Write-Host '  Syncthing이 설치되어 있지 않습니다 (worker/README 영상 받기). 영상 작업은 건너뜁니다.' -ForegroundColor Yellow
}

Write-Host '[5/5] 영상 작업자...'
$video = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
  Where-Object { $_.CommandLine -like '*video_worker.py*' }
if ($video) {
  Write-Host '  이미 켜져 있어 건너뜁니다.'
} elseif (-not (Test-Path 'C:\dev\rp-video')) {
  Write-Host '  공유 폴더 C:\dev\rp-video 가 없어 건너뜁니다 (Syncthing 폴더 "360 영상").' -ForegroundColor Yellow
} else {
  $cmd = "`$Host.UI.RawUI.WindowTitle = '영상 작업자 (집 PC)'; Set-Location '$repo'; & '$repo\.venv\Scripts\python.exe' worker\video_worker.py"
  Start-Process powershell -ArgumentList '-NoExit', '-Command', $cmd
  Write-Host '  켰습니다 (새 창).'
}

Write-Host ''
Write-Host '완료. 웹 위쪽 [집 PC] 메뉴에서 작업자 상태를 확인할 수 있습니다 (약 30초 뒤 표시).'
Write-Host '이 창은 10초 뒤 닫힙니다.'
Start-Sleep -Seconds 10
