"""Textos das mensagens do Telegram (HTML)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from .config import Produto
from .models import Offer
from .notifier import esc, fmt_brl, link

MAX_TITULO = 90
# por que o alerta foi disparado: ficou abaixo do preço alvo, ou é um novo menor preço histórico
Motivo = Literal["alvo", "minimo"]


def _titulo(o: Offer) -> str:
    t = o.titulo if len(o.titulo) <= MAX_TITULO else o.titulo[: MAX_TITULO - 1].rstrip() + "…"
    return esc(t)


def _linhas_preco(o: Offer, produto: Produto) -> list[str]:
    """Preço comparado em destaque; o outro tipo de preço logo abaixo, como alternativa."""
    parcelado = (
        f"{fmt_brl(o.preco_parcelado)} em {o.parcelas}x de {fmt_brl(o.valor_parcela)} sem juros"
        if o.preco_parcelado and o.parcelas else None
    )
    pix = f"{fmt_brl(o.preco_pix)} no PIX" if o.preco_pix else None
    if produto.tipo_preco == "parcelado":
        linhas = [f"💳 <b>{parcelado}</b>"]
        if pix and o.preco_pix < (o.preco_sem_cupom or o.preco) - 0.01:
            linhas.append(f"💰 ou {pix}")
    else:
        linhas = [f"💰 <b>{pix}</b>"]
        if parcelado:
            linhas.append(f"💳 ou {parcelado}")
    if o.cupom_usado:
        # o preço da loja vira referência ("sem cupom"); em destaque fica o que você paga com o cupom
        linhas = [f"🎟️ <b>{fmt_brl(o.preco)} com {esc(o.cupom_usado)}</b>"] + [
            l.replace("<b>", "").replace("</b>", "") + " (sem cupom)" for l in linhas
        ]
    elif o.cupom:
        linhas.append(f"🎟️ Anúncio com <i>{esc(o.cupom)}</i> (valor não informado; confira na loja)")
    return linhas


def _status_alvo(preco: float, produto: Produto) -> str:
    dif = preco - produto.preco_alvo
    return f"<b>{fmt_brl(-dif)} abaixo</b> ✅" if dif <= 0 else f"faltam {fmt_brl(dif)}"


def _linha_alvo(preco: float, produto: Produto) -> str:
    return f"🎯 Alvo {fmt_brl(produto.preco_alvo)} · {_status_alvo(preco, produto)}"


def _pct(novo: float, antigo: float) -> str:
    return f"{(novo - antigo) / antigo * 100:+.1f}%".replace(".", ",").replace("-", "−")


def alerta(o: Offer, produto: Produto, motivo: Motivo, menor_anterior: float | None) -> str:
    cabecalho = "🔥 <b>PREÇO ABAIXO DO ALVO!</b>" if motivo == "alvo" else "📉 <b>NOVO MENOR PREÇO</b>"
    linhas = [cabecalho, f"🛒 <b>{esc(produto.nome)}</b>", ""]
    linhas += _linhas_preco(o, produto)
    linhas.append(_linha_alvo(o.preco, produto))
    if menor_anterior:  # o histórico é do preço da loja, sem cupom: compara igual com igual
        base = " da loja, sem cupom" if o.cupom_usado else ""
        linhas.append(f"📊 Menor anterior{base} {fmt_brl(menor_anterior)} "
                      f"({_pct(o.preco_sem_cupom or o.preco, menor_anterior)})")
    loja = f"🏪 {esc(o.loja)}"
    if o.vendedor:
        loja += f" · vendido por {esc(o.vendedor.title())}"
    linhas += ["", loja, f"📦 <i>{_titulo(o)}</i>", "", f"👉 {link(o.url, 'Ver oferta')}"]
    return "\n".join(linhas)


def inicio(o: Offer, produto: Produto) -> str:
    return "\n".join([
        f"✅ <b>Monitorando: {esc(produto.nome)}</b>",
        f"Vou avisar quando o preço {produto.descricao_preco} chegar a {fmt_brl(produto.preco_alvo)}.",
        "",
        "Melhor oferta agora:",
        *_linhas_preco(o, produto),
        _linha_alvo(o.preco, produto),
        f"🏪 {esc(o.loja)}",
        "",
        f"👉 {link(o.url, 'Ver oferta')}",
    ])


Bloco = tuple[Produto, list[tuple], float | None, list[str]]  # ver resumo()
Fotografia = dict[str, dict[str, float]]  # produto -> loja -> menor preço (o que foi enviado da última vez)


def fotografia(blocos: list[Bloco]) -> Fotografia:
    return {p.nome: {loja: round(preco, 2) for loja, preco, *_ in menores} for p, menores, _h, _pr in blocos}


def _variacao(preco: float, antes: float | None) -> str:
    if antes is None:
        return " 🆕"
    dif = round(preco - antes, 2)
    if dif <= -0.01:
        return f" ⬇️ −{fmt_brl(-dif)}"
    if dif >= 0.01:
        return f" ⬆️ +{fmt_brl(dif)}"
    return ""


def resumo(blocos: list[Bloco], titulo: str = "📊 <b>Resumo diário</b>",
           vazio: str = "Nenhuma oferta nas últimas 24h.", anterior: Fotografia | None = None) -> str:
    """blocos: (produto, [(loja, preço, url[, cupom usado]) do mais barato ao mais caro], menor histórico, problemas).
    `anterior`: preços do envio anterior; cada loja ganha ⬇️/⬆️/🆕 em relação a ele."""
    linhas = [f"{titulo} · {datetime.now():%d/%m %H:%M}"]
    for produto, menores, historico, problemas in blocos:
        antes = (anterior or {}).get(produto.nome)  # produto novo (ou sem envio anterior): sem marcações

        def var(loja: str, preco: float, extra: list) -> str:
            cupom = " 🎟️" if extra and extra[0] else ""
            return cupom + (_variacao(preco, antes.get(loja)) if antes is not None else "")

        linhas += ["", f"🛒 <b>{esc(produto.nome)}</b>",
                   f"<i>{produto.descricao_preco} · alvo {fmt_brl(produto.preco_alvo)}</i>"]
        if menores:
            loja, preco, url, *extra = menores[0]
            linhas.append(f"🥇 {link(url, loja)}: <b>{fmt_brl(preco)}</b>{var(loja, preco, extra)}"
                          f" · {_status_alvo(preco, produto)}")
            linhas += [f"▫️ {link(url, loja)}: {fmt_brl(preco)}{var(loja, preco, extra)}"
                       for loja, preco, url, *extra in menores[1:]]
            if any(len(m) > 3 and m[3] for m in menores):
                linhas.append("<i>🎟️ = preço com cupom</i>")
        else:
            linhas.append(vazio)
        if historico:
            base = " (preço da loja, sem cupom)" if any(len(m) > 3 and m[3] for m in menores) else ""
            linhas.append(f"📉 Menor já visto{base}: {fmt_brl(historico)}")
        for p in problemas:
            linhas.append(f"⚠️ {esc(p)}")
    return "\n".join(linhas)


def teste(produtos: list[Produto]) -> str:
    itens = "\n".join(
        f"• {esc(p.nome)}: alvo {fmt_brl(p.preco_alvo)} ({p.descricao_preco})" for p in produtos
    )
    return f"✅ <b>Monitor de preços funcionando!</b>\n\nProdutos monitorados:\n{itens}"


# ---------------------------------------------------------------- botões (inline keyboard do Telegram)

LIMITE_CALLBACK = 64  # bytes de callback_data aceitos pelo Telegram
MAX_BOTOES_PRODUTOS = 8
Teclado = list[list[dict]]


def _cortar_bytes(texto: str, limite: int) -> str:
    return texto.encode("utf-8")[:limite].decode("utf-8", errors="ignore").rstrip()


def comando_botao(comando: str) -> str:
    """O callback_data de um botão de ação é o próprio texto do comando (o bot roda como se fosse digitado)."""
    return _cortar_bytes(comando, LIMITE_CALLBACK)


def botoes_alerta(o: Offer, produto: Produto) -> Teclado:
    return [
        [{"text": "🛒 Ver oferta", "url": o.url}],
        [{"text": "📈 Gráfico", "callback_data": comando_botao(f"/grafico {produto.nome}")},
         {"text": "⏸️ Pausar 24h", "callback_data": comando_botao("/pausar 24h")}],
    ]


def botoes_precos(blocos: list[Bloco]) -> Teclado:
    """Um botão por produto, abrindo a oferta mais barata (a 🥇 da mensagem)."""
    teclado = []
    for produto, menores, _h, _p in blocos:
        if menores and len(teclado) < MAX_BOTOES_PRODUTOS:
            _loja, preco, url, *_ = menores[0]
            nome = produto.nome if len(produto.nome) <= 28 else produto.nome[:27].rstrip() + "…"
            teclado.append([{"text": f"🛒 {nome} · {fmt_brl(preco)}", "url": url}])
    return teclado
