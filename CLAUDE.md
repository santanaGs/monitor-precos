# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Price monitor for Brazilian online stores: for each product in `config.toml` it searches the stores, filters out wrong listings, keeps the price history in SQLite, and sends Telegram alerts. The user-facing text (README, config comments, Telegram messages, commit messages) is in Brazilian Portuguese, so keep that.

## Commands

Windows; always use the project venv (`.venv\Scripts\python`, or `.venv/Scripts/python` from Git Bash). Python 3.11+ (uses `tomllib`).

```
.venv\Scripts\python -m pytest                          # all tests
.venv\Scripts\python -m pytest tests/test_filters.py -k gta   # single test / subset
.venv\Scripts\python -m monitor.main --dry-run          # full run: no Telegram, no DB writes
.venv\Scripts\python -m monitor.main --teste-telegram   # send a test message
.venv\Scripts\python -m monitor.scrapers.kabum          # one store against every product: prints OK/skip per listing
run.bat                                                 # what the scheduled task runs
```

There is no linter or build step. Setup for end users is `instalar.bat` → `instalar.ps1`. It finds Python 3.11+ (or offers `winget`), creates the venv, installs requirements and Chromium, copies `config.example.toml`, and runs `monitor/configurar.py`. That script asks for the BotFather token and detects the chat_id from the user's `/start` through `getUpdates`, then calls `agendar.ps1`. `instalar.ps1 -SemAgendar` skips scheduling, which is useful for testing in a scratch copy. Both `.ps1` files must be saved as UTF-8 **with BOM**, or Windows PowerShell 5.1 garbles the accents.

`agendar.ps1` (run by `agendar.bat`) registers the Task Scheduler task **MonitorPrecos**. The task runs `.venv\Scripts\pythonw.exe -m monitor.main` every 30 min with the working directory set to the project, so no console window pops up. It is allowed on battery, uses StartWhenAvailable, and has a 20-min execution limit so a hung run can't block later ones (MultipleInstances is IgnoreNew). The Telegram command bot (`python -m monitor.bot`) is a separate, long-running process started at logon by the `MonitorPrecosBot.lnk` shortcut in the user's Startup folder. A logon scheduled task would need admin rights. A local socket on port 47831 makes sure only one copy runs. After changing bot code, run `agendar.bat`, which restarts the bot. The scripts kill only `pythonw` processes whose executable lives in this project folder. Secrets live in `.env` (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, optional `ML_CLIENT_ID`/`ML_CLIENT_SECRET`) and must never be committed. `precos.db` and `logs/` are local state and are not committed either. The same goes for `config.toml`: it is the user's own config and the bot edits it, so it is git-ignored. Only `config.example.toml` is versioned, and the tests load that file.

## Architecture

Flow (`monitor/main.py` → `executar`): for each `Produto`, for each store in `cfg.lojas`: run `get_scraper(loja)(produto.busca)`, then `filters.preco_valido`, then save to `Storage` and decide alerts. The daily summary is sent once a day after `hora_resumo`.

- **Two price types.** Scrapers return raw `Offer`s carrying both `preco_pix` (cash/PIX) and `preco_parcelado` (installment total *without interest*; `None` if the store has no interest-free installments). Each product picks one through `tipo_preco` (`"avista"` | `"parcelado"`). `coletar` then builds a copy with `dataclasses.replace(o, produto=..., preco=...)`. From that point on, `Offer.preco` is the price compared with the target and the one stored. Scrapers never set `preco`.
- **Coupons** (`cupons.py`): scrapers fill `Offer.cupom` (badge text) and, when the store shows the amount (Amazon only), `cupom_pct`/`cupom_valor`. User coupons are `[[cupons]]` in `config.toml` (`Cupom` dataclass, edited by `/cupom` through `config_edit.adicionar_cupom`/`remover_cupom`). `coletar` runs `cupons.aplicar` after the price filter: the single best discount (no stacking) lowers `Offer.preco` and sets `preco_sem_cupom`/`cupom_usado`, so targets, alerts and history all use the price with coupon. Kabum/Americanas badges have no amount and are only shown as a note.
- **Filter** (`filters.py`): titles are normalized (lowercase, accents removed), and terms must match as whole words (`"gta v"` does not match `"gta vi"`). Every entry in `obrigatorias` must match; an entry can be a list of alternatives (OR). Any entry in `proibidas` rejects the listing. The `preco_min`/`preco_max` range is the main defense against accessories.
- **Scrapers** (`monitor/scrapers/`, registered in `MODULOS` in `__init__.py`). Each exposes `buscar(termo) -> list[Offer]` and `if __name__ == "__main__": run_cli(buscar)`.
  - Kabum: plain httpx; parses the `__NEXT_DATA__` JSON (`catalogServer.data`). `price` is the installment price and `priceWithDiscount` the PIX price.
  - Amazon and Americanas: Playwright, through `base.baixar_com_navegador(url, esperar=<card selector>)`. One plain Chromium is shared by the whole process and closed by `atexit` or by `scrapers.fechar_recursos()`. The installment total is parsed from "Nx de R$ Y sem juros".
  - Carrefour: plain httpx; product cards are server-rendered (`[data-testid="search-product-card"]`). Its interest-free installments only apply to the store's own card, so `preco_parcelado` stays `None` (the parcelado price type means "any card").
  - Mercado Livre: official API only. The OAuth token is cached with `functools.cache`. Without credentials it raises `LojaDesativada`, which `main` skips silently. Any other scraper exception is logged and reported in the daily summary without stopping the other stores.
  - Each run's per-store outcome (listing count, errors, disabled) is saved by `coletar` to the `meta` table (`status_execucao`), and the bot's `/status` reads it from there.
  - Magazine Luiza, Casas Bahia, Pichau, Terabyte and Extra return HTTP 403 to automated access. Fast Shop was left out because its search results are sparse and its prices are ambiguous. They are deliberately excluded. Do not try to bypass bot protection (stealth flags, real-browser profiles, logged-in sessions); an attempt was already denied.
- **Storage** (`storage.py`): history is keyed by the product `nome`, so renaming a product in `config.toml` starts a fresh history. `_migrar` upgrades databases from the first, Switch-only version: it adds the `produto`/`preco_parcelado` columns and assigns old rows to `PRODUTO_LEGADO`. Anti-spam: an alert is not resent for the same URL and price within `horas_antispam`.
- **Messages** (`mensagens.py`): all Telegram text, in `parse_mode=HTML`. Telegram rejects the whole message if the HTML is malformed: use only `<b>`, `<i>` and `<a>`, and pass dynamic text through `esc()`/`link()`. `tests/test_mensagens.py` validates this. Alert reasons are the `Motivo` literal (`"alvo"` | `"minimo"`).
- **Config** (`config.py`): unknown keys in `config.toml` raise an error, so add new options as dataclass fields on `Config`/`Produto`.
- **Bot** (`bot.py`): long-polls `getUpdates` and answers only `TELEGRAM_CHAT_ID`. Handlers are pure functions `(args, db, config_path) -> str`, dispatched by `responder()` (this is what the tests call). User mistakes raise `ErroComando`, and the reply goes out as HTML. The bot changes `config.toml` only through `config_edit.py`: tomlkit preserves comments, the result is validated with `load_config` before the atomic replace, and the previous version is kept in `config.toml.bak`. `/add` is a multi-step conversation (`novo_produto.ConversaAdd`, a small state machine stored in `bot._conversa`; it expires after 15 min). It builds the filter automatically with `obrigatorias_de()` (each word of the name plus synonyms and Roman numerals), applies `PROIBIDAS_PADRAO`, and sets the price range to 0.5×–4× the target. It searches the stores live, through `buscar_em_todas`, so the user can review the matches and add excluded words before saving. Afterwards it calls `scrapers.fechar_recursos()` so the long-lived bot doesn't keep Chromium open. Handlers return `str` or `Resposta(texto, botoes, foto)`. `botoes` becomes a Telegram reply keyboard; `foto` is a PNG sent with `sendPhoto`, and `texto` becomes its caption. `/grafico` builds the chart as plain SVG in `grafico.py` (pure Python, testable) and uses Playwright's Chromium only to rasterize it, so there is no charting dependency. Store colors are fixed per store (`CORES_LOJA`) and were validated for colorblind readers on the light surface. Runtime state lives in the SQLite `meta` table (`pausado_ate`, `telegram_offset`, `ultimo_envio_precos`). `intervalo_precos` (minutes, 0 = alerts only, set with `/frequencia`) makes `main.executar` send the current lowest price per store every N minutes, with a 5-min slack (`FOLGA_INTERVALO`) because scheduled runs don't land exactly 30 min apart. `main.enviar_precos` stores what it sent (`ultimo_envio_precos_dados`, product → store → price) so the next send marks ⬇️/⬆️/🆕 per store; with `so_com_mudanca` it skips the send when nothing changed and leaves the timestamp alone, so the next run checks again. `main.executar` holds back every automatic message while paused, without marking alerts as sent, so alerts still go out after the pause.

## Tests

The tests use their own products from `tests/conftest.py` (`switch` and `gta` fixtures), not the user's `config.toml`, so editing the config should not break them. Scrapers have no network tests; check scraper changes with the per-store CLI above.

## Repo

GitHub: `santanaGs/monitor-precos` (public, MIT). The local folder is still named `monitor-switch-oled` because the scheduled task points to it.
