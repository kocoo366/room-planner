@echo off
rem home PC: double-click (desktop shortcut) -> latest code first, then the room + furniture workers (start_workers.ps1).
git -C C:\dev\room-planner pull --ff-only
if errorlevel 1 echo git pull failed - starting with the code already here
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_workers.ps1"
