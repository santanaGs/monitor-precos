@echo off
REM Cria a tarefa agendada que roda o monitor a cada 30 minutos
schtasks /create /tn "MonitorSwitchOLED" /tr "\"%~dp0run.bat\"" /sc minute /mo 30 /f
schtasks /query /tn "MonitorSwitchOLED"
pause
