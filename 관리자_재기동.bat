@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 관리자를 바로 재기동합니다 (기존 관리자 종료 후 1개만 다시 시작).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\restart-manager.ps1"
echo.
echo 완료. 5초 뒤 창이 닫힙니다.
timeout /t 5 >nul
