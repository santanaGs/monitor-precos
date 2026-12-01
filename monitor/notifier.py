from __future__ import annotations

import html
import logging

import httpx

log = logging.getLogger(__name__)


def fmt_brl(valor: float) -> str:
    return "R$ " + f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def send_telegram(
    token: str | None, chat_id: str | None, texto: str, dry_run: bool = False, preview: bool = False
) -> bool:
    """Envia em HTML. `preview=True` deixa o Telegram mostrar a prévia (foto) do primeiro link."""
    if dry_run or not token or not chat_id:
        motivo = "dry-run" if dry_run else "Telegram não configurado no .env"
        log.info("[%s] mensagem não enviada:\n%s", motivo, texto)
        return False
    r = httpx.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={
            "chat_id": chat_id,
            "text": texto,
            "parse_mode": "HTML",
            "disable_web_page_preview": "false" if preview else "true",
        },
        timeout=20,
    )
    if r.status_code != 200:
        log.error("Falha ao enviar Telegram (%s): %s", r.status_code, r.text[:300])
        return False
    return True


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def link(url: str, texto: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{esc(texto)}</a>'
