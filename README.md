# Monitor de preços com alertas no Telegram

Monitore **qualquer produto** (ou vários ao mesmo tempo) nas lojas brasileiras e receba um alerta no Telegram quando o preço cair.

Para cada produto que você configurar, o monitor:
- pesquisa nas lojas a cada 30 minutos;
- descarta o que não é o produto certo (acessórios, outros modelos, usados etc.);
- guarda o histórico de preços em `precos.db` (SQLite);
- avisa no Telegram quando o preço fica **igual ou abaixo do seu preço alvo**, ou quando aparece um **novo menor preço histórico**.

Também manda um **resumo diário** com o menor preço de cada produto em cada loja. Se quiser receber esses menores preços com mais frequência (a cada 30 min, 2h, 6h...), mesmo sem mudança, use `/frequencia` no Telegram (ou `intervalo_precos` no `config.toml`).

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

## Instalação (Windows)
1. Baixe o projeto: botão verde **Code → Download ZIP** aqui no GitHub, e extraia numa pasta (ou `git clone`).
2. Dê dois cliques em **`instalar.bat`**.

O instalador:
- confere o Python 3.11+ (se faltar, oferece instalar pelo `winget`);
- instala as dependências e o navegador usado em algumas lojas;
- cria o `config.toml` a partir do exemplo;
- configura o Telegram: você cola o token do **@BotFather**, manda `/start` para o seu bot, e o chat é **descoberto sozinho**;
- agenda o monitor a cada 30 minutos e deixa o bot iniciando com o Windows. Os dois rodam em segundo plano, sem janela.

Pode rodar o `instalar.bat` de novo a qualquer momento, para atualizar as dependências ou trocar o bot do Telegram.

<details><summary>Instalação manual / Linux / macOS</summary>

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium
copy config.example.toml config.toml
.venv\Scripts\python -m monitor.configurar
```
Depois rode `agendar.bat`. No Linux/macOS, use `.venv/bin/python` e agende `python -m monitor.main` no `cron` (a cada 30 min) e `python -m monitor.bot` para rodar sempre.
</details>

## 1. Escolher os produtos
O jeito mais fácil é pelo Telegram: mande **`/add`** para o seu bot (veja a seção de comandos).

Ou edite o `config.toml`. Ele é a sua configuração: fica fora do git (como o `.env`), e o bot do Telegram também o altera. O `config.example.toml` é só o modelo. Cada produto é um bloco `[[produtos]]`. Para monitorar mais um, copie um bloco e ajuste. Exemplo:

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

## 2. Como roda
- **Monitor:** tarefa **MonitorPrecos** do Agendador de Tarefas, a cada 30 minutos, também na bateria. Se o PC estava desligado no horário, a verificação roda quando ele ligar.
- **Bot do Telegram:** atalho `MonitorPrecosBot` na pasta *Inicializar*, que abre o bot junto com o Windows.
- O PC precisa estar ligado (pode estar com a tela bloqueada). Os logs ficam em `logs\`.
- `agendar.bat` refaz o agendamento e reinicia o bot. Para desinstalar: `schtasks /delete /tn MonitorPrecos /f` e apague o atalho da pasta *Inicializar* (`Win+R` → `shell:startup`).

Para rodar na mão:
```
run.bat --dry-run    # mostra o que alertaria, sem enviar nem gravar
run.bat              # execução real
```
Para testar uma loja sozinha com todos os produtos: `.venv\Scripts\python -m monitor.scrapers.kabum` (ou `amazon`, `carrefour`, `americanas`, `mercadolivre`).

## 3. Comandos pelo Telegram

| Comando | O que faz |
|---|---|
| `/precos` | melhor preço atual de cada produto, por loja |
| `/status` | quando foi a última verificação e como está cada loja (avisa se o monitor parou) |
| `/proximo` | horário da próxima verificação e do próximo resumo diário (também `/quando`) |
| `/frequencia 2h` | de quanto em quanto tempo receber os menores preços (`30m`, `2h`, `6h`, `1d`, ou `alertas` para só os alertas). `/frequencia mudou` manda só quando algum preço mudou; `/frequencia sempre`, mesmo sem mudança. Cada loja vem com ⬇️ caiu, ⬆️ subiu ou 🆕 nova. Sem valor: mostra botões |
| `/cupom kabum 10% PROMO10` | cadastra um cupom (opcional: `até 15/12`, `min 500`). `/cupom` lista, `/cupom remover PROMO10` apaga. Veja *Cupons* abaixo |
| `/grafico gta 7` | gráfico do histórico de preços por loja, com o alvo marcado (dias opcional, padrão 30) |
| `/add` | adiciona um produto novo, passo a passo (veja abaixo) |
| `/alvo gta 280` | muda o preço alvo (sem valor: mostra os alvos atuais) |
| `/remover gta` | para de monitorar o produto (o histórico continua salvo) |
| `/pausar 12h` | silencia os alertas (`30m`, `12h`, `2d`; padrão 24h) |
| `/retomar` | volta a enviar os alertas |
| `/ajuda` | lista os comandos |

**`/add` passo a passo.** O bot pergunta o nome (como você pesquisaria na loja, ex.: `gta 6 xbox`), o preço alvo e se o alvo vale para o preço à vista ou para o parcelado. Depois **pesquisa nas lojas na hora** e mostra os anúncios que passaram no filtro automático. Se aparecer anúncio errado, mande palavras para excluir (ex.: `suporte, digital`) e veja a lista de novo. Toque em **Salvar** quando estiver bom.
O filtro automático exige todas as palavras do nome, já com variações comuns (`6` ↔ `vi`, `ps5` ↔ `playstation 5`, `gta` ↔ `grand theft auto`). Ele exclui usados e recondicionados e aceita preços de 50% a 400% do alvo. Para ajustes finos, edite o bloco do produto no `config.toml`. `/cancelar` desiste no meio.

**Botões nas mensagens.** Os alertas vêm com `🛒 Ver oferta`, `📈 Gráfico` e `⏸️ Pausar 24h`. A mensagem de preços, o resumo diário e o `/precos` trazem um botão por produto, que abre a oferta mais barata.

Para o produto, basta um pedaço do nome. O bot só obedece ao chat do `TELEGRAM_CHAT_ID`. Quando ele muda o `config.toml`, os comentários são preservados e o arquivo anterior fica salvo em `config.toml.bak`. As mudanças valem a partir da próxima verificação. O log do bot fica em `logs\bot.log`.

## Cupons
- **Automáticos:** quando a Amazon mostra um cupom no anúncio ("Cupom de 15% de desconto", "Cupom de R$ 10,00 off"), o preço já é calculado com ele. Kabum e Americanas mostram só o selo (ex.: "CUPOM ESQUENTA", "cupom BLACK"), sem o valor: ele aparece na mensagem como aviso, sem mudar o preço.
- **Seus cupons:** `/cupom kabum 10% PROMO10` faz os preços da Kabum serem calculados com 10% de desconto, e o código aparece na mensagem para você usar na compra.
- Cupons não se acumulam: vale o que der mais desconto. O alvo é comparado com o preço **já com cupom**, e a mensagem mostra também o preço sem cupom.
- O `/grafico` e o "menor já visto" usam o preço da loja, **sem cupom**: assim um cupom novo não parece uma queda de preço.
- O monitor não consegue confirmar as regras de um cupom (primeira compra, categorias, limite de uso). Confira na loja antes de comprar.

## Mercado Livre (opcional)
Crie um app em https://developers.mercadolivre.com.br/devcenter e coloque `ML_CLIENT_ID` e `ML_CLIENT_SECRET` no `.env`.
Essa integração ainda não foi testada com credenciais reais.

## Quando uma loja quebra
Sites mudam de layout. Se o resumo diário mostrar "⚠️ loja: busca sem nenhum resultado", rode o teste da loja e ajuste o arquivo em `monitor/scrapers/`.

## Testes
`.venv\Scripts\python -m pytest`

## Licença
[MIT](LICENSE). Use por sua conta e respeite os termos de uso de cada loja; mantenha um intervalo razoável entre as verificações.
