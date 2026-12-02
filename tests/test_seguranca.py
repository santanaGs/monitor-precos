import logging

import httpx
import pytest

from monitor import bot, notifier
from monitor.main import FormatterSemSegredos
from monitor.novo_produto import MAX_NOME, ConversaAdd

TOKEN = "1234567890:AAH" + "x" * 30


def _formatar(msg, *args, exc=None):
    fmt = FormatterSemSegredos("%(message)s")
    record = logging.LogRecord("t", logging.ERROR, "", 0, msg, args, exc)
    return fmt.format(record)


def test_log_nao_mostra_token(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("ML_CLIENT_SECRET", "segredo-do-ml-123")
    erro = httpx.Response(502, request=httpx.Request("GET", f"https://api.telegram.org/bot{TOKEN}/getUpdates"))
    try:
        erro.raise_for_status()
    except httpx.HTTPError as e:
        import sys
        texto = _formatar("falhou: %s", e, exc=sys.exc_info())
    assert TOKEN not in texto and "bot<TOKEN>" in texto
    assert "segredo-do-ml-123" not in _formatar("client_secret=segredo-do-ml-123")


def test_envio_nao_derruba_o_monitor_sem_internet(monkeypatch, caplog):
    def sem_rede(*a, **k):
        raise httpx.ConnectError("falhou", request=httpx.Request("POST", f"https://api.telegram.org/bot{TOKEN}/x"))
    monkeypatch.setattr(httpx, "post", sem_rede)
    with caplog.at_level(logging.ERROR):
        assert notifier.send_telegram(TOKEN, "1", "oi") is False
        assert notifier.send_photo(TOKEN, "1", b"png", "legenda") is False
    assert TOKEN not in caplog.text and "ConnectError" in caplog.text


def test_bot_ignora_outros_chats(monkeypatch):
    chamadas = []
    monkeypatch.setattr(bot, "responder", lambda *a, **k: chamadas.append("responder"))
    monkeypatch.setattr(bot, "send_telegram", lambda *a, **k: chamadas.append("enviar"))

    class Cfg:
        telegram_chat_id = "111"
        telegram_token = TOKEN
        db_path = None

    for update in (
        {"message": {"text": "/remover gta", "chat": {"id": 999}}},  # outra pessoa
        {"message": {"text": "/remover gta", "chat": {}}},           # sem chat
        {"message": {"chat": {"id": 111}}},                          # sem texto (foto, figurinha...)
        {"edited_message": {"text": "/remover gta", "chat": {"id": 111}}},
    ):
        bot._processar(update, Cfg())
    assert chamadas == []


def test_kabum_codifica_o_termo(monkeypatch):
    from monitor.scrapers import kabum
    urls = []

    class Cliente:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def get(self, url, params=None):
            urls.append(url)
            raise RuntimeError("parar aqui")

    monkeypatch.setattr(kabum, "http_client", Cliente)
    with pytest.raises(RuntimeError):
        kabum.buscar("fone c++ ?x=1#a/../b")
    assert urls == ["https://www.kabum.com.br/busca/fone-c%2B%2B-%3Fx%3D1%23a%2F..%2Fb"]


def test_add_limita_tamanho_do_nome(tmp_path):
    c = ConversaAdd(config_path=tmp_path / "config.toml", buscar=lambda t: [])
    assert "muito longo" in c.responder("a" * (MAX_NOME + 1)).texto
    assert c.etapa == "nome"


def test_legenda_longa_vai_em_mensagem_separada(monkeypatch):
    from monitor.novo_produto import Resposta
    enviados = []
    monkeypatch.setattr(bot, "send_photo", lambda tok, chat, png, leg="", **_kw: enviados.append(("foto", leg)))
    monkeypatch.setattr(bot, "send_telegram", lambda tok, chat, txt, **k: enviados.append(("texto", txt)))

    class Cfg:
        telegram_chat_id, telegram_token, db_path = "111", TOKEN, ":memory:"

    for texto, esperado in (("<b>curta</b>", [("foto", "<b>curta</b>")]),
                            ("<b>" + "x" * 1100 + "</b>", [("foto", ""), ("texto", "<b>" + "x" * 1100 + "</b>")])):
        enviados.clear()
        monkeypatch.setattr(bot, "responder", lambda *a, t=texto, **k: Resposta(t, foto=b"png"))
        bot._processar({"message": {"text": "/grafico", "chat": {"id": 111}}}, Cfg())
        assert enviados == esperado
