"""Mercado Livre via API oficial (opcional).

O site do ML pede login para acesso automatizado e a API de busca exige token.
Crie um app gratuito em https://developers.mercadolivre.com.br/devcenter e coloque
ML_CLIENT_ID e ML_CLIENT_SECRET no .env. Sem essas credenciais a loja é ignorada.
"""
from __future__ import annotations

import logging
import os

import httpx

from ..models import Offer
from .base import limpa, run_cli

log = logging.getLogger(__name__)
LOJA = "Mercado Livre"
API = "https://api.mercadolibre.com"


def _token(client: httpx.Client) -> str | None:
    cid, secret = os.getenv("ML_CLIENT_ID"), os.getenv("ML_CLIENT_SECRET")
    if not cid or not secret:
        return None
    r = client.post(f"{API}/oauth/token", data={
        "grant_type": "client_credentials", "client_id": cid, "client_secret": secret,
    })
    r.raise_for_status()
    return r.json()["access_token"]


def buscar(termo: str) -> list[Offer]:
    with httpx.Client(timeout=30) as client:
        token = _token(client)
        if not token:
            log.info("Mercado Livre ignorado: ML_CLIENT_ID/ML_CLIENT_SECRET não definidos no .env")
            return []
        r = client.get(
            f"{API}/sites/MLB/search",
            params={"q": termo, "condition": "new", "limit": 50},
            headers={"Authorization": f"Bearer {token}"},
        )
        r.raise_for_status()
        ofertas = []
        for it in r.json().get("results", []):
            if it.get("condition") != "new" or not it.get("price"):
                continue
            inst = it.get("installments") or {}
            sem_juros = bool(inst.get("quantity")) and inst.get("rate", 1) == 0  # rate 0 = sem juros
            ofertas.append(Offer(
                loja=LOJA,
                titulo=limpa(it["title"]),
                preco_pix=float(it["price"]),
                preco_parcelado=round(inst["quantity"] * inst["amount"], 2) if sem_juros else None,
                parcelas=int(inst["quantity"]) if sem_juros else None,
                url=it.get("permalink", ""),
                vendedor=(it.get("seller") or {}).get("nickname"),
            ))
        return ofertas


if __name__ == "__main__":
    run_cli(buscar)
