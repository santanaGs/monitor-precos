# Monitor de preços com alertas no Telegram

Monitore **qualquer produto** (ou vários ao mesmo tempo) nas lojas brasileiras e receba um alerta no Telegram quando o preço cair.

Para cada produto que você configurar, o monitor:
- pesquisa nas lojas a cada 30 minutos;
- descarta o que não é o produto certo (acessórios, outros modelos, usados etc.);
- guarda o histórico de preços em `precos.db` (SQLite);
- avisa no Telegram quando o preço fica **igual ou abaixo do seu preço alvo**, ou quando aparece um **novo menor preço histórico**.

Também manda um **resumo diário** com o menor preço de cada produto em cada loja.

O exemplo (`config.example.toml`) monitora um **Nintendo Switch OLED** e o **GTA 6 para PS5**. Troque pelos produtos que você quiser, no arquivo ou pelo Telegram (`/add`).

| Loja | Como coleta | Status |
|---|---|---|
| Kabum | JSON da página de busca | ✅ |
| Amazon.com.br | navegador headless (Playwright) | ✅ |
| Carrefour | HTML da página de busca | ✅ só preço à vista/PIX (o parcelamento sem juros dele vale só no cartão da loja) |
| Americanas | navegador headless (Playwright) | ✅ |
| Mercado Livre | API oficial (precisa de credenciais grátis) | opcional |
| Magazine Luiza, Casas Bahia, Pichau, Terabyte, Extra | bloqueiam acesso automatizado (HTTP 403) | ❌ não incluídas |
| Fast Shop | poucos resultados e preços ambíguos na busca | ❌ não incluída |

## Instalação
Requisitos: Windows e [Python 3.11+](https://www.python.org/downloads/).
```
git clone https://github.com/santanaGs/monitor-precos.git
cd monitor-precos
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium
copy config.example.toml config.toml
```
Funciona em Linux/macOS também: troque `run.bat` por `.venv/bin/python -m monitor.main` e o Agendador por `cron`.

## 1. Configurar o Telegram
1. No Telegram, abra **@BotFather**, mande `/newbot` e copie o token.
2. Mande qualquer mensagem para o seu bot novo.
3. Abra `https://api.telegram.org/bot<TOKEN>/getUpdates` no navegador e copie o número em `"chat":{"id": ...}`.
4. Copie `.env.example` para `.env` e preencha `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`.
5. Teste: `run.bat --teste-telegram`

## 2. Escolher os produtos (`config.toml`)
O `config.toml` é a sua configuração: fica fora do git (como o `.env`), e o bot do Telegram também o altera. O `config.example.toml` é só o modelo.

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
Para remover: `schtasks /delete /tn MonitorPrecos /f` e apague `MonitorPrecosBot.cmd` da pasta *Inicializar* (`Win+R` → `shell:startup`).

O PC precisa estar ligado. Os logs ficam em `logs\monitor.log`.

## 5. Comandos pelo Telegram
O `agendar.bat` também liga um bot que responde na hora, rodando em segundo plano e iniciando junto com o Windows (pela pasta *Inicializar*). Para iniciar manualmente: `bot.bat`.

| Comando | O que faz |
|---|---|
| `/precos` | melhor preço atual de cada produto, por loja |
| `/status` | quando foi a última verificação e como está cada loja (avisa se o monitor parou) |
| `/grafico gta 7` | gráfico do histórico de preços por loja, com o alvo marcado (dias opcional, padrão 30) |
| `/add` | adiciona um produto novo, passo a passo (veja abaixo) |
| `/alvo gta 280` | muda o preço alvo (sem valor: mostra os alvos atuais) |
| `/remover gta` | para de monitorar o produto (o histórico continua salvo) |
| `/pausar 12h` | silencia os alertas (`30m`, `12h`, `2d`; padrão 24h) |
| `/retomar` | volta a enviar os alertas |
| `/ajuda` | lista os comandos |

**`/add` passo a passo.** O bot pergunta o nome (como você pesquisaria na loja, ex.: `gta 6 xbox`), o preço alvo e se o alvo vale para o preço à vista ou para o parcelado. Depois **pesquisa nas lojas na hora** e mostra os anúncios que passaram no filtro automático. Se aparecer anúncio errado, mande palavras para excluir (ex.: `suporte, digital`) e veja a lista de novo. Toque em **Salvar** quando estiver bom.
O filtro automático exige todas as palavras do nome, já com variações comuns (`6` ↔ `vi`, `ps5` ↔ `playstation 5`, `gta` ↔ `grand theft auto`). Ele exclui usados e recondicionados e aceita preços de 50% a 400% do alvo. Para ajustes finos, edite o bloco do produto no `config.toml`. `/cancelar` desiste no meio.

Para o produto, basta um pedaço do nome. O bot só obedece ao chat do `TELEGRAM_CHAT_ID`. Quando ele muda o `config.toml`, os comentários são preservados e o arquivo anterior fica salvo em `config.toml.bak`. As mudanças valem a partir da próxima verificação. O log do bot fica em `logs\bot.log`.

## Mercado Livre (opcional)
Crie um app em https://developers.mercadolivre.com.br/devcenter e coloque `ML_CLIENT_ID` e `ML_CLIENT_SECRET` no `.env`.
Essa integração ainda não foi testada com credenciais reais.

## Quando uma loja quebra
Sites mudam de layout. Se o resumo diário mostrar "⚠️ loja: busca sem nenhum resultado", rode o teste da loja e ajuste o arquivo em `monitor/scrapers/`.

## Testes
`.venv\Scripts\python -m pytest`

## Licença
[MIT](LICENSE). Use por sua conta e respeite os termos de uso de cada loja; mantenha um intervalo razoável entre as verificações.
