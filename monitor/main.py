"""Para cada produto do config.toml: busca nas lojas, filtra, salva no SQLite e manda alertas no Telegram.

Uso:
    python -m monitor.main              # execução normal
    python -m monitor.main --dry-run    # mostra o que alertaria, sem enviar nem gravar nada
    python -m monitor.main --teste-telegram
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from dataclasses import replace
from datetime import date, datetime, timedelta
from logging.handlers import RotatingFileHandler

from .config import ROOT, Config, Produto, load_config
from .filters import preco_valido
from .models import Offer
from . import cupons as cupons_mod, mensagens
from .notifier import send_telegram
from .scrapers import get_scraper, nome_loja
from .scrapers.base import LojaDesativada
from .storage import Storage

log = logging.getLogger("monitor")
MAX_ALERTAS_POR_PRODUTO = 5
SEM_RESULTADO = "busca sem nenhum resultado"
# as execuções agendadas não caem exatamente a cada 30 min; sem folga, "a cada 30 min" viraria a cada 1h
FOLGA_INTERVALO = timedelta(minutes=5)


def hora_de_enviar_precos(cfg: Config, ultimo_envio: str | None, agora: datetime | None = None) -> bool:
    if cfg.intervalo_precos <= 0:
        return False
    if not ultimo_envio:
        return True
    agora = agora or datetime.now()
    return agora - datetime.fromisoformat(ultimo_envio) >= timedelta(minutes=cfg.intervalo_precos) - FOLGA_INTERVALO


class FormatterSemSegredos(logging.Formatter):
    """Apaga o token do bot e os segredos do .env de tudo que vai para o log, inclusive tracebacks.
    (Erros do httpx trazem a URL da requisição, e a URL da API do Telegram contém o token.)"""

    TOKEN_TELEGRAM = re.compile(r"bot\d+:[A-Za-z0-9_-]{20,}")

    def format(self, record: logging.LogRecord) -> str:
        texto = self.TOKEN_TELEGRAM.sub("bot<TOKEN>", super().format(record))
        for var in ("TELEGRAM_BOT_TOKEN", "ML_CLIENT_SECRET"):
            if segredo := os.getenv(var):
                texto = texto.replace(segredo, f"<{var}>")
        return texto


def setup_logging(nome_arquivo: str = "monitor.log") -> None:
    (ROOT / "logs").mkdir(exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(ROOT / "logs" / nome_arquivo, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    ]
    if sys.stdout:  # pythonw (bot rodando sem janela) não tem console
        sys.stdout.reconfigure(encoding="utf-8")
        handlers.append(logging.StreamHandler(sys.stdout))
    fmt = FormatterSemSegredos("%(asctime)s %(levelname)s %(name)s: %(message)s")
    for h in handlers:
        h.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=handlers)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def coletar(
    produto: Produto, lojas: list[str], status: dict[str, dict] | None = None, cupons: list | None = None
) -> tuple[list[Offer], list[str]]:
    """Busca o produto nas lojas. `status` acumula, por loja, o que aconteceu (para o /status do bot)."""
    ofertas: list[Offer] = []
    problemas: list[str] = []
    status = {} if status is None else status
    for loja in lojas:
        st = status.setdefault(loja, {"anuncios": 0, "erros": [], "desativada": None})
        try:
            brutas = get_scraper(loja)(produto.busca)
        except LojaDesativada as e:
            log.info("%s", e)
            st["desativada"] = str(e)
            continue
        except Exception as e:  # uma loja com problema não derruba as outras
            log.exception("Falha na loja %s (%s)", loja, produto.nome)
            problemas.append(f"{loja}: {type(e).__name__}")
            st["erros"].append(f"{produto.nome}: {type(e).__name__}")
            continue
        st["anuncios"] += len(brutas)
        validas = [
            cupons_mod.aplicar(replace(o, produto=produto.nome, preco=preco), cupons or [])
            for o in brutas
            if (preco := preco_valido(o, produto)) is not None
        ]
        log.info("%s | %s: %d resultados, %d válidos", produto.nome, loja, len(brutas), len(validas))
        if not brutas:
            problemas.append(f"{loja}: {SEM_RESULTADO} (layout mudou?)")
        ofertas.extend(validas)
    return ofertas, problemas


def preco_loja(o: Offer) -> float:
    """Preço da loja, sem cupom."""
    return o.preco_sem_cupom or o.preco


def decidir_alertas(
    ofertas: list[Offer], produto: Produto, menor_anterior: float | None
) -> list[tuple[Offer, mensagens.Motivo]]:
    alertas: list[tuple[Offer, mensagens.Motivo]] = []
    for o in sorted(ofertas, key=lambda o: o.preco):
        if o.preco <= produto.preco_alvo:  # alvo: vale o que se paga, já com cupom
            alertas.append((o, "alvo"))
    # novo mínimo histórico: só a melhor oferta, e só se caiu o suficiente. Compara o preço da loja (sem cupom)
    # com o histórico, que também é sem cupom; senão cadastrar um cupom pareceria uma queda de preço.
    if ofertas and menor_anterior is not None:
        melhor = min(ofertas, key=preco_loja)
        limite = menor_anterior * (1 - produto.queda_minima_pct / 100)
        if preco_loja(melhor) <= limite and all(a[0] is not melhor for a in alertas):
            alertas.insert(0, (melhor, "minimo"))
    return alertas[:MAX_ALERTAS_POR_PRODUTO]


def menores_por_loja(ofertas: list[Offer]) -> list[tuple[str, float, str, str | None]]:
    """Oferta mais barata de cada loja, da mais barata para a mais cara: (loja, preço, url, cupom usado)."""
    melhores: dict[str, Offer] = {}
    for o in ofertas:
        if o.loja not in melhores or o.preco < melhores[o.loja].preco:
            melhores[o.loja] = o
    return [(o.loja, o.preco, o.url, o.cupom_usado) for o in sorted(melhores.values(), key=lambda o: o.preco)]


def montar_resumo(db: Storage, cfg: Config, problemas: dict[str, list[str]]) -> tuple[str, mensagens.Teclado]:
    desde = datetime.now() - timedelta(hours=24)
    blocos = [
        (p, db.menor_por_loja(p.nome, desde), db.menor_preco_historico(p.nome), problemas.get(p.nome, []))
        for p in cfg.produtos
    ]
    return mensagens.resumo(blocos), mensagens.botoes_precos(blocos)


def enviar_precos(db: Storage, cfg: Config, blocos: list[mensagens.Bloco], enviar, dry_run: bool) -> None:
    """Envio periódico dos menores preços, marcando o que mudou desde o envio anterior."""
    agora = mensagens.fotografia(blocos)
    salvo = db.get_meta("ultimo_envio_precos_dados")
    anterior: mensagens.Fotografia | None = json.loads(salvo) if salvo else None
    if anterior:
        # loja que deu erro nesta verificação não conta como mudança e fica guardada com o último preço; senão,
        # quando voltasse, viria como 🆕 e geraria envio à toa. Já uma loja que respondeu sem o produto (busca
        # vazia ou nada passou no filtro) conta como mudança: o preço que você viu pode ter acabado.
        falhas = {p.nome: {nome_loja(pr.split(":")[0]) for pr in problemas if SEM_RESULTADO not in pr}
                  for p, _m, _h, problemas in blocos}
        agora = {
            produto: {**{l: v for l, v in anterior.get(produto, {}).items() if l in falhas[produto]}, **lojas}
            for produto, lojas in agora.items()
        }
    mudou = anterior is None or any(anterior.get(produto) != lojas for produto, lojas in agora.items())
    if cfg.so_com_mudanca and not mudou:
        # sem registrar o horário: na próxima verificação confere de novo, e manda assim que algo mudar
        log.info("Preços iguais aos do último envio: nada enviado (so_com_mudanca)")
        return
    texto = mensagens.resumo(blocos, titulo="🔎 <b>Menores preços agora</b>",
                             vazio="Nenhuma oferta encontrada nesta verificação.", anterior=anterior)
    if enviar(texto, teclado=mensagens.botoes_precos(blocos)) and not dry_run:
        db.set_meta("ultimo_envio_precos", datetime.now().isoformat(timespec="seconds"))
        db.set_meta("ultimo_envio_precos_dados", json.dumps(agora, ensure_ascii=False))


def executar(cfg: Config, dry_run: bool) -> int:
    db = Storage(cfg.db_path)

    pausado_ate = db.pausado_ate()
    if pausado_ate:
        log.info("Mensagens pausadas até %s (/retomar no Telegram para voltar)", f"{pausado_ate:%d/%m %H:%M}")

    def enviar(texto: str, preview: bool = False, teclado: mensagens.Teclado | None = None) -> bool:
        # pausado: não envia nem marca como enviado, então o alerta sai depois da pausa se ainda valer
        if pausado_ate and not dry_run:
            return False
        markup = {"inline_keyboard": teclado} if teclado else None
        return send_telegram(cfg.telegram_token, cfg.telegram_chat_id, texto, dry_run, preview, markup)

    total = 0
    problemas: dict[str, list[str]] = {}
    status_lojas: dict[str, dict] = {}
    blocos: list[mensagens.Bloco] = []  # menores preços desta verificação (intervalo_precos)
    try:
        for produto in cfg.produtos:
            menor_anterior = db.menor_preco_historico(produto.nome)
            ofertas, problemas[produto.nome] = coletar(produto, cfg.lojas, status_lojas, cfg.cupons)
            total += len(ofertas)
            blocos.append((produto, menores_por_loja(ofertas), menor_anterior, problemas[produto.nome]))
            if not ofertas:
                continue
            melhor = min(ofertas, key=lambda o: o.preco)
            log.info("%s | melhor oferta agora: %s", produto.nome, melhor)

            if menor_anterior is None:
                # primeira vez deste produto: não dispara "novo mínimo", só avisa que começou
                enviar(mensagens.inicio(melhor, produto), teclado=mensagens.botoes_alerta(melhor, produto))

            for oferta, motivo in decidir_alertas(ofertas, produto, menor_anterior):
                if db.alerta_recente(oferta.url, oferta.preco, cfg.horas_antispam):
                    log.info("Alerta já enviado recentemente, pulando: %s", oferta)
                    continue
                log.info("ALERTA %s (%s): %s", produto.nome, motivo, oferta)
                texto = mensagens.alerta(oferta, produto, motivo, menor_anterior)
                if enviar(texto, preview=True, teclado=mensagens.botoes_alerta(oferta, produto)) and not dry_run:
                    db.registrar_alerta(oferta.url, oferta.preco)

            if dry_run:
                log.info("[dry-run] %d ofertas de %s não foram gravadas", len(ofertas), produto.nome)
            else:
                db.salvar(ofertas)

        if not dry_run:
            db.salvar_status(status_lojas)

        if hora_de_enviar_precos(cfg, db.get_meta("ultimo_envio_precos")):
            enviar_precos(db, cfg, blocos, enviar, dry_run)

        hoje = date.today().isoformat()
        if cfg.resumo_diario and datetime.now().hour >= cfg.hora_resumo and db.get_meta("ultimo_resumo") != hoje:
            texto, teclado = montar_resumo(db, cfg, problemas)
            if enviar(texto, teclado=teclado):
                db.set_meta("ultimo_resumo", hoje)
        return 0 if total else 1
    finally:
        db.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Monitor de preços com alertas no Telegram")
    ap.add_argument("--dry-run", action="store_true", help="não envia mensagens nem grava, só mostra no log")
    ap.add_argument("--teste-telegram", action="store_true", help="envia uma mensagem de teste e sai")
    args = ap.parse_args()
    setup_logging()
    cfg = load_config()
    if args.teste_telegram:
        ok = send_telegram(cfg.telegram_token, cfg.telegram_chat_id, mensagens.teste(cfg.produtos))
        print("Mensagem enviada!" if ok else "Falhou — confira TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env")
        return 0 if ok else 1
    return executar(cfg, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
