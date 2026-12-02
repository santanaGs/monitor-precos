"""Aplica cupons de desconto: os que a loja mostra no anúncio e os cadastrados pelo usuário (/cupom)."""
from __future__ import annotations

from dataclasses import replace
from datetime import date

from .config import Cupom
from .models import Offer
from .notifier import fmt_brl
from .scrapers import nome_loja


def _fmt_pct(pct: float) -> str:
    return f"{pct:g}%".replace(".", ",")


def descrever(c: Cupom) -> str:
    """'10%' ou 'R$ 50,00', com o mínimo, se houver."""
    texto = _fmt_pct(c.pct) if c.pct else fmt_brl(c.valor)
    return texto + (f" acima de {fmt_brl(c.minimo)}" if c.minimo else "")


def _desconto(preco: float, pct: float | None, valor: float | None) -> float:
    d = preco * pct / 100 if pct else (valor or 0.0)
    return min(d, preco)


def candidatos(o: Offer, preco: float, cupons: list[Cupom], hoje: date | None = None) -> list[tuple[float, str]]:
    """(desconto em R$, descrição) de cada cupom que vale para esta oferta."""
    lista = []
    if o.cupom_pct or o.cupom_valor:
        desc = _fmt_pct(o.cupom_pct) if o.cupom_pct else fmt_brl(o.cupom_valor)
        lista.append((_desconto(preco, o.cupom_pct, o.cupom_valor), f"cupom de {desc} da {o.loja}"))
    for c in cupons:
        if nome_loja(c.loja) == o.loja and not c.vencido(hoje) and preco >= c.minimo:
            lista.append((_desconto(preco, c.pct, c.valor), f"cupom {c.codigo} ({descrever(c)})"))
    return lista


def aplicar(o: Offer, cupons: list[Cupom], hoje: date | None = None) -> Offer:
    """Aplica o cupom que dá mais desconto em `o.preco` (cupons não se acumulam)."""
    opcoes = candidatos(o, o.preco, cupons, hoje)
    if not opcoes:
        return o
    desconto, descricao = max(opcoes)
    if desconto < 0.01:
        return o
    return replace(o, preco=round(o.preco - desconto, 2), preco_sem_cupom=o.preco, cupom_usado=descricao)
