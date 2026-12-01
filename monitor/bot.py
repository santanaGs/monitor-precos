"""Bot do Telegram: responde a comandos (/precos, /alvo, /remover, /pausar...) na hora.

Fica rodando em segundo plano (long polling) e só obedece ao chat configurado em TELEGRAM_CHAT_ID.
As mudanças vão para o config.toml e valem a partir da próxima verificação do monitor.

Uso:
    python -m monitor.bot      # ou pythonw, sem janela (é assim que a tarefa agendada roda)
"""
from __future__ import annotations

import logging
import re
import socket
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from . import mensagens
from .config import ROOT, load_config
from .config_edit import ErroComando, encontrar_produto, mudar_alvo, remover_produto
from .notifier import esc, fmt_brl, send_telegram
from .storage import Storage

log = logging.getLogger("monitor.bot")
CONFIG_PATH = ROOT / "config.toml"
PORTA_TRAVA = 47831  # impede duas cópias do bot (o Telegram só aceita um leitor por vez)
PAUSA_PADRAO = timedelta(hours=24)

COMANDOS = {
    "precos": "Melhor preço atual de cada produto",
    "alvo": "Muda o preço alvo. Ex.: /alvo gta 280",
    "remover": "Para de monitorar um produto. Ex.: /remover gta",
    "pausar": "Silencia os alertas. Ex.: /pausar 12h (padrão 24h)",
    "retomar": "Volta a enviar os alertas",
    "ajuda": "Lista os comandos",
}


# ---------------------------------------------------------------- comandos


def parse_valor(texto: str) -> float:
    """'280', '280,50', 'R$ 1.600', '1600.00' -> float"""
    s = texto.lower().replace("r$", "").strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif not re.fullmatch(r"\d+\.\d{1,2}", s):
        s = s.replace(".", "")
    try:
        valor = float(s)
    except ValueError:
        raise ErroComando(f"“{esc(texto)}” não é um valor. Ex.: <code>/alvo gta 280</code>") from None
    if valor <= 0:
        raise ErroComando("O preço alvo precisa ser maior que zero.")
    return valor


def parse_duracao(texto: str) -> timedelta:
    """'12h', '2d', '30m', '12' (horas) -> timedelta"""
    m = re.fullmatch(r"(\d+)\s*([hdm]?)", texto.strip().lower())
    if not m or int(m.group(1)) == 0:
        raise ErroComando("Use, por exemplo, <code>/pausar 12h</code>, <code>/pausar 2d</code> ou <code>/pausar 30m</code>.")
    n, unidade = int(m.group(1)), m.group(2) or "h"
    return {"h": timedelta(hours=n), "d": timedelta(days=n), "m": timedelta(minutes=n)}[unidade]


def cmd_ajuda(_args: str, _db: Storage, _path: Path) -> str:
    linhas = ["🤖 <b>Comandos</b>", ""] + [f"/{c} — {esc(d)}" for c, d in COMANDOS.items()]
    linhas += ["", "<i>Para o produto, basta um pedaço do nome (ex.: gta, switch).</i>"]
    return "\n".join(linhas)


def cmd_precos(_args: str, db: Storage, path: Path) -> str:
    cfg = load_config(path)
    blocos = [(p, db.ultimos_por_loja(p.nome), db.menor_preco_historico(p.nome), []) for p in cfg.produtos]
    texto = mensagens.resumo(blocos, titulo="💲 <b>Preços agora</b>", vazio="Ainda não foi coletado.")
    if ate := db.pausado_ate():
        texto += f"\n\n⏸️ Alertas pausados até {ate:%d/%m %H:%M}."
    return texto


def cmd_alvo(args: str, db: Storage, path: Path) -> str:
    cfg = load_config(path)
    partes = args.split()
    if len(partes) < 2:
        atuais = "\n".join(f"• {esc(p.nome)}: {fmt_brl(p.preco_alvo)} ({p.descricao_preco})" for p in cfg.produtos)
        return f"🎯 <b>Alvos atuais</b>\n{atuais}\n\nPara mudar: <code>/alvo gta 280</code>"
    *nome, valor_txt = partes
    produto = encontrar_produto(cfg, " ".join(nome))
    valor = parse_valor(valor_txt)
    mudar_alvo(path, produto.nome, valor)
    return (f"🎯 Alvo de <b>{esc(produto.nome)}</b>: {fmt_brl(produto.preco_alvo)} → <b>{fmt_brl(valor)}</b>\n"
            f"<i>Vale a partir da próxima verificação.</i>")


def cmd_remover(args: str, db: Storage, path: Path) -> str:
    if not args.strip():
        return "Qual produto? Ex.: <code>/remover gta</code>"
    produto = encontrar_produto(load_config(path), args)
    remover_produto(path, produto.nome)
    return (f"🗑️ Parei de monitorar <b>{esc(produto.nome)}</b>.\n"
            f"<i>O histórico de preços continua salvo. Há uma cópia do config anterior em config.toml.bak.</i>")


def cmd_pausar(args: str, db: Storage, _path: Path) -> str:
    ate = datetime.now() + (parse_duracao(args) if args.strip() else PAUSA_PADRAO)
    db.pausar(ate)
    return f"⏸️ Alertas pausados até <b>{ate:%d/%m às %H:%M}</b>.\nUse /retomar para voltar antes."


def cmd_retomar(_args: str, db: Storage, _path: Path) -> str:
    estava = db.pausado_ate()
    db.pausar(None)
    return "▶️ Alertas de volta!" if estava else "Os alertas já estavam ligados. 👍"


HANDLERS = {
    "precos": cmd_precos, "preco": cmd_precos,
    "alvo": cmd_alvo,
    "remover": cmd_remover,
    "pausar": cmd_pausar,
    "retomar": cmd_retomar,
    "ajuda": cmd_ajuda, "start": cmd_ajuda, "help": cmd_ajuda,
}


def responder(texto: str, db: Storage, path: Path = CONFIG_PATH) -> str | None:
    """Resposta para uma mensagem recebida, ou None se não for um comando."""
    m = re.fullmatch(r"/(\w+)(?:@\w+)?\s*(.*)", texto.strip(), re.S)
    if not m:
        return "Não entendi. Mande /ajuda para ver os comandos."
    handler = HANDLERS.get(m.group(1).lower())
    if not handler:
        return f"Comando desconhecido: /{esc(m.group(1))}\nMande /ajuda para ver os comandos."
    try:
        return handler(m.group(2).strip(), db, path)
    except ErroComando as e:
        return f"⚠️ {e}"


# ---------------------------------------------------------------- loop do Telegram


def _registrar_comandos(client: httpx.Client, api: str) -> None:
    """Faz os comandos aparecerem no menu "/" do Telegram."""
    comandos = [{"command": c, "description": d} for c, d in COMANDOS.items()]
    r = client.post(f"{api}/setMyCommands", json={"commands": comandos})
    if r.status_code != 200:
        log.warning("setMyCommands falhou: %s", r.text[:200])


def _processar(update: dict, cfg) -> None:
    msg = update.get("message") or {}
    texto, chat_id = msg.get("text"), str((msg.get("chat") or {}).get("id", ""))
    if not texto:
        return
    if chat_id != cfg.telegram_chat_id:
        log.warning("Ignorando mensagem de chat não autorizado %s", chat_id)
        return
    log.info("Comando recebido: %s", texto[:100])
    db = Storage(cfg.db_path)
    try:
        resposta = responder(texto, db)
    except Exception:
        log.exception("Erro ao processar %r", texto)
        resposta = "❌ Deu um erro ao processar o comando. Veja logs/bot.log."
    finally:
        db.close()
    if resposta:
        send_telegram(cfg.telegram_token, cfg.telegram_chat_id, resposta)


def rodar() -> int:
    from .main import setup_logging

    setup_logging("bot.log")
    trava = socket.socket()
    try:
        trava.bind(("127.0.0.1", PORTA_TRAVA))
    except OSError:
        log.info("O bot já está rodando; saindo.")
        return 0

    cfg = load_config()
    if not cfg.telegram_token or not cfg.telegram_chat_id:
        log.error("Defina TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env")
        return 1
    api = f"https://api.telegram.org/bot{cfg.telegram_token}"
    db = Storage(cfg.db_path)
    offset = int(db.get_meta("telegram_offset") or 0)
    db.close()

    log.info("Bot iniciado, aguardando comandos")
    with httpx.Client(timeout=70) as client:
        _registrar_comandos(client, api)
        while True:
            try:
                r = client.get(f"{api}/getUpdates", params={
                    "offset": offset, "timeout": 50, "allowed_updates": '["message"]',
                })
                r.raise_for_status()
                for update in r.json().get("result", []):
                    offset = update["update_id"] + 1
                    _processar(update, load_config())  # relê o .env/config: pega mudanças sem reiniciar
                    db = Storage(cfg.db_path)
                    db.set_meta("telegram_offset", str(offset))  # não reprocessa se o bot reiniciar
                    db.close()
            except httpx.HTTPError as e:
                log.warning("Falha de rede com o Telegram (%s); tentando de novo em 15s", e)
                time.sleep(15)
            except Exception:
                log.exception("Erro inesperado no bot; tentando de novo em 30s")
                time.sleep(30)


if __name__ == "__main__":
    sys.exit(rodar())
