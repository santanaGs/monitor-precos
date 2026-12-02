"""Kabum: os resultados vêm no JSON __NEXT_DATA__ da página de busca (sem precisar de navegador)."""
from __future__ import annotations

import json
import logging
import re
from urllib.parse import quote

from ..models import Offer
from .base import http_client, limpa, parse_parcelamento, run_cli

log = logging.getLogger(__name__)
LOJA = "Kabum"


def _selo_cupom(item: dict) -> str | None:
    """Selo de campanha com cupom (ex.: "CUPOM ESQUENTA"). A busca não mostra o valor do desconto."""
    selos = item.get("stamps")
    for selo in selos if isinstance(selos, list) else [selos]:  # formato não garantido: nunca quebrar a busca
        titulo = selo.get("title") if isinstance(selo, dict) else None
        if isinstance(titulo, str) and "cupom" in titulo.lower():
            return titulo.strip()
    return None


def buscar(termo: str, paginas: int = 2) -> list[Offer]:
    # o termo pode vir do /add: codificar para "?", "#" ou "/" não virarem parte da URL
    slug = quote(re.sub(r"\s+", "-", termo.strip().lower()), safe="-")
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
                if not preco:
                    continue
                parcelado, n = None, None
                parc = parse_parcelamento(it.get("maxInstallment") or "")
                if parc and parc[0] * parc[1] <= preco * 1.01:  # se as parcelas somam mais, tem juros
                    parcelado, n = float(preco), parc[0]
                ofertas.append(Offer(
                    loja=LOJA,
                    titulo=limpa(it["name"]),
                    url=f"https://www.kabum.com.br/produto/{it['code']}/{it.get('friendlyName', '')}",
                    preco_pix=float(it.get("priceWithDiscount") or preco),
                    preco_parcelado=parcelado,
                    parcelas=n,
                    vendedor=it.get("sellerName"),
                    cupom=_selo_cupom(it),
                ))
            if not (catalogo.get("pagination") or {}).get("next"):
                break
    return ofertas


if __name__ == "__main__":
    run_cli(buscar)
