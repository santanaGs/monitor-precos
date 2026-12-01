@echo off
REM Agenda o monitor (a cada 30 min) e faz o bot do Telegram iniciar com o Windows.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0agendar.ps1"
pause
