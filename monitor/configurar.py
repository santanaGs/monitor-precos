"""Configuração do Telegram, passo a passo (usada pelo instalar.bat).

Pede o token do BotFather, descobre o chat_id sozinho (basta mandar /start para o bot),
grava o .env e manda uma mensagem de teste.

Uso:
    python -m monitor.configurar
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import httpx

from .config import ROOT

ENV = ROOT / ".env"
ESPERA_MAX = 180  # segundos aguardando o /start
TOKEN_VALIDO = re.compile(r"^\d+:[A-Za-z0-9_-]{30,}$")


def ler_env(path: Path) -> dict[str, str]:
    valores = {}
    if path.exists():
        for linha in path.read_text(encoding="utf-8").splitlines():
            if "=" in linha and not linha.lstrip().startswith("#"):
                chave, valor = linha.split("=", 1)
                valores[chave.strip()] = valor.strip()
    return valores


def escrever_env(path: Path, token: str, chat_id: str) -> None:
    """Grava o .env, mantendo as credenciais opcionais do Mercado Livre que já existirem."""
    antigos = ler_env(path)
    path.write_text(
        f"TELEGRAM_BOT_TOKEN={token}\n"
        f"TELEGRAM_CHAT_ID={chat_id}\n\n"
        "# Opcional: credenciais de um app gratuito em https://developers.mercadolivre.com.br/devcenter\n"
        f"ML_CLIENT_ID={antigos.get('ML_CLIENT_ID', '')}\n"
        f"ML_CLIENT_SECRET={antigos.get('ML_CLIENT_SECRET', '')}\n",
        encoding="utf-8",
    )


def _api(token: str, metodo: str, **params) -> dict:
    r = httpx.post(f"https://api.telegram.org/bot{token}/{metodo}", data=params, timeout=40)
    dados = r.json()
    if r.status_code == 409:
        raise RuntimeError("O bot já está rodando e lendo as mensagens. Feche-o e tente de novo "
                           "(Gerenciador de Tarefas > pythonw.exe).")
    if not dados.get("ok"):
        raise RuntimeError(dados.get("description", f"erro {r.status_code}"))
    return dados["result"]


def pedir_token() -> tuple[str, str]:
    print("\n1) No Telegram, abra o @BotFather, mande /newbot e siga as instruções.")
    print("   No final ele mostra um token parecido com 123456789:AAH...\n")
    while True:
        token = input("   Cole o token aqui e aperte Enter: ").strip()
        if not TOKEN_VALIDO.match(token):
            print("   Isso não parece um token. Copie a linha inteira que o BotFather mandou.\n")
            continue
        try:
            bot = _api(token, "getMe")
        except (RuntimeError, httpx.HTTPError) as e:
            print(f"   O Telegram recusou esse token ({e}). Confira e cole de novo.\n")
            continue
        return token, bot["username"]


def esperar_chat(token: str, usuario_bot: str) -> tuple[str, str]:
    print(f"\n2) Agora abra o seu bot no Telegram: https://t.me/{usuario_bot}")
    print("   Toque em INICIAR (ou mande /start). Estou aguardando...")
    # descarta mensagens antigas para não pegar o chat de outra pessoa que falou com o bot antes
    antigas = _api(token, "getUpdates", timeout=0)
    offset = antigas[-1]["update_id"] + 1 if antigas else 0
    limite = time.monotonic() + ESPERA_MAX
    while time.monotonic() < limite:
        for update in _api(token, "getUpdates", offset=offset, timeout=25, allowed_updates='["message"]'):
            offset = update["update_id"] + 1
            chat = (update.get("message") or {}).get("chat") or {}
            if chat.get("type") == "private":
                _api(token, "getUpdates", offset=offset, timeout=0)  # marca como lida
                return str(chat["id"]), chat.get("first_name", "")
    raise RuntimeError("Não recebi nenhuma mensagem em 3 minutos. Rode o instalador de novo.")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    print("=" * 60 + "\n  Configuração do Telegram\n" + "=" * 60)
    atual = ler_env(ENV)
    if atual.get("TELEGRAM_BOT_TOKEN") and atual.get("TELEGRAM_CHAT_ID"):
        if input("\nO Telegram já está configurado. Configurar de novo? (s/N) ").strip().lower() != "s":
            return 0
    try:
        token, usuario_bot = pedir_token()
        chat_id, nome = esperar_chat(token, usuario_bot)
    except (RuntimeError, httpx.HTTPError) as e:
        print(f"\n[ERRO] {e}")
        return 1
    escrever_env(ENV, token, chat_id)
    _api(token, "sendMessage", chat_id=chat_id,
         text="✅ Tudo certo! Este chat vai receber os alertas de preço. Mande /ajuda para ver os comandos.")
    print(f"\n   Pronto{', ' + nome if nome else ''}! Mandei uma mensagem de teste no Telegram.")
    print("   (O token fica só no arquivo .env deste computador.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
