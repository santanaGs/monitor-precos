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
import subprocess
import sys
import time
from datetime import date, datetime, time as hora_do_dia, timedelta
from pathlib import Path

import httpx

from . import mensagens
from .config import ROOT, Cupom, load_config
from .config_edit import (ErroComando, adicionar_cupom, encontrar_produto, mudar_alvo, mudar_opcao, parse_valor,
                          remover_cupom, remover_produto)
from .cupons import descrever as descrever_cupom
from .filters import normalize
from .main import FOLGA_INTERVALO
from .notifier import answer_callback, esc, fmt_brl, send_photo, send_telegram
from .novo_produto import ConversaAdd, Resposta, buscar_em_todas
from .scrapers import MODULOS, nome_loja
from .storage import Storage

log = logging.getLogger("monitor.bot")
CONFIG_PATH = ROOT / "config.toml"
PORTA_TRAVA = 47831  # impede duas cópias do bot (o Telegram só aceita um leitor por vez)
PAUSA_PADRAO = timedelta(hours=24)
PERIODO_GRAFICO = 30  # dias
LIMITE_LEGENDA = 1024  # caracteres na legenda de uma foto no Telegram
INTERVALO_MONITOR = timedelta(minutes=30)  # o mesmo do agendar.ps1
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
    "proximo": "Quando é a próxima verificação e o próximo resumo",
    "frequencia": "De quanto em quanto tempo receber os preços. Ex.: /frequencia 2h (número sozinho = minutos)",
    "cupom": "Cupons de desconto. Ex.: /cupom kabum 10% PROMO10",
    "cancelar": "Cancela o /add em andamento",
    "ajuda": "Lista os comandos",
}

# comandos que os botões das mensagens podem rodar (o callback_data é o texto do comando)
COMANDOS_DE_BOTAO = ("/grafico", "/pausar")

# conversa do /add em andamento (o bot só atende um chat, então basta uma)
_conversa: ConversaAdd | None = None


# ---------------------------------------------------------------- comandos


def parse_duracao(texto: str, comando: str = "pausar", unidade_padrao: str = "h") -> timedelta:
    """'12h', '2d', '30m', '12' (na `unidade_padrao`) -> timedelta"""
    m = re.fullmatch(r"(\d+)\s*([hdm]?)", texto.strip().lower())
    if not m or int(m.group(1)) == 0:
        raise ErroComando(f"Use, por exemplo, <code>/{comando} 12h</code>, <code>/{comando} 2d</code> "
                          f"ou <code>/{comando} 30m</code>.")
    n, unidade = int(m.group(1)), m.group(2) or unidade_padrao
    return {"h": timedelta(hours=n), "d": timedelta(days=n), "m": timedelta(minutes=n)}[unidade]


def cmd_ajuda(_args: str, _db: Storage, _path: Path) -> str:
    linhas = ["🤖 <b>Comandos</b>", ""] + [f"/{c} — {esc(d)}" for c, d in COMANDOS.items()]
    linhas += ["", "<i>Para o produto, basta um pedaço do nome (ex.: gta, switch).</i>"]
    return "\n".join(linhas)


def cmd_precos(_args: str, db: Storage, path: Path) -> Resposta:
    cfg = load_config(path)
    blocos = [(p, db.ultimos_por_loja(p.nome), db.menor_preco_historico(p.nome), []) for p in cfg.produtos]
    texto = mensagens.resumo(blocos, titulo="💲 <b>Preços agora</b>", vazio="Ainda não foi coletado.")
    if ate := db.pausado_ate():
        texto += f"\n\n⏸️ Alertas pausados até {ate:%d/%m %H:%M}."
    return Resposta(texto, inline=mensagens.botoes_precos(blocos))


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
    atuais = db.ultimos_por_loja(produto.nome)
    inline = [[{"text": "🛒 Ver oferta mais barata", "url": atuais[0][2]}]] if atuais else None
    return Resposta(grafico.legenda(produto, serie, dias), foto=png, inline=inline)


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


def proxima_verificacao() -> datetime | None:
    """Próxima execução do monitor, lida da tarefa agendada do Windows (None se não der para ler)."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-ScheduledTaskInfo -TaskName MonitorPrecos).NextRunTime.ToString('yyyy-MM-ddTHH:mm:ss')"],
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # o bot roda sem janela
        )
        return datetime.fromisoformat(r.stdout.strip()) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def primeira_verificacao_apos(proxima: datetime, alvo: datetime) -> datetime:
    """Primeira verificação a partir de `alvo`. `proxima` é a próxima; as seguintes vêm de 30 em 30 minutos."""
    if proxima >= alvo:
        return proxima
    passos = -(-(alvo - proxima) // INTERVALO_MONITOR)  # arredonda para cima
    return proxima + passos * INTERVALO_MONITOR


def horario_do_resumo(proxima: datetime, hora_resumo: int, ja_enviado_hoje: bool,
                      agora: datetime | None = None) -> datetime:
    """O resumo sai na primeira verificação a partir das `hora_resumo` horas: de hoje, ou de amanhã se já saiu."""
    agora = agora or datetime.now()
    dia = agora.date() + timedelta(days=1) if ja_enviado_hoje else agora.date()
    return primeira_verificacao_apos(proxima, datetime.combine(dia, hora_do_dia(hora_resumo)))


def _descrever_intervalo(minutos: int) -> str:
    if minutos <= 0:
        return "só alertas"
    if minutos % 1440 == 0:
        n = minutos // 1440
        return f"a cada {n} dias" if n > 1 else "1 vez por dia"
    if minutos % 60 == 0:
        return f"a cada {minutos // 60}h"
    return f"a cada {minutos} min"


def _quando(momento: datetime) -> str:
    hoje = datetime.now().date()
    if momento.date() == hoje:
        dia = "hoje"
    elif momento.date() == hoje + timedelta(days=1):
        dia = "amanhã"
    else:
        dia = f"{momento:%d/%m}"
    return f"{dia} às {momento:%H:%M}"


def cmd_proximo(_args: str, db: Storage, path: Path) -> str:
    cfg = load_config(path)
    proxima = proxima_verificacao()
    aproximado = proxima is None
    if proxima is None and (status := db.ler_status()):
        proxima = status[0] + INTERVALO_MONITOR  # sem acesso à tarefa: estima pela última execução
    linhas = ["⏰ <b>Próximos envios</b>", ""]
    if proxima is None:
        return "\n".join(linhas + ["⚠️ Não consegui saber quando o monitor roda. Veja o /status."])

    minutos = max(0, int((proxima - datetime.now()).total_seconds() // 60))
    linhas.append(f"🔎 Próxima verificação: <b>{_quando(proxima)}</b>"
                  f"{' (aprox.)' if aproximado else ''} · em {minutos} min")
    linhas.append("<i>Os alertas chegam logo depois de uma verificação, se algum preço ficar abaixo do "
                  "alvo ou bater um novo mínimo.</i>")
    if cfg.intervalo_precos > 0:
        ultimo = db.get_meta("ultimo_envio_precos")
        alvo = (datetime.fromisoformat(ultimo) + timedelta(minutes=cfg.intervalo_precos) - FOLGA_INTERVALO
                if ultimo else proxima)
        linhas.append(f"💲 Próximo envio dos menores preços: <b>{_quando(primeira_verificacao_apos(proxima, alvo))}</b>"
                      f" ({_descrever_intervalo(cfg.intervalo_precos)}, /frequencia para mudar)")
        if cfg.so_com_mudanca:
            linhas.append("<i>Só sai se algum preço tiver mudado; senão, o monitor tenta de novo na verificação seguinte.</i>")
    linhas.append("")
    if cfg.resumo_diario:
        ja_saiu = db.get_meta("ultimo_resumo") == datetime.now().date().isoformat()
        resumo = horario_do_resumo(proxima, cfg.hora_resumo, ja_saiu)
        linhas.append(f"📊 Próximo resumo diário (preços de todas as lojas): <b>{_quando(resumo)}</b>")
    else:
        linhas.append("📊 Resumo diário desligado no config.toml.")
    if ate := db.pausado_ate():
        linhas.append(f"\n⏸️ Mensagens pausadas até {ate:%d/%m %H:%M}: até lá nada é enviado (/retomar para voltar).")
    linhas.append("\n💲 Para ver os preços agora: /precos")
    return "\n".join(linhas)


OPCOES_FREQUENCIA = ["/frequencia 30m", "/frequencia 2h", "/frequencia 6h", "/frequencia 1d",
                     "/frequencia mudou", "/frequencia sempre", "/frequencia alertas"]
SO_ALERTAS = {"alertas", "alerta", "off", "desligar", "nunca", "0"}
SO_COM_MUDANCA = {"mudou", "mudanca", "mudancas", "mudar", "quando mudar"}
SEMPRE = {"sempre", "todas", "tudo"}


def cmd_frequencia(args: str, _db: Storage, path: Path) -> str | Resposta:
    arg = normalize(args)
    if not arg:
        cfg = load_config(path)
        quando = ("só quando algum preço mudar" if cfg.so_com_mudanca else "mesmo sem mudança")
        return Resposta(
            f"🔔 <b>Envio dos menores preços</b>: {_descrever_intervalo(cfg.intervalo_precos)}"
            f"{f', {quando}' if cfg.intervalo_precos else ''}\n\n"
            "• <b>30m, 2h, 6h, 1d</b>: de quanto em quanto tempo receber o menor preço de cada produto\n"
            "• <b>mudou</b>: só manda se algum preço mudou desde o último envio\n"
            "• <b>sempre</b>: manda mesmo sem mudança\n"
            "• <b>alertas</b>: só quando um preço atinge o alvo ou bate um novo mínimo\n\n"
            "Cada loja vem marcada com ⬇️ (caiu), ⬆️ (subiu) ou 🆕 (nova) em relação ao envio anterior.\n"
            "<i>O monitor continua verificando a cada 30 min, então os alertas sempre chegam na hora.</i>",
            botoes=OPCOES_FREQUENCIA,
        )
    if arg in SO_COM_MUDANCA or arg in SEMPRE:
        cfg = mudar_opcao(path, "so_com_mudanca", arg in SO_COM_MUDANCA)
        aviso = ("" if cfg.intervalo_precos else
                 "\n⚠️ O envio de preços está desligado (só alertas). Ligue com <code>/frequencia 2h</code>, por exemplo.")
        if cfg.so_com_mudanca:
            return ("🔔 Pronto: só mando os preços quando <b>algum mudar</b> desde o último envio.\n"
                    "<i>O resumo diário continua chegando todo dia, mesmo sem mudança.</i>" + aviso)
        return "🔔 Pronto: mando os preços <b>sempre</b>, mesmo sem mudança." + aviso
    if arg in SO_ALERTAS:
        minutos = 0
    else:
        # número sem unidade = minutos, como o intervalo_precos do config.toml ("/frequencia 30")
        minutos = int(parse_duracao(args, "frequencia", unidade_padrao="m").total_seconds() // 60)
        if minutos < INTERVALO_MONITOR.total_seconds() // 60:
            raise ErroComando("O monitor verifica a cada 30 min, então o mínimo é <code>/frequencia 30m</code>.\n"
                              "<i>Número sem unidade é lido como minutos: para horas, use <code>/frequencia 2h</code>.</i>")
    mudar_opcao(path, "intervalo_precos", minutos)
    if minutos == 0:
        return "🔕 Pronto: agora só chegam os <b>alertas</b> (preço no alvo ou novo mínimo) e o resumo diário."
    return (f"🔔 Pronto: vou mandar os menores preços <b>{_descrever_intervalo(minutos)}</b>.\n"
            "<i>Os alertas de alvo continuam chegando na hora.</i>")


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


USO_CUPOM = ("Cadastrar: <code>/cupom kabum 10% PROMO10</code> ou <code>/cupom amazon R$50 ECONOMIZA50</code>\n"
             "Opcional: validade e compra mínima, ex.: <code>/cupom kabum 10% PROMO10 até 15/12 min 500</code>\n"
             "Apagar: <code>/cupom remover PROMO10</code>")


def _chave_loja(texto: str) -> str:
    """'kabum', 'Mercado Livre', 'mercadolivre' -> chave da loja ('mercadolivre')."""
    alvo = normalize(texto).replace(" ", "")
    for chave in MODULOS:
        if alvo in (chave, normalize(nome_loja(chave)).replace(" ", "")):
            return chave
    lojas = ", ".join(MODULOS)
    raise ErroComando(f"Não conheço a loja “{esc(texto)}”. Lojas: {lojas}.\n\n{USO_CUPOM}")


def _parse_data(texto: str, hoje: date | None = None) -> date:
    """'15/12' (próxima ocorrência) ou '15/12/2026'."""
    hoje = hoje or date.today()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?", texto)
    try:
        if not m:
            raise ValueError
        dia, mes, ano = int(m.group(1)), int(m.group(2)), m.group(3)
        if ano:
            data = date(int(ano) + (2000 if len(ano) == 2 else 0), mes, dia)
        else:  # dia/mês: a próxima ocorrência (29/02 pula para o próximo ano bissexto)
            for ano_ in range(hoje.year, hoje.year + 8):
                try:
                    data = date(ano_, mes, dia)
                except ValueError:
                    continue
                if data >= hoje:
                    break
            else:
                raise ValueError
    except ValueError:
        raise ErroComando(f"“{esc(texto)}” não é uma data. Use dia/mês, ex.: <code>até 15/12</code>") from None
    if data < hoje:
        raise ErroComando(f"A validade {data:%d/%m/%Y} já passou.")
    return data


def _listar_cupons(path: Path) -> str:
    cupons = load_config(path).cupons
    linhas = ["🎟️ <b>Cupons cadastrados</b>", ""]
    if not cupons:
        linhas.append("Nenhum ainda.")
    for c in cupons:
        validade = f" · até {date.fromisoformat(c.ate):%d/%m}" if c.ate else ""
        vencido = " ⚠️ <i>vencido</i>" if c.vencido() else ""
        linhas.append(f"• <b>{esc(c.codigo)}</b> · {esc(nome_loja(c.loja))} · {descrever_cupom(c)}{validade}{vencido}")
    linhas += ["", "<i>Os preços dessas lojas passam a ser calculados com o melhor cupom. "
               "Cupons que a própria loja mostra no anúncio (como os da Amazon) entram sozinhos.</i>", "", USO_CUPOM]
    return "\n".join(linhas)


def cmd_cupom(args: str, _db: Storage, path: Path) -> str:
    # "R$ 50" com espaço vira um token só ("R$50")
    partes = re.sub(r"(?i)\bR\$\s+(?=\d)", "R$", args).split()
    if not partes:
        return _listar_cupons(path)
    if normalize(partes[0]) in ("remover", "apagar", "excluir"):
        if len(partes) != 2:
            raise ErroComando("Diga o código. Ex.: <code>/cupom remover PROMO10</code>")
        lojas = remover_cupom(path, partes[1])
        return f"🗑️ Cupom <b>{esc(partes[1].upper())}</b> removido ({esc(', '.join(nome_loja(l) for l in lojas))})."

    # a loja pode ter duas palavras ("mercado livre"): tenta com uma e com duas
    try:
        loja, resto = _chave_loja(partes[0]), partes[1:]
    except ErroComando:
        if len(partes) < 2:
            raise
        loja, resto = _chave_loja(" ".join(partes[:2])), partes[2:]
    if len(resto) < 2:
        raise ErroComando(f"Faltou o desconto ou o código.\n\n{USO_CUPOM}")
    desconto, codigo, extras = resto[0], resto[1], resto[2:]
    pct = valor = minimo = 0.0
    if m := re.fullmatch(r"(\d+(?:[.,]\d+)?)%", desconto):
        pct = float(m.group(1).replace(",", "."))
        if not 0 < pct < 100:
            raise ErroComando("O desconto em % precisa ser entre 0 e 100.")
    else:
        valor = parse_valor(desconto)
    ate = ""
    while extras:
        chave = normalize(extras.pop(0))
        if not extras:
            raise ErroComando(f"Faltou o valor depois de “{esc(chave)}”.\n\n{USO_CUPOM}")
        if chave in ("ate", "validade", "vence"):
            ate = _parse_data(extras.pop(0)).isoformat()
        elif chave in ("min", "minimo", "acima"):
            minimo = parse_valor(extras.pop(0))
        else:
            raise ErroComando(f"Não entendi “{esc(chave)}”.\n\n{USO_CUPOM}")
    cupom = Cupom(loja=loja, codigo=codigo.upper(), pct=pct, valor=valor, minimo=minimo, ate=ate)
    adicionar_cupom(path, cupom)
    validade = f", até {date.fromisoformat(ate):%d/%m}" if ate else ""
    return (f"🎟️ Cupom <b>{esc(cupom.codigo)}</b> cadastrado: {descrever_cupom(cupom)} na "
            f"<b>{esc(nome_loja(loja))}</b>{validade}.\n"
            "<i>A partir da próxima verificação, os preços dessa loja vêm com o desconto (e o alvo é comparado "
            "com o preço já com cupom). O monitor não consegue confirmar se o cupom vale: confira as regras na loja.</i>")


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
    "frequencia": cmd_frequencia, "intervalo": cmd_frequencia,
    "cupom": cmd_cupom, "cupons": cmd_cupom,
    "proximo": cmd_proximo, "quando": cmd_proximo, "horario": cmd_proximo,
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
    botao = update.get("callback_query")  # toque num botão de ação de uma mensagem
    msg = (botao.get("message") if botao else update.get("message")) or {}
    texto = botao.get("data") if botao else msg.get("text")
    chat_id = str((msg.get("chat") or {}).get("id", ""))
    if not texto:
        return
    if chat_id != cfg.telegram_chat_id:
        log.warning("Ignorando mensagem de chat não autorizado %s", chat_id)
        return
    if botao:
        answer_callback(cfg.telegram_token, botao.get("id"))
        # o callback_data é o texto de um comando; só os que os botões das mensagens usam
        if not texto.startswith(COMANDOS_DE_BOTAO):
            log.warning("Ignorando botão com comando não permitido: %s", texto[:64])
            return
    log.info("%s recebido: %s", "Botão" if botao else "Comando", texto[:100])

    def enviar(resposta: Resposta) -> None:
        if resposta.foto:
            # legenda tem limite de 1024; cortar HTML no meio faria o Telegram recusar a foto
            cabe = len(resposta.texto) <= LIMITE_LEGENDA
            inline = {"inline_keyboard": resposta.inline} if resposta.inline else None
            send_photo(cfg.telegram_token, cfg.telegram_chat_id, resposta.foto, resposta.texto if cabe else "",
                       reply_markup=inline if cabe else None)
            if cabe:
                return
        if resposta.inline:
            teclado = {"inline_keyboard": resposta.inline}
        elif resposta.botoes:
            teclado = {"keyboard": [[{"text": b}] for b in resposta.botoes], "resize_keyboard": True,
                       "one_time_keyboard": True}
        else:
            teclado = {"remove_keyboard": True}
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
                    "offset": offset, "timeout": 50, "allowed_updates": '["message", "callback_query"]',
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
