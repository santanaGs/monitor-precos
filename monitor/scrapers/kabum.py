"""Kabum: os resultados vêm no JSON __NEXT_DATA__ da página de busca (sem precisar de navegador)."""
from __future__ import annotations

import json
import logging
import re

from ..models import Offer
from .base import http_client, limpa, parse_parcelamento, run_cli

log = logging.getLogger(__name__)
LOJA = "Kabum"


def buscar(termo: str, paginas: int = 2) -> list[Offer]:
    slug = re.sub(r"\s+", "-", termo.strip().lower())
    ofertas: list[Offer] = []
    with http_client() as client:
        for pagina in range(1, paginas + 1):
            r = client.get(f"https://www.kabum.com.br/busca/{slug}", params={"page_number": pagina})
            r.raise_for_status()
            html = r.content.decode("utf-8", errors="replace")
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
            if not m:
                raise RuntimeError("__NEXT_DATA__ não encontrado (layout da Kabum mudou?)")
            data = json.loads(m.group(1))["props"]["pageProps"]["data"]
            if isinstance(data, str):
                data = json.loads(data)
            catalogo = data["catalogServer"]
            for it in catalogo["data"]:
                if not it.get("available") or (it.get("flags") or {}).get("isOpenbox"):
                    continue
                # price = preço parcelado sem juros; priceWithDiscount = à vista (PIX)
                preco = it.get("price")
                parc = parse_parcelamento(it.get("maxInstallment") or "")
                if not preco or not parc:
                    continue
                n, valor = parc
                if n * valor > preco * 1.01:  # parcelas somam mais que o preço: tem juros
                    log.debug("Parcelamento com juros, ignorado: %s", it["name"])
                    continue
                ofertas.append(Offer(
                    loja=LOJA,
                    titulo=limpa(it["name"]),
                    preco=float(preco),
                    parcelas=n,
                    preco_pix=float(it.get("priceWithDiscount") or preco),
                    url=f"https://www.kabum.com.br/produto/{it['code']}/{it.get('friendlyName', '')}",
                    vendedor=it.get("sellerName"),
                ))
            if not (catalogo.get("pagination") or {}).get("next"):
                break
    return ofertas


if __name__ == "__main__":
    run_cli(buscar)
