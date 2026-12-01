# Monitor de preços com alertas no Telegram

Monitore **qualquer produto** (ou vários ao mesmo tempo) nas lojas brasileiras e receba um alerta no Telegram quando o preço cair.

Para cada produto que você configurar, o monitor:
- pesquisa nas lojas a cada 30 minutos;
- descarta o que não é o produto certo (acessórios, outros modelos, usados etc.);
- guarda o histórico de preços em `precos.db` (SQLite);
- avisa no Telegram quando o preço fica **igual ou abaixo do seu preço alvo**, ou quando aparece um **novo menor preço histórico**.

Também manda um **resumo diário** com o menor preço de cada produto em cada loja.

O exemplo que vem no `config.toml` monitora um **Nintendo Switch OLED** e o **GTA 6 para PS5**. Troque pelos produtos que você quiser.

| Loja | Como coleta | Status |
|---|---|---|
| Kabum | JSON da página de busca | ✅ |
| Amazon.com.br | navegador headless (Playwright) | ✅ |
| Mercado Livre | API oficial (precisa de credenciais grátis) | opcional |
| Magazine Luiza / Casas Bahia | bloqueiam acesso automatizado (HTTP 403) | ❌ não incluídas |

## Instalação
Requisitos: Windows e [Python 3.11+](https://www.python.org/downloads/).
```
git clone https://github.com/santanaGs/monitor-precos.git
cd monitor-precos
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

## 2. Escolher os produtos (`config.toml`)
Cada produto é um bloco `[[produtos]]`. Para monitorar mais um, copie um bloco e ajuste. Exemplo:

```toml
[[produtos]]
nome = "GTA 6 (PS5, mídia física)"   # aparece nos alertas
busca = "gta 6 ps5"                   # o que é pesquisado nas lojas
preco_alvo = 300.00                   # alerta quando ficar igual ou abaixo disso
tipo_preco = "avista"                 # "avista" (PIX) ou "parcelado" (total parcelado sem juros)
preco_min = 150.00                    # faixa plausível: descarta acessórios e anúncios errados
preco_max = 1000.00
queda_minima_pct = 3.0                # também alerta num novo mínimo histórico que caia pelo menos 3%
obrigatorias = [
  ["gta 6", "gta vi", "grand theft auto vi"],  # lista interna = alternativas (basta UMA)
  ["ps5", "playstation 5"],                    # e TAMBÉM precisa ter uma destas
]
proibidas = ["gta 5", "ps4", "xbox", "digital", "bundle", "controle", "usado"]
```

Dicas para montar o filtro:
- **`obrigatorias`**: todas precisam aparecer no título do anúncio. Maiúsculas e acentos não importam, e a palavra precisa estar inteira ("gta v" não pega "gta vi").
- **`proibidas`**: se qualquer uma aparecer no título, o anúncio é descartado. Coloque outros modelos, acessórios, "usado", "recondicionado" etc.
- **`tipo_preco = "parcelado"`** compara o total parcelado sem juros (ex.: 12x de R$ 152,24 = R$ 1.826,88). Nesse caso, ofertas sem parcelamento sem juros são ignoradas.
- Para conferir o que o filtro aceita e descarta em cada loja, rode o teste da loja (veja abaixo). Ele mostra `OK` ou `skip` para cada anúncio.
- Depois de começar a usar, **não troque o `nome`** de um produto: é por ele que o histórico de preços é guardado.

Opções gerais (lojas ativas, intervalo do anti-spam, horário do resumo diário) ficam no topo do `config.toml`.

## 3. Rodar
```
run.bat --dry-run    # mostra o que alertaria, sem enviar nem gravar
run.bat              # execução real
```
Para testar uma loja sozinha com todos os produtos: `.venv\Scripts\python -m monitor.scrapers.kabum` (ou `amazon`, `mercadolivre`).

## 4. Agendar
Dê dois cliques em `agendar.bat`. Ele cria a tarefa **MonitorPrecos** no Agendador de Tarefas, rodando a cada 30 minutos.
Para remover: `schtasks /delete /tn MonitorPrecos /f`

O PC precisa estar ligado. Os logs ficam em `logs\monitor.log`.

## Mercado Livre (opcional)
Crie um app em https://developers.mercadolivre.com.br/devcenter e coloque `ML_CLIENT_ID` e `ML_CLIENT_SECRET` no `.env`.
Essa integração ainda não foi testada com credenciais reais.

## Quando uma loja quebra
Sites mudam de layout. Se o resumo diário mostrar "⚠️ loja: busca sem nenhum resultado", rode o teste da loja e ajuste o arquivo em `monitor/scrapers/`.

## Testes
`.venv\Scripts\python -m pytest`

## Licença
[MIT](LICENSE). Use por sua conta e respeite os termos de uso de cada loja; mantenha um intervalo razoável entre as verificações.
