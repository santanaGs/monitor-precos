import shutil
from datetime import datetime, timedelta

import pytest

from monitor import bot
from monitor.config import ROOT, load_config
from monitor.models import Offer
from monitor.storage import Storage

from .test_mensagens import html_ok


@pytest.fixture
def cfg_path(tmp_path):
    """Cópia do config.toml do repositório, com um produto extra de nome parecido."""
    path = tmp_path / "config.toml"
    shutil.copyfile(ROOT / "config.toml", path)
    with open(path, "a", encoding="utf-8") as f:
        f.write('\n[[produtos]]\nnome = "Teste & Cia"\nbusca = "teste"\npreco_alvo = 50.0\n'
                'obrigatorias = ["teste"]\n')
    return path


@pytest.fixture
def db(tmp_path):
    s = Storage(tmp_path / "precos.db")
    yield s
    s.close()


def nomes(path):
    return [p.nome for p in load_config(path).produtos]


def test_ajuda_e_desconhecido(db, cfg_path):
    for texto in ("/ajuda", "/start", "/ajuda@MeuBot_bot", "/xyz", "oi"):
        html_ok(bot.responder(texto, db, cfg_path))
    assert "/precos" in bot.responder("/ajuda", db, cfg_path)


def test_alvo_muda_config_preservando_comentarios(db, cfg_path):
    antes = cfg_path.read_text(encoding="utf-8")
    resposta = bot.responder("/alvo gta 280,50", db, cfg_path)
    html_ok(resposta)
    assert "R$ 280,50" in resposta
    gta = next(p for p in load_config(cfg_path).produtos if p.nome.startswith("GTA"))
    assert gta.preco_alvo == 280.50
    depois = cfg_path.read_text(encoding="utf-8")
    assert depois.count("#") == antes.count("#")
    assert cfg_path.with_suffix(".toml.bak").read_text(encoding="utf-8") == antes


def test_alvo_sem_valor_lista_alvos(db, cfg_path):
    resposta = bot.responder("/alvo", db, cfg_path)
    html_ok(resposta)
    assert "Alvos atuais" in resposta and "Teste &amp; Cia" in resposta


@pytest.mark.parametrize("comando", ["/alvo gta abc", "/alvo gta 0", "/alvo playstation 300", "/remover"])
def test_erros_nao_mudam_config(db, cfg_path, comando):
    antes = cfg_path.read_text(encoding="utf-8")
    html_ok(bot.responder(comando, db, cfg_path))
    assert cfg_path.read_text(encoding="utf-8") == antes


def test_produto_ambiguo(db, cfg_path):
    resposta = bot.responder("/remover t", db, cfg_path)  # "t" está em vários nomes
    html_ok(resposta)
    assert "Mais de um" in resposta
    assert len(nomes(cfg_path)) == 3


def test_remover(db, cfg_path):
    html_ok(bot.responder("/remover cia", db, cfg_path))
    assert nomes(cfg_path) == ["Nintendo Switch OLED", "GTA 6 (PS5, mídia física)"]
    bot.responder("/remover gta", db, cfg_path)
    resposta = bot.responder("/remover switch", db, cfg_path)  # último produto fica
    assert "único produto" in resposta
    assert nomes(cfg_path) == ["Nintendo Switch OLED"]


def test_pausar_e_retomar(db, cfg_path):
    html_ok(bot.responder("/pausar 2d", db, cfg_path))
    ate = db.pausado_ate()
    assert ate and timedelta(days=1, hours=23) < ate - datetime.now() <= timedelta(days=2)
    assert "pausados" in bot.responder("/precos", db, cfg_path)
    assert "de volta" in bot.responder("/retomar", db, cfg_path)
    assert db.pausado_ate() is None
    assert "já estavam" in bot.responder("/retomar", db, cfg_path)
    assert "⚠️" in bot.responder("/pausar amanha", db, cfg_path)


def test_precos_usa_ultima_coleta(db, cfg_path):
    velho = datetime.now() - timedelta(hours=3)
    db.salvar([Offer(loja="Amazon", titulo="t", url="https://a/1", preco_pix=250.0, preco=250.0,
                     produto="GTA 6 (PS5, mídia física)", coletado_em=velho)])
    db.salvar([Offer(loja="Amazon", titulo="t", url="https://a/2", preco_pix=417.57, preco=417.57,
                     produto="GTA 6 (PS5, mídia física)")])
    resposta = bot.responder("/precos", db, cfg_path)
    html_ok(resposta)
    assert "R$ 417,57" in resposta  # preço atual, não o mínimo de 3h atrás
    assert "Menor já visto: R$ 250,00" in resposta
    assert "Ainda não foi coletado" in resposta  # Switch e Teste sem dados neste banco


@pytest.mark.parametrize("texto,valor", [("280", 280.0), ("280,50", 280.5), ("R$ 1.600", 1600.0),
                                         ("1600.00", 1600.0), ("1.600,99", 1600.99)])
def test_parse_valor(texto, valor):
    assert bot.parse_valor(texto) == valor


def test_monitor_respeita_pausa(tmp_path, monkeypatch, gta):
    """Pausado: o monitor coleta e grava, mas não envia nem marca alertas como enviados."""
    from monitor import main
    from monitor.config import Config

    enviados = []
    monkeypatch.setattr(main, "send_telegram", lambda *a, **k: enviados.append(a[2]) or True)
    barato = Offer(loja="Amazon", titulo="t", url="https://a/1", preco_pix=200.0, preco=200.0, produto=gta.nome)
    monkeypatch.setattr(main, "coletar", lambda produto, lojas: ([barato], []))
    cfg = Config(produtos=[gta], lojas=[], resumo_diario=False, telegram_token="x", telegram_chat_id="1",
                 db_path=tmp_path / "p.db")

    s = Storage(cfg.db_path)
    s.pausar(datetime.now() + timedelta(hours=1))
    s.close()
    main.executar(cfg, dry_run=False)
    assert enviados == []

    s = Storage(cfg.db_path)
    assert s.menor_preco_historico(gta.nome) == 200.0  # gravou mesmo pausado
    s.pausar(None)
    s.close()
    main.executar(cfg, dry_run=False)
    assert any("ABAIXO DO ALVO" in t for t in enviados)  # depois da pausa o alerta sai
