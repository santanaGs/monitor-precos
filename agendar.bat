@echo off
REM 1) Tarefa agendada que roda o monitor a cada 30 minutos
schtasks /create /tn "MonitorPrecos" /tr "\"%~dp0run.bat\"" /sc minute /mo 30 /f
schtasks /query /tn "MonitorPrecos"

REM 2) Bot do Telegram (comandos /precos, /alvo...) iniciando junto com o Windows, pela pasta Inicializar
(
  echo @echo off
  echo call "%~dp0bot.bat"
) > "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\MonitorPrecosBot.cmd"
echo Bot configurado para iniciar com o Windows.

REM 3) Inicia o bot agora
call "%~dp0bot.bat"
echo Bot iniciado. Mande /ajuda para o seu bot no Telegram.
pause
