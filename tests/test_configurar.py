from monitor.configurar import TOKEN_VALIDO, escrever_env, ler_env


def test_escrever_env_mantem_credenciais_do_mercado_livre(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=velho\nTELEGRAM_CHAT_ID=1\n# comentario=ignorado\n"
                   "ML_CLIENT_ID=abc\nML_CLIENT_SECRET=xyz\n", encoding="utf-8")
    escrever_env(env, "123:novo", "999")
    assert ler_env(env) == {"TELEGRAM_BOT_TOKEN": "123:novo", "TELEGRAM_CHAT_ID": "999",
                            "ML_CLIENT_ID": "abc", "ML_CLIENT_SECRET": "xyz"}


def test_escrever_env_do_zero(tmp_path):
    env = tmp_path / ".env"
    escrever_env(env, "123:novo", "999")
    assert ler_env(env)["ML_CLIENT_ID"] == ""


def test_formato_do_token():
    assert TOKEN_VALIDO.match("123456789:AAH" + "x" * 32)
    assert not TOKEN_VALIDO.match("123456789")
    assert not TOKEN_VALIDO.match("https://t.me/meu_bot")
