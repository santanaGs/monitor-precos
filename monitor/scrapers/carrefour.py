"""Carrefour: os cartões de produto já vêm prontos no HTML da busca (sem precisar de navegador).

O parcelamento sem juros do Carrefour vale só nos Cartões Carrefour. Por isso a loja registra
apenas o preço à vista/PIX: "parcelado sem juros", no monitor, quer dizer em qualquer cartão.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import quote

from selectolax.lexbor import LexborHTMLParser

from ..models import Offer
from .base import http_client, limpa, parse_brl, run_cli

log = logging.getLogger(__name__)
LOJA = "Carrefour"
CARTAO = '[data-testid="search-product-card"]'


def parse(html: str) -> list[Offer]:
    ofertas = []
    for card in LexborHTMLParser(html).css(CARTAO):
        titulo, link = card.css_first("h2"), card.css_first("a[href]")
        texto = limpa(card.text(separator=" "))
        # "R$ 1.804,05 à vista no Pix"
        pix = re.search(r"R\$\s*([\d.]+,\d{2})\s*à vista no Pix", texto)
        if not titulo or not link or not pix:
            continue  # sem preço no PIX = indisponível ou layout diferente
        parcelado, parcelas = None, None
        # "R$ 1.899,00 em 15x sem juros" — só se não for exclusivo do cartão da loja
        m = re.search(r"R\$\s*([\d.]+,\d{2})\s*em\s*(\d+)\s*x\s*sem juros(.{0,30})", texto)
        if m and "Carrefour" not in m.group(3):
            parcelado, parcelas = parse_brl(m.group(1)), int(m.group(2))
        ofertas.append(Offer(
            loja=LOJA,
            titulo=limpa(titulo.text()),
            url="https://www.carrefour.com.br" + link.attributes["href"],
            preco_pix=parse_brl(pix.group(1)),
            preco_parcelado=parcelado,
            parcelas=parcelas,
        ))
    return ofertas


def buscar(termo: str) -> list[Offer]:
    with http_client() as client:
        r = client.get(f"https://www.carrefour.com.br/busca/{quote(termo.strip())}")
        r.raise_for_status()
        return parse(r.text)


if __name__ == "__main__":
    run_cli(buscar)
