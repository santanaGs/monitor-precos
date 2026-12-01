from __future__ import annotations

import atexit
import re

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "pt-BR,pt;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


class LojaDesativada(Exception):
    """A loja não está configurada (ex.: faltam credenciais). Não é erro: o monitor só a ignora."""


def http_client() -> httpx.Client:
    return httpx.Client(headers=HEADERS, follow_redirects=True, timeout=30)


# Lojas que só mostram os produtos depois do JavaScript usam um Chromium comum (sem nenhum disfarce).
# Um único navegador por execução, reaproveitado por todas as buscas: abrir o Chromium leva segundos.
_navegador = None


def baixar_com_navegador(url: str, esperar: str) -> str:
    """HTML da página depois que o seletor `esperar` (os cartões de produto) aparece."""
    global _navegador
    if _navegador is None:
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        _navegador = (pw, pw.chromium.launch(headless=True))
    page = _navegador[1].new_page(user_agent=USER_AGENT, locale="pt-BR", viewport={"width": 1366, "height": 900})
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_selector(esperar, timeout=20000)
        return page.content()
    finally:
        page.close()


def fechar_navegador() -> None:
    global _navegador
    if _navegador:
        pw, browser = _navegador
        _navegador = None
        browser.close()
        pw.stop()


atexit.register(fechar_navegador)  # não faz nada se o navegador não foi aberto


def parse_brl(texto: str) -> float | None:
    """'R$ 2.137,50' -> 2137.5"""
    m = re.search(r"\d{1,3}(?:\.\d{3})+(?:,\d{2})?|\d+(?:,\d{2})?", texto.replace("\xa0", " "))
    if not m:
        return None
    return float(m.group(0).replace(".", "").replace(",", "."))


def parse_parcelamento(texto: str) -> tuple[int, float] | None:
    """'em até 12x de R$ 152,24 sem juros' -> (12, 152.24)"""
    m = re.search(r"(\d{1,2})\s*x\s*de\s*R\$\s*([\d.]+,\d{2})", texto.replace("\xa0", " "), re.I)
    if not m:
        return None
    return int(m.group(1)), parse_brl(m.group(2))


def limpa(texto: str) -> str:
    return re.sub(r"\s+", " ", texto.replace("�", "")).strip()


def run_cli(buscar) -> None:
    """Modo de teste: `python -m monitor.scrapers.<loja>` imprime as ofertas encontradas."""
    import logging
    import sys

    from ..config import load_config
    from ..filters import preco_valido

    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    for produto in load_config().produtos:
        try:
            ofertas = buscar(produto.busca)
        except LojaDesativada as e:
            print(f"Loja desativada: {e}")
            return
        print(f"\n=== {produto.nome} ({produto.descricao_preco}): {len(ofertas)} ofertas brutas")
        for o in sorted(ofertas, key=lambda o: o.preco_por_tipo(produto.tipo_preco) or 0):
            print(("OK   " if preco_valido(o, produto) is not None else "skip ") + str(o))
