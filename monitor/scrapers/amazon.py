"""Amazon.com.br: precisa de navegador (Playwright) porque recusa requisições simples."""
from __future__ import annotations

import atexit
import logging
from urllib.parse import quote_plus

from selectolax.lexbor import LexborHTMLParser

from ..models import Offer
from .base import USER_AGENT, limpa, parse_brl, parse_parcelamento, run_cli

log = logging.getLogger(__name__)
LOJA = "Amazon"

# Um único navegador por execução, reaproveitado por todas as buscas (abrir o Chromium leva segundos)
_navegador = None


def _abrir_navegador():
    global _navegador
    if _navegador is None:
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        _navegador = (pw, pw.chromium.launch(headless=True))
        atexit.register(_fechar_navegador)
    return _navegador[1]


def _fechar_navegador() -> None:
    global _navegador
    if _navegador:
        pw, browser = _navegador
        _navegador = None
        browser.close()
        pw.stop()


def _baixar_html(url: str) -> str:
    page = _abrir_navegador().new_page(user_agent=USER_AGENT, locale="pt-BR", viewport={"width": 1366, "height": 900})
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_selector('div[data-component-type="s-search-result"]', timeout=20000)
        return page.content()
    finally:
        page.close()


def parse(html: str) -> list[Offer]:
    tree = LexborHTMLParser(html)
    vistos: dict[str, Offer] = {}
    for r in tree.css('div[data-component-type="s-search-result"]'):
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
        oferta = Offer(
            loja=LOJA,
            titulo=limpa(h2.text()),
            url=f"https://www.amazon.com.br/dp/{asin}",
            preco_pix=preco_pix,
            preco_parcelado=round(parc[0] * parc[1], 2) if parc else None,
            parcelas=parc[0] if parc else None,
        )
        # o mesmo ASIN pode aparecer como patrocinado e orgânico
        if asin not in vistos or oferta.preco_pix < vistos[asin].preco_pix:
            vistos[asin] = oferta
    return list(vistos.values())


def buscar(termo: str) -> list[Offer]:
    return parse(_baixar_html(f"https://www.amazon.com.br/s?k={quote_plus(termo)}"))


if __name__ == "__main__":
    run_cli(buscar)
