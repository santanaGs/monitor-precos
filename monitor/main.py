"""Roda todas as lojas, filtra, salva no SQLite e manda alertas no Telegram.

Uso:
    python -m monitor.main              # execução normal
    python -m monitor.main --dry-run    # mostra o que alertaria, sem enviar nada
    python -m monitor.main --teste-telegram
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime, timedelta
from logging.handlers import RotatingFileHandler

from .config import ROOT, Config, load_config
from .filters import filter_offers
from .models import Offer
from .notifier import esc, fmt_brl, send_telegram
from .scrapers import get_scraper
from .storage import Storage

log = logging.getLogger("monitor")
MAX_ALERTAS_POR_EXECUCAO = 5


def setup_logging() -> None:
    (ROOT / "logs").mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    arquivo = RotatingFileHandler(ROOT / "logs" / "monitor.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    arquivo.setFormatter(fmt)
    tela = logging.StreamHandler(sys.stdout)
    tela.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[arquivo, tela])
    logging.getLogger("httpx").setLevel(logging.WARNING)


def coletar(cfg: Config) -> tuple[list[Offer], list[str]]:
    ofertas: list[Offer] = []
    problemas: list[str] = []
    for nome in cfg.lojas:
        try:
            brutas = get_scraper(nome)(cfg.busca)
        except Exception as e:  # uma loja com problema não derruba as outras
            log.exception("Falha na loja %s", nome)
            problemas.append(f"{nome}: {type(e).__name__}")
            continue
        validas = filter_offers(brutas, cfg)
        log.info("%s: %d resultados, %d Switch OLED válidos", nome, len(brutas), len(validas))
        if not validas and nome != "mercadolivre":
            problemas.append(f"{nome}: nenhum Switch OLED encontrado (layout mudou?)")
        ofertas.extend(validas)
    return ofertas, problemas


def mensagem_alerta(o: Offer, motivo: str, menor_anterior: float | None) -> str:
    linhas = [
        f"🎮 <b>{esc(motivo)}</b>",
        f"<b>{fmt_brl(o.preco)}</b> em {o.parcelas}x de {fmt_brl(o.valor_parcela)} sem juros na {esc(o.loja)}",
    ]
    if o.preco_pix and o.preco_pix < o.preco - 0.01:
        linhas.append(f"À vista/PIX: {fmt_brl(o.preco_pix)}")
    linhas.append(esc(o.titulo))
    if menor_anterior:
        dif = o.preco - menor_anterior
        linhas.append(f"Menor preço anterior: {fmt_brl(menor_anterior)} ({'+' if dif > 0 else ''}{fmt_brl(dif)})")
    if o.vendedor:
        linhas.append(f"Vendedor: {esc(o.vendedor)}")
    linhas.append(o.url)
    return "\n".join(linhas)


def decidir_alertas(ofertas: list[Offer], cfg: Config, menor_anterior: float | None) -> list[tuple[Offer, str]]:
    alertas: list[tuple[Offer, str]] = []
    ordenadas = sorted(ofertas, key=lambda o: o.preco)
    for o in ordenadas:
        if o.preco <= cfg.preco_alvo:
            alertas.append((o, f"Parcelado sem juros abaixo do seu alvo ({fmt_brl(cfg.preco_alvo)})"))
    # novo mínimo histórico: só a melhor oferta, e só se caiu o suficiente
    if ordenadas and menor_anterior is not None:
        melhor = ordenadas[0]
        limite = menor_anterior * (1 - cfg.queda_minima_pct / 100)
        if melhor.preco <= limite and all(a[0] is not melhor for a in alertas):
            alertas.insert(0, (melhor, "Novo menor preço histórico"))
    return alertas[:MAX_ALERTAS_POR_EXECUCAO]


def resumo(db: Storage, problemas: list[str]) -> str:
    linhas = ["📊 <b>Resumo diário — Switch OLED, parcelado sem juros (últimas 24h)</b>"]
    menores = db.menor_por_loja(datetime.now() - timedelta(hours=24))
    if not menores:
        linhas.append("Nenhuma oferta coletada nas últimas 24h.")
    for loja, preco, url in menores:
        linhas.append(f"• {esc(loja)}: <b>{fmt_brl(preco)}</b> — {url}")
    historico = db.menor_preco_historico()
    if historico:
        linhas.append(f"Menor preço já visto: {fmt_brl(historico)}")
    if problemas:
        linhas.append("⚠️ " + "; ".join(esc(p) for p in problemas))
    return "\n".join(linhas)


def executar(cfg: Config, dry_run: bool) -> int:
    db = Storage(cfg.db_path)
    try:
        menor_anterior = db.menor_preco_historico()
        ofertas, problemas = coletar(cfg)
        if ofertas:
            melhor = min(ofertas, key=lambda o: o.preco)
            log.info("Melhor oferta agora: %s", melhor)
        enviar = lambda texto: send_telegram(cfg.telegram_token, cfg.telegram_chat_id, texto, dry_run)

        if menor_anterior is None and ofertas:
            # primeira execução: não dispara alerta de "novo mínimo", só avisa que começou
            enviar(f"✅ Monitor do Switch OLED iniciado.\nMelhor preço parcelado sem juros agora: <b>{fmt_brl(melhor.preco)}</b> "
                   f"na {esc(melhor.loja)}\n{melhor.url}")

        for oferta, motivo in decidir_alertas(ofertas, cfg, menor_anterior):
            if db.alerta_recente(oferta.url, oferta.preco, cfg.horas_antispam):
                log.info("Alerta já enviado recentemente, pulando: %s", oferta)
                continue
            log.info("ALERTA (%s): %s", motivo, oferta)
            if enviar(mensagem_alerta(oferta, motivo, menor_anterior)) and not dry_run:
                db.registrar_alerta(oferta.url, oferta.preco)

        if dry_run:
            log.info("[dry-run] %d ofertas não foram gravadas no banco", len(ofertas))
        else:
            db.salvar(ofertas)

        hoje = date.today().isoformat()
        if cfg.resumo_diario and datetime.now().hour >= cfg.hora_resumo and db.get_meta("ultimo_resumo") != hoje:
            if enviar(resumo(db, problemas)):
                db.set_meta("ultimo_resumo", hoje)
        return 0 if ofertas else 1
    finally:
        db.close()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Monitor de preços do Nintendo Switch OLED")
    ap.add_argument("--dry-run", action="store_true", help="não envia mensagens, só mostra no log")
    ap.add_argument("--teste-telegram", action="store_true", help="envia uma mensagem de teste e sai")
    args = ap.parse_args()
    setup_logging()
    cfg = load_config()
    if args.teste_telegram:
        ok = send_telegram(cfg.telegram_token, cfg.telegram_chat_id, "✅ Teste do monitor de Switch OLED funcionando!")
        print("Mensagem enviada!" if ok else "Falhou — confira TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env")
        return 0 if ok else 1
    return executar(cfg, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
