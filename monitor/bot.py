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
from .config_edit import ErroComando, encontrar_produto, mudar_alvo, parse_valor, remover_produto
from .notifier import esc, fmt_brl, send_photo, send_telegram
from .novo_produto import ConversaAdd, Resposta, buscar_em_todas
from .storage import Storage

log = logging.getLogger("monitor.bot")
CONFIG_PATH = ROOT / "config.toml"
PORTA_TRAVA = 47831  # impede duas cópias do bot (o Telegram só aceita um leitor por vez)
PAUSA_PADRAO = timedelta(hours=24)
PERIODO_GRAFICO = 30  # dias
LIMITE_LEGENDA = 1024  # caracteres na legenda de uma foto no Telegram
MONITOR_ATRASADO = timedelta(minutes=75)  # o monitor roda a cada 30 min; mais que isso sem rodar é sinal de problema

COMANDOS = {
    "precos": "Melhor preço atual de cada produto",
    "grafico": "Histórico de preços em gráfico. Ex.: /grafico gta 7",
    "add": "Começa a monitorar um produto novo",
    "alvo": "Muda o preço alvo. Ex.: /alvo gta 280",
    "remover": "Para de monitorar um produto. Ex.: /remover gta",
    "pausar": "Silencia os alertas. Ex.: /pausar 12h (padrão 24h)",
    "retomar": "Volta a enviar os alertas",
    "status": "O monitor está rodando? Como estão as lojas?",
    "cancelar": "Cancela o /add em andamento",
    "ajuda": "Lista os comandos",
}

# conversa do /add em andamento (o bot só atende um chat, então basta uma)
_conversa: ConversaAdd | None = None


# ---------------------------------------------------------------- comandos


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


def cmd_grafico(args: str, db: Storage, path: Path) -> Resposta:
    from . import grafico

    cfg = load_config(path)
    partes = args.split()
    dias = PERIODO_GRAFICO
    if partes and re.fullmatch(r"\d+d?", partes[-1].lower()):
        dias = max(1, min(int(partes.pop().lower().rstrip("d")), 365))
    if not partes:
        if len(cfg.produtos) > 1:
            nomes = "\n".join(f"• {esc(p.nome)}" for p in cfg.produtos)
            return Resposta(f"De qual produto? Ex.: <code>/grafico gta</code> ou <code>/grafico gta 7</code> "
                            f"(últimos 7 dias)\n{nomes}")
        produto = cfg.produtos[0]
    else:
        produto = encontrar_produto(cfg, " ".join(partes))
    serie = db.serie_precos(produto.nome, datetime.now() - timedelta(days=dias))
    if not serie:
        return Resposta(f"Ainda não há preços de <b>{esc(produto.nome)}</b> nos últimos {dias} dias.")
    png = grafico.renderizar_png(grafico.montar_svg(produto, serie, dias))
    return Resposta(grafico.legenda(produto, serie, dias), foto=png)


def _ha_quanto(momento: datetime) -> str:
    minutos = int((datetime.now() - momento).total_seconds() // 60)
    if minutos < 1:
        return "agora há pouco"
    if minutos < 60:
        return f"há {minutos} min"
    if minutos < 48 * 60:
        return f"há {minutos // 60}h{minutos % 60:02d}"
    return f"há {minutos // (24 * 60)} dias"


def cmd_status(_args: str, db: Storage, path: Path) -> str:
    from .scrapers import nome_loja

    cfg = load_config(path)
    linhas = ["🩺 <b>Status do monitor</b>", ""]
    status = db.ler_status()
    if not status:
        linhas.append("⚠️ O monitor ainda não rodou nenhuma vez (ou rodou só em teste).")
    else:
        quando, lojas = status
        atrasado = datetime.now() - quando > MONITOR_ATRASADO
        linhas.append(f"{'⚠️' if atrasado else '✅'} Última verificação: {quando:%d/%m %H:%M} ({_ha_quanto(quando)})")
        if atrasado:
            linhas.append("<i>Era para rodar a cada 30 min. O PC pode ter ficado desligado ou em suspensão, "
                          "ou a tarefa MonitorPrecos parou.</i>")
        linhas += ["", "🏪 <b>Lojas</b> (na última verificação)"]
        for chave in cfg.lojas:
            st = lojas.get(chave)
            nome = esc(nome_loja(chave))
            if not st:
                linhas.append(f"▫️ {nome}: ainda não verificada")
            elif st["desativada"]:
                linhas.append(f"⏸️ {nome}: desativada (faltam credenciais)")
            elif st["erros"]:
                linhas.append(f"❌ {nome}: erro em {len(st['erros'])} busca(s) · {esc(st['erros'][0])}")
            elif not st["anuncios"]:
                linhas.append(f"⚠️ {nome}: nenhum anúncio (o site pode ter mudado)")
            else:
                linhas.append(f"✅ {nome}: {st['anuncios']} anúncios")
    linhas += ["", f"📦 Produtos monitorados: {len(cfg.produtos)}"]
    ate = db.pausado_ate()
    linhas.append(f"⏸️ Alertas pausados até {ate:%d/%m %H:%M}" if ate else "🔔 Alertas ligados")
    return "\n".join(linhas)


def cmd_add(args: str, _db: Storage, path: Path) -> Resposta:
    global _conversa
    _conversa = ConversaAdd(config_path=path, buscar=buscar_em_todas(load_config(path).lojas))
    return _conversa.iniciar(args)


def cmd_cancelar(_args: str, _db: Storage, _path: Path) -> str:
    global _conversa
    if not _conversa:
        return "Não há nada em andamento para cancelar."
    _conversa = None
    return "Ok, cancelado. Nada foi adicionado."


HANDLERS = {
    "precos": cmd_precos, "preco": cmd_precos,
    "grafico": cmd_grafico, "historico": cmd_grafico,
    "add": cmd_add, "adicionar": cmd_add,
    "alvo": cmd_alvo,
    "remover": cmd_remover,
    "pausar": cmd_pausar,
    "retomar": cmd_retomar,
    "cancelar": cmd_cancelar,
    "status": cmd_status,
    "ajuda": cmd_ajuda, "start": cmd_ajuda, "help": cmd_ajuda,
}


def _continuar_conversa(texto: str, avisar) -> Resposta:
    global _conversa
    resposta = _conversa.responder(texto, avisar)
    if _conversa.terminou:
        _conversa = None
    return resposta


def responder(texto: str, db: Storage, path: Path = CONFIG_PATH, avisar=lambda t: None) -> Resposta:
    """Resposta para uma mensagem recebida. `avisar` manda mensagens intermediárias (ex.: "pesquisando...")."""
    global _conversa
    if _conversa and _conversa.expirada:
        _conversa = None
    m = re.fullmatch(r"/(\w+)(?:@\w+)?\s*(.*)", texto.strip(), re.S)
    try:
        if not m:
            if _conversa:
                return _continuar_conversa(texto, avisar)
            return Resposta("Não entendi. Mande /ajuda para ver os comandos.")
        handler = HANDLERS.get(m.group(1).lower())
        if not handler:
            return Resposta(f"Comando desconhecido: /{esc(m.group(1))}\nMande /ajuda para ver os comandos.")
        resposta = handler(m.group(2).strip(), db, path)
        return resposta if isinstance(resposta, Resposta) else Resposta(resposta)
    except ErroComando as e:  # a conversa (se houver) continua na mesma etapa
        return Resposta(f"⚠️ {e}")


# ---------------------------------------------------------------- loop do Telegram


def _registrar_comandos(client: httpx.Client, api: str) -> None:
    """Faz os comandos aparecerem no menu "/" do Telegram."""
    comandos = [{"command": c, "description": d} for c, d in COMANDOS.items()]
    try:
        r = client.post(f"{api}/setMyCommands", json={"commands": comandos})
    except httpx.HTTPError as e:  # ex.: sem internet logo após ligar o PC; o menu é só conveniência
        log.warning("Não deu para registrar o menu de comandos (%s)", type(e).__name__)
        return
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

    def enviar(resposta: Resposta) -> None:
        if resposta.foto:
            # legenda tem limite de 1024; cortar HTML no meio faria o Telegram recusar a foto
            cabe = len(resposta.texto) <= LIMITE_LEGENDA
            send_photo(cfg.telegram_token, cfg.telegram_chat_id, resposta.foto, resposta.texto if cabe else "")
            if cabe:
                return
        teclado = (
            {"keyboard": [[{"text": b}] for b in resposta.botoes], "resize_keyboard": True, "one_time_keyboard": True}
            if resposta.botoes else {"remove_keyboard": True}
        )
        send_telegram(cfg.telegram_token, cfg.telegram_chat_id, resposta.texto, reply_markup=teclado)

    db = Storage(cfg.db_path)
    try:
        resposta = responder(texto, db, avisar=lambda t: enviar(Resposta(t)))
    except Exception:
        log.exception("Erro ao processar %r", texto)
        resposta = Resposta("❌ Deu um erro ao processar o comando. Veja logs/bot.log.")
    finally:
        db.close()
    enviar(resposta)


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
            except httpx.HTTPError as e:  # str(e) traz a URL, que contém o token: logar só o tipo
                log.warning("Falha de rede com o Telegram (%s); tentando de novo em 15s", type(e).__name__)
                time.sleep(15)
            except Exception:
                log.exception("Erro inesperado no bot; tentando de novo em 30s")
                time.sleep(30)


if __name__ == "__main__":
    sys.exit(rodar())
