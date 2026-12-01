@echo off
REM Inicia o bot do Telegram em segundo plano (sem janela)
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m monitor.bot
