"""Amazon.com.br: precisa de navegador (Playwright) porque recusa requisições simples."""
from __future__ import annotations

import logging
import re
from urllib.parse import quote_plus

from selectolax.lexbor import LexborHTMLParser

from ..models import Offer
from .base import baixar_com_navegador, limpa, parse_brl, parse_parcelamento, run_cli

log = logging.getLogger(__name__)
LOJA = "Amazon"
CARTAO = 'div[data-component-type="s-search-result"]'


def parse(html: str) -> list[Offer]:
    tree = LexborHTMLParser(html)
    vistos: dict[str, Offer] = {}
    for r in tree.css(CARTAO):
        asin = r.attributes.get("data-asin")
        h2 = r.css_first("h2")
        preco_el = r.css_first(".a-price:not(.a-text-price) .a-offscreen")
        if not asin or not h2 or not preco_el:
            continue
        preco_pix = parse_brl(preco_el.text())
        if preco_pix is None:
            continue
        # o preço em destaque é o à vista; o parcelado vem em "em até 12x de R$ 152,24 sem juros"
        texto = r.text()
        parc = parse_parcelamento(texto) if "sem juros" in texto else None
        pct = re.search(r"Cupom de (\d+(?:,\d+)?)\s*% de desconto", texto)
        valor = re.search(r"Cupom de R\$\s*([\d.]+,\d{2}) off", texto)
        oferta = Offer(
            loja=LOJA,
            titulo=limpa(h2.text()),
            url=f"https://www.amazon.com.br/dp/{asin}",
            preco_pix=preco_pix,
            preco_parcelado=round(parc[0] * parc[1], 2) if parc else None,
            parcelas=parc[0] if parc else None,
            cupom=limpa(pct.group(0) if pct else valor.group(0)) if (pct or valor) else None,
            cupom_pct=float(pct.group(1).replace(",", ".")) if pct else None,
            cupom_valor=parse_brl(valor.group(1)) if valor and not pct else None,
        )
        # o mesmo ASIN pode aparecer como patrocinado e orgânico
        if asin not in vistos or oferta.preco_pix < vistos[asin].preco_pix:
            vistos[asin] = oferta
    return list(vistos.values())


def buscar(termo: str) -> list[Offer]:
    return parse(baixar_com_navegador(f"https://www.amazon.com.br/s?k={quote_plus(termo)}", esperar=CARTAO))


if __name__ == "__main__":
    run_cli(buscar)
