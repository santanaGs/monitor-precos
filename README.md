# Monitor de preços: Nintendo Switch OLED

Busca o Switch OLED nas lojas a cada 30 minutos, guarda o histórico em `precos.db` (SQLite) e manda alerta no Telegram quando:
- o preço **parcelado sem juros** fica **igual ou abaixo do `preco_alvo`** (R$ 1.600) do `config.toml`, ou
- aparece um **novo menor preço histórico**, pelo menos `queda_minima_pct`% abaixo do anterior.

Todos os preços comparados são o **total parcelado sem juros** (ex.: 12x de R$ 152,24 = R$ 1.826,88). O preço à vista/PIX aparece no alerta só como informação. Ofertas sem parcelamento sem juros são ignoradas.

Também manda um **resumo diário** com o menor preço de cada loja.

| Loja | Como coleta | Status |
|---|---|---|
| Kabum | JSON da página de busca | ✅ |
| Amazon.com.br | navegador headless (Playwright) | ✅ |
| Mercado Livre | API oficial (precisa de credenciais grátis) | opcional |
| Magazine Luiza / Casas Bahia | bloqueiam acesso automatizado (HTTP 403) | ❌ não incluídas |

## Instalação
Requisitos: Windows e [Python 3.11+](https://www.python.org/downloads/).
```
git clone https://github.com/santanaGs/monitor-switch-oled.git
cd monitor-switch-oled
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium
```
Funciona em Linux/macOS também: troque `run.bat` por `.venv/bin/python -m monitor.main` e o Agendador por `cron`.

## 1. Configurar o Telegram
1. No Telegram, abra **@BotFather**, mande `/newbot` e copie o token.
2. Mande qualquer mensagem para o seu bot novo.
3. Abra `https://api.telegram.org/bot<TOKEN>/getUpdates` no navegador e copie o número em `"chat":{"id": ...}`.
4. Copie `.env.example` para `.env` e preencha `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`.
5. Teste: `run.bat --teste-telegram`

## 2. Ajustar o `config.toml`
`preco_alvo`, `queda_minima_pct`, faixa de preço, palavras proibidas e lojas ativas.
Dá para monitorar outro produto trocando `busca` e as palavras em `[filtro]`.

## 3. Rodar
```
run.bat --dry-run    # mostra o que alertaria, sem enviar nem gravar
run.bat              # execução real
```
Para testar uma loja sozinha: `.venv\Scripts\python -m monitor.scrapers.kabum` (ou `amazon`, `mercadolivre`).

## 4. Agendar
Dê dois cliques em `agendar.bat`. Ele cria a tarefa **MonitorSwitchOLED** no Agendador de Tarefas, rodando a cada 30 minutos.
Para remover: `schtasks /delete /tn MonitorSwitchOLED /f`

O PC precisa estar ligado. Os logs ficam em `logs\monitor.log`.

## Mercado Livre (opcional)
Crie um app em https://developers.mercadolivre.com.br/devcenter e coloque `ML_CLIENT_ID` e `ML_CLIENT_SECRET` no `.env`.
Essa integração ainda não foi testada com credenciais reais.

## Quando uma loja quebra
Sites mudam de layout. Se o resumo diário mostrar "⚠️ loja: nenhum Switch OLED encontrado", rode o teste da loja e ajuste o arquivo em `monitor/scrapers/`.

## Testes
`.venv\Scripts\python -m pytest`

## Licença
[MIT](LICENSE). Use por sua conta e respeite os termos de uso de cada loja; mantenha um intervalo razoável entre as verificações.
