@echo off
rem home PC: double-click (desktop shortcut) -> starts the room + furniture workers. See start_workers.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_workers.ps1"
