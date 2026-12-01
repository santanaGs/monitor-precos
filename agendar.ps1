# Agenda o monitor (a cada 30 min) e faz o bot do Telegram iniciar junto com o Windows.
# Os dois rodam com pythonw: sem janela piscando na tela.
# Uso: agendar.bat (ou: powershell -ExecutionPolicy Bypass -File agendar.ps1)

$ErrorActionPreference = 'Stop'
$pasta = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw = Join-Path $pasta '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) {
    throw "Ambiente Python nao encontrado em $pythonw. Rode o instalar.bat primeiro."
}

# 1) Monitor: a cada 30 minutos, tambem na bateria. Se o PC estava desligado no horario, roda quando ligar.
#    Uma verificacao travada e encerrada em 20 min, para nao bloquear as proximas.
$acao = New-ScheduledTaskAction -Execute $pythonw -Argument '-m monitor.main' -WorkingDirectory $pasta
$gatilho = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 30)
$opcoes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'MonitorPrecos' -Action $acao -Trigger $gatilho -Settings $opcoes -Force | Out-Null
Write-Host 'OK  Monitor agendado a cada 30 minutos (tarefa MonitorPrecos).'

# 2) Bot: atalho na pasta Inicializar (nao precisa de administrador).
$inicializar = [Environment]::GetFolderPath('Startup')
$antigo = Join-Path $inicializar 'MonitorPrecosBot.cmd'   # versao anterior, que abria uma janela
if (Test-Path $antigo) { Remove-Item $antigo }
$atalho = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $inicializar 'MonitorPrecosBot.lnk'))
$atalho.TargetPath = $pythonw
$atalho.Arguments = '-m monitor.bot'
$atalho.WorkingDirectory = $pasta
$atalho.Description = 'Bot do Telegram do monitor de precos'
$atalho.Save()
Write-Host 'OK  Bot configurado para iniciar junto com o Windows.'

# 3) Reinicia o bot agora (se ja estava rodando, a versao antiga e fechada antes)
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*monitor.bot*' -and $_.ExecutablePath -like "$pasta\*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1
Start-Process -FilePath $pythonw -ArgumentList '-m monitor.bot' -WorkingDirectory $pasta
Write-Host 'OK  Bot iniciado. Mande /ajuda para o seu bot no Telegram.'
