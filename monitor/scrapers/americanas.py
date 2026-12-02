"""Americanas: os produtos só aparecem depois do JavaScript, então usa o navegador (como a Amazon)."""
from __future__ import annotations

import logging
import re
from urllib.parse import quote

from selectolax.lexbor import LexborHTMLParser

from ..models import Offer
from .base import baixar_com_navegador, limpa, parse_brl, parse_parcelamento, run_cli

log = logging.getLogger(__name__)
LOJA = "Americanas"
# cada produto é um link que contém título (h3), preço no Pix e parcelamento
CARTAO = "a[href]:has(h3)"


def parse(html: str) -> list[Offer]:
    ofertas: dict[str, Offer] = {}
    for card in LexborHTMLParser(html).css(CARTAO):
        texto = limpa(card.text(separator=" "))
        pix = re.search(r"R\$\s*([\d.]+,\d{2})\s*no Pix", texto)
        if not pix:
            continue  # sem preço no Pix = indisponível, ou não é um cartão de produto
        # "em 8x de R$ 237,37 sem juros no cartão de credito"
        m = re.search(r"em\s*\d+x\s*de\s*R\$\s*[\d.]+,\d{2}\s*sem juros", texto)
        parc = parse_parcelamento(m.group(0)) if m else None
        cupom = re.search(r"\bcupom\s+([A-Z0-9]{3,20})\b", texto)
        href = card.attributes["href"]
        url = href if href.startswith("http") else "https://www.americanas.com.br" + href
        ofertas[url] = Offer(
            loja=LOJA,
            titulo=limpa(card.css_first("h3").text()),
            url=url,
            preco_pix=parse_brl(pix.group(1)),
            preco_parcelado=round(parc[0] * parc[1], 2) if parc else None,
            parcelas=parc[0] if parc else None,
            cupom=f"cupom {cupom.group(1)}" if cupom else None,
        )
    return list(ofertas.values())


def buscar(termo: str) -> list[Offer]:
    url = f"https://www.americanas.com.br/s?q={quote(termo.strip())}"
    return parse(baixar_com_navegador(url, esperar=CARTAO))


if __name__ == "__main__":
    run_cli(buscar)
