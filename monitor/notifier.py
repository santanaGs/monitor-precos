from __future__ import annotations

import html
import json
import logging

import httpx

log = logging.getLogger(__name__)


def fmt_brl(valor: float) -> str:
    return "R$ " + f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def send_telegram(
    token: str | None, chat_id: str | None, texto: str, dry_run: bool = False, preview: bool = False,
    reply_markup: dict | None = None,
) -> bool:
    """Envia em HTML. `preview=True` deixa o Telegram mostrar a prévia (foto) do primeiro link;
    `reply_markup` é o teclado de botões (formato da Bot API)."""
    if dry_run or not token or not chat_id:
        motivo = "dry-run" if dry_run else "Telegram não configurado no .env"
        log.info("[%s] mensagem não enviada:\n%s", motivo, texto)
        return False
    dados = {
        "chat_id": chat_id,
        "text": texto,
        "parse_mode": "HTML",
        "disable_web_page_preview": "false" if preview else "true",
    }
    if reply_markup:
        dados["reply_markup"] = json.dumps(reply_markup)
    return _chamar_api(token, "sendMessage", data=dados, timeout=20)


def send_photo(token: str | None, chat_id: str | None, png: bytes, legenda: str = "",
               reply_markup: dict | None = None) -> bool:
    """Envia uma imagem com legenda em HTML (máx. 1024 caracteres)."""
    if not token or not chat_id:
        log.info("Telegram não configurado no .env; imagem não enviada")
        return False
    dados = {"chat_id": chat_id, "caption": legenda, "parse_mode": "HTML"}
    if reply_markup:
        dados["reply_markup"] = json.dumps(reply_markup)
    return _chamar_api(
        token, "sendPhoto",
        data=dados,
        files={"photo": ("grafico.png", png, "image/png")},
        timeout=60,
    )


def answer_callback(token: str | None, callback_id: str | None) -> bool:
    """Confirma o toque num botão de ação (senão o Telegram fica mostrando "carregando" nele)."""
    if not token or not callback_id:
        return False
    return _chamar_api(token, "answerCallbackQuery", data={"callback_query_id": callback_id}, timeout=10)


def _chamar_api(token: str, metodo: str, **kwargs) -> bool:
    """POST na Bot API. Nunca lança: uma falha de rede não pode derrubar o monitor no meio da rodada.
    (A URL contém o token, então o erro é logado sem ela.)"""
    try:
        r = httpx.post(f"https://api.telegram.org/bot{token}/{metodo}", **kwargs)
    except httpx.HTTPError as e:
        log.error("Falha de rede no Telegram (%s): %s", metodo, type(e).__name__)
        return False
    if r.status_code != 200:
        log.error("Telegram recusou %s (%s): %s", metodo, r.status_code, r.text[:300])
        return False
    return True


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def link(url: str, texto: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{esc(texto)}</a>'
