# Instalador do monitor de preços: prepara tudo e deixa rodando sozinho.
# Uso: dois cliques em instalar.bat. Pode rodar de novo a qualquer momento (para atualizar ou reconfigurar).
param([switch]$SemAgendar)  # -SemAgendar: só instala (útil para testar)

$ErrorActionPreference = 'Stop'
$pasta = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $pasta

function Passo($n, $texto) { Write-Host "`n[$n/5] $texto" -ForegroundColor Cyan }
function Falhar($texto) { Write-Host "`n[ERRO] $texto" -ForegroundColor Red; exit 1 }

Write-Host '============================================================'
Write-Host '  Monitor de preços: instalação'
Write-Host '============================================================'

# 1) Python 3.11 ou mais novo
Passo 1 'Procurando o Python...'
$python = $null
foreach ($candidato in @(@('py', '-3'), ,@('python'))) {   # a vírgula mantém @('python') como lista
    try {
        $versao = & $candidato[0] $candidato[1..9] -c 'import sys; print(*sys.version_info[:2], sep=chr(46))' 2>$null
        if ($LASTEXITCODE -eq 0 -and [version]$versao -ge [version]'3.11') { $python = $candidato; break }
    } catch { }
}
if (-not $python) {
    Write-Host 'Python 3.11+ não encontrado.'
    $resp = Read-Host 'Instalar o Python agora pelo winget (instalador oficial do Windows)? (S/n)'
    if ($resp -ne 'n') {
        winget install --id Python.Python.3.13 -e --accept-package-agreements --accept-source-agreements
        Falhar 'Python instalado. Feche esta janela e abra o instalar.bat de novo.'
    }
    Falhar 'Instale o Python em https://www.python.org/downloads/ (marque "Add python.exe to PATH") e rode de novo.'
}
Write-Host "    Usando Python $versao"

# 2) Ambiente isolado + dependências
Passo 2 'Instalando as dependências (pode levar alguns minutos)...'
$venvPython = Join-Path $pasta '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) { & $python[0] $python[1..9] -m venv .venv; if ($LASTEXITCODE) { Falhar 'Não consegui criar o ambiente .venv' } }
& $venvPython -m pip install --quiet --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE) { Falhar 'Falha ao instalar as dependências (veja a mensagem acima).' }

# 3) Navegador usado pela Amazon, Americanas e pelo /grafico
Passo 3 'Baixando o navegador (Chromium) usado em algumas lojas...'
& $venvPython -m playwright install chromium
if ($LASTEXITCODE) { Falhar 'Falha ao baixar o Chromium.' }

# 4) Configuração: produtos e Telegram
Passo 4 'Configurando...'
if (-not (Test-Path 'config.toml')) {
    Copy-Item 'config.example.toml' 'config.toml'
    Write-Host '    config.toml criado a partir do exemplo (depois troque os produtos pelos seus, ou use /add no Telegram).'
}
# o bot em execução "segura" as mensagens do Telegram; fecha durante a configuração
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*monitor.bot*' -and $_.ExecutablePath -like "$pasta\*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
& $venvPython -m monitor.configurar
if ($LASTEXITCODE) { Falhar 'A configuração do Telegram não terminou.' }

# 5) Agendamento + bot
if ($SemAgendar) { Write-Host "`n(-SemAgendar: pulei o agendamento)"; exit 0 }
Passo 5 'Deixando tudo rodando sozinho...'
& (Join-Path $pasta 'agendar.ps1')

Write-Host "`n============================================================" -ForegroundColor Green
Write-Host '  Instalação concluída!' -ForegroundColor Green
Write-Host '  - O monitor verifica os preços a cada 30 minutos.'
Write-Host '  - No Telegram: /add para adicionar produtos, /precos, /status, /ajuda.'
Write-Host '  - O PC precisa estar ligado (pode estar com a tela bloqueada).'
Write-Host '============================================================' -ForegroundColor Green
