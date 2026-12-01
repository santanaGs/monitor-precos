from __future__ import annotations

import re
import unicodedata

from .models import Offer


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text.lower()).strip()


def _has_term(title: str, term: str) -> bool:
    term = normalize(term)
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", title) is not None


def is_switch_oled(
    titulo: str,
    preco: float,
    obrigatorias: list[str],
    proibidas: list[str],
    preco_min: float,
    preco_max: float,
) -> bool:
    t = normalize(titulo)
    if not all(_has_term(t, w) for w in obrigatorias):
        return False
    if any(_has_term(t, w) for w in proibidas):
        return False
    return preco_min <= preco <= preco_max


def filter_offers(offers: list[Offer], cfg) -> list[Offer]:
    return [
        o for o in offers
        if is_switch_oled(o.titulo, o.preco, cfg.obrigatorias, cfg.proibidas, cfg.preco_min, cfg.preco_max)
    ]
