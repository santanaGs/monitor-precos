@echo off
REM Instala e configura o monitor de precos. Pode rodar de novo para atualizar ou reconfigurar.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" %*
pause
