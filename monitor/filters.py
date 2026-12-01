from __future__ import annotations

import re
import unicodedata


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text.lower()).strip()


def _has_term(title: str, term: str) -> bool:
    term = normalize(term)
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", title) is not None


def _tem_obrigatoria(title: str, regra: str | list[str]) -> bool:
    """Uma regra é um termo, ou uma lista de alternativas (basta uma)."""
    alternativas = [regra] if isinstance(regra, str) else regra
    return any(_has_term(title, t) for t in alternativas)


def titulo_valido(titulo: str, obrigatorias: list, proibidas: list[str]) -> bool:
    t = normalize(titulo)
    if not all(_tem_obrigatoria(t, r) for r in obrigatorias):
        return False
    return not any(_has_term(t, w) for w in proibidas)


def oferta_valida(titulo: str, preco: float | None, produto) -> bool:
    if preco is None or not (produto.preco_min <= preco <= produto.preco_max):
        return False
    return titulo_valido(titulo, produto.obrigatorias, produto.proibidas)


def preco_valido(oferta, produto) -> float | None:
    """O preço da oferta no tipo do produto (à vista ou parcelado), ou None se ela não serve para o produto."""
    preco = oferta.preco_por_tipo(produto.tipo_preco)
    return preco if oferta_valida(oferta.titulo, preco, produto) else None
