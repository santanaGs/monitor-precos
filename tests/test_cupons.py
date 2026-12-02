from datetime import date, datetime, timedelta

import pytest

from monitor import cupons, mensagens
from monitor.config import Cupom, load_config
from monitor.models import Offer
from monitor.scrapers import amazon, americanas

from .test_bot import _r, cfg_path, db  # noqa: F401 (fixtures)
from .test_mensagens import html_ok


def oferta(loja="Kabum", preco=1000.0, **kw):
    return Offer(loja=loja, titulo="Produto", url="https://x/1", preco_pix=preco, preco=preco, **kw)


def test_aplica_cupom_cadastrado_da_loja():
    c = Cupom(loja="kabum", codigo="PROMO10", pct=10)
    o = cupons.aplicar(oferta(), [c])
    assert o.preco == 900.0 and o.preco_sem_cupom == 1000.0 and "PROMO10" in o.cupom_usado
    assert cupons.aplicar(oferta(loja="Amazon"), [c]).preco == 1000.0  # outra loja: não vale


def test_cupom_vencido_e_minimo():
    vencido = Cupom(loja="kabum", codigo="VELHO", valor=50, ate="2026-01-01")
    assert cupons.aplicar(oferta(), [vencido], hoje=date(2026, 12, 2)).cupom_usado is None
    minimo = Cupom(loja="kabum", codigo="MIN", valor=50, minimo=2000)
    assert cupons.aplicar(oferta(), [minimo]).cupom_usado is None


def test_usa_o_melhor_cupom_sem_acumular():
    loja = oferta(loja="Amazon", cupom="Cupom de 15% de desconto", cupom_pct=15)
    meu = Cupom(loja="amazon", codigo="R100", valor=100)
    o = cupons.aplicar(loja, [meu])
    assert o.preco == 850.0 and "15%" in o.cupom_usado  # 15% (R$ 150) ganha de R$ 100
    o = cupons.aplicar(oferta(loja="Amazon", cupom="x", cupom_valor=10), [meu])
    assert o.preco == 900.0 and "R100" in o.cupom_usado


def test_cupom_invalido():
    with pytest.raises(ValueError):
        Cupom(loja="kabum", codigo="X", pct=10, valor=5)
    with pytest.raises(ValueError):
        Cupom(loja="kabum", codigo="X")


def test_amazon_le_cupom():
    html = """<div data-component-type="s-search-result" data-asin="B1"><h2>Console</h2>
      <span class="a-price"><span class="a-offscreen">R$ 1.000,00</span></span>
      <span>Você paga R$ 850,00 Cupom de 15% de desconto aplicado</span></div>
      <div data-component-type="s-search-result" data-asin="B2"><h2>Mouse</h2>
      <span class="a-price"><span class="a-offscreen">R$ 300,00</span></span>
      <span>Cupom de R$ 10,00 off disponível</span></div>"""
    o1, o2 = amazon.parse(html)
    assert o1.cupom_pct == 15 and o1.cupom_valor is None
    assert o2.cupom_valor == 10 and o2.cupom_pct is None and "R$ 10,00" in o2.cupom


def test_americanas_le_selo_de_cupom():
    html = """<a href="/produto/1"><h3>Mouse</h3> R$ 300,00 no Pix em 7x de R$ 50,00 sem juros
              no cartão de credito cupom BLACK</a>"""
    (o,) = americanas.parse(html)
    assert o.cupom == "cupom BLACK" and o.cupom_pct is None


def test_mensagem_com_cupom(gta):
    o = cupons.aplicar(oferta(loja="Kabum", preco=320.0), [Cupom(loja="kabum", codigo="GTA20", valor=20)])
    msg = mensagens.alerta(o, gta, "alvo", None)
    html_ok(msg)
    assert "R$ 300,00 com cupom GTA20" in msg and "(sem cupom)" in msg
    msg = mensagens.inicio(oferta(loja="Kabum", preco=320.0, cupom="CUPOM ESQUENTA"), gta)
    html_ok(msg)
    assert "CUPOM ESQUENTA" in msg and "confira na loja" in msg
    resumo = mensagens.resumo([(gta, [("Kabum", 300.0, "https://k/1", "cupom GTA20")], None, [])])
    html_ok(resumo)
    assert "🎟️" in resumo and "preço com cupom" in resumo


def test_comando_cupom(db, cfg_path):  # noqa: F811
    assert "Nenhum ainda" in _r("/cupom", db, cfg_path)
    texto = _r("/cupom kabum 10% promo10 até 15/12/2030 min 500", db, cfg_path)
    html_ok(texto)
    (c,) = load_config(cfg_path).cupons
    assert (c.loja, c.codigo, c.pct, c.minimo, c.ate) == ("kabum", "PROMO10", 10.0, 500.0, "2030-12-15")

    _r("/cupom mercado livre R$50 ML50", db, cfg_path)
    _r("/cupom kabum 15% PROMO10", db, cfg_path)  # mesmo código e loja: substitui
    cfg = load_config(cfg_path)
    assert [(c.loja, c.codigo, c.pct, c.valor) for c in cfg.cupons] == [
        ("mercadolivre", "ML50", 0.0, 50.0), ("kabum", "PROMO10", 15.0, 0.0)]
    lista = _r("/cupom", db, cfg_path)
    html_ok(lista)
    assert "PROMO10" in lista and "Mercado Livre" in lista

    assert "removido" in _r("/cupom remover promo10", db, cfg_path)
    assert "removido" in _r("/cupom apagar ML50", db, cfg_path)
    assert load_config(cfg_path).cupons == []
    assert "[[produtos]]" in cfg_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("comando", [
    "/cupom loja-x 10% A", "/cupom kabum 10%", "/cupom kabum 150% A", "/cupom kabum dez A",
    "/cupom kabum 10% A até 31/02", "/cupom kabum 10% A bla 1", "/cupom remover NAOEXISTE",
])
def test_comando_cupom_erros(db, cfg_path, comando):  # noqa: F811
    antes = cfg_path.read_text(encoding="utf-8")
    assert "⚠️" in _r(comando, db, cfg_path)
    assert cfg_path.read_text(encoding="utf-8") == antes


# ------------------------------------------------------------ correções da revisão


def test_cupom_nao_gera_falso_novo_minimo(tmp_path, gta):
    from dataclasses import replace
    from monitor.main import decidir_alertas
    from monitor.storage import Storage

    s = Storage(tmp_path / "p.db")
    loja = replace(oferta(preco=1000.0), produto=gta.nome)
    s.salvar([loja])
    com_cupom = replace(cupons.aplicar(loja, [Cupom(loja="kabum", codigo="X", pct=5)]), produto=gta.nome)
    assert com_cupom.preco == 950.0
    alto = replace(gta, preco_alvo=100.0)
    assert decidir_alertas([com_cupom], alto, s.menor_preco_historico(gta.nome)) == []  # loja não baixou
    s.salvar([com_cupom])
    assert s.menor_preco_historico(gta.nome) == 1000.0  # histórico = preço da loja
    serie = s.serie_precos(gta.nome, datetime.now() - timedelta(days=1))
    assert [p for _, p in serie["Kabum"]] == [1000.0]  # gráfico sem queda falsa
    (linha,) = s.ultimos_por_loja(gta.nome)
    assert linha[1] == 950.0 and "X" in linha[3]  # /precos mostra o que se paga, com o cupom
    s.close()


def test_migra_banco_sem_colunas_de_cupom(tmp_path):
    import sqlite3
    from monitor.storage import Storage

    path = tmp_path / "velho.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE precos (id INTEGER PRIMARY KEY, loja TEXT NOT NULL, titulo TEXT NOT NULL,"
                " preco REAL NOT NULL, parcelas INTEGER, preco_pix REAL, url TEXT NOT NULL, vendedor TEXT,"
                " coletado_em TEXT NOT NULL, produto TEXT, preco_parcelado REAL)")
    con.execute("INSERT INTO precos (loja, titulo, preco, url, coletado_em, produto) VALUES"
                " ('Kabum','t',500,'u','2026-12-01T10:00:00','P')")
    con.commit()
    con.close()
    s = Storage(path)
    assert s.menor_preco_historico("P") == 500.0
    s.salvar([oferta(preco=400.0, produto="P")])
    s.close()


def test_parcelado_mostra_pix_mesmo_com_cupom(switch):
    o = Offer(loja="Kabum", titulo="Console", url="https://k/1", preco_pix=950.0, preco_parcelado=1000.0,
              parcelas=10, preco=1000.0)
    o = cupons.aplicar(o, [Cupom(loja="kabum", codigo="C10", pct=10)])
    msg = mensagens.alerta(o, switch, "alvo", None)
    html_ok(msg)
    assert "R$ 950,00 no PIX" in msg and "R$ 900,00 com cupom C10" in msg


@pytest.mark.parametrize("stamps", [None, "CUPOM", [], [{"title": "CUPOM X"}], {"title": None}, {"x": 1}, 5])
def test_kabum_selo_em_qualquer_formato(stamps):
    from monitor.scrapers.kabum import _selo_cupom
    r = _selo_cupom({"stamps": stamps})
    assert r == ("CUPOM X" if stamps == [{"title": "CUPOM X"}] else None)


def test_cupom_valor_com_espaco_e_validade_passada(db, cfg_path):  # noqa: F811
    html_ok(_r("/cupom amazon R$ 50 econ50", db, cfg_path))
    (c,) = load_config(cfg_path).cupons
    assert (c.codigo, c.valor) == ("ECON50", 50.0)
    assert "já passou" in _r("/cupom kabum 10% X até 15/12/2024", db, cfg_path)
    assert "não é uma data" in _r("/cupom kabum 10% X até 15/12/202", db, cfg_path)


def test_migracao_recupera_preco_da_loja_e_aceita_migracao_parcial(tmp_path):
    import sqlite3
    from monitor.storage import Storage

    path = tmp_path / "v.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE precos (id INTEGER PRIMARY KEY, loja TEXT NOT NULL, titulo TEXT NOT NULL,"
                " preco REAL NOT NULL, parcelas INTEGER, preco_pix REAL, url TEXT NOT NULL, vendedor TEXT,"
                " coletado_em TEXT NOT NULL, produto TEXT, preco_parcelado REAL)")
    linhas = [  # (preco gravado, pix, parcelado, quando)
        (850.0, 1000.0, 1100.0, "2026-12-02T11:29:00"),  # à vista com cupom de 15%
        (990.0, 950.0, 1100.0, "2026-12-02T11:29:00"),   # parcelado com cupom de 10%
        (1000.0, 1000.0, 1100.0, "2026-12-02T11:29:00"),  # sem cupom
        (800.0, 1000.0, None, "2026-11-30T10:00:00"),     # antes da versão com cupom: não mexe
    ]
    con.executemany("INSERT INTO precos (loja, titulo, preco, preco_pix, preco_parcelado, url, coletado_em, produto)"
                    " VALUES ('Kabum','t',?,?,?,'u',?,'P')", linhas)
    con.execute("ALTER TABLE precos ADD COLUMN cupom TEXT")  # como se a migração tivesse parado no meio
    con.commit()
    con.close()
    s = Storage(path)
    valores = [r[0] for r in s.conn.execute("SELECT preco_sem_cupom FROM precos ORDER BY id")]
    # abaixo do PIX: era à vista (PIX); entre PIX e parcelado: só pode ser parcelado
    assert valores == [1000.0, 1100.0, None, None]
    assert [r[0] for r in s.conn.execute("SELECT cupom FROM precos ORDER BY id")] == ["cupom", "cupom", None, None]
    s.close()
    Storage(path).close()  # abrir de novo não quebra


def test_rotulos_sem_cupom(gta):
    o = cupons.aplicar(oferta(preco=1000.0), [Cupom(loja="kabum", codigo="C", pct=10)])
    msg = mensagens.alerta(o, gta, "minimo", 1100.0)
    html_ok(msg)
    assert "Menor anterior da loja, sem cupom R$ 1.100,00" in msg
    resumo = mensagens.resumo([(gta, [("Kabum", 900.0, "u", "cupom C (10%)")], 1000.0, [])])
    assert "Menor já visto (preço da loja, sem cupom)" in resumo
    assert "sem cupom" not in mensagens.resumo([(gta, [("Kabum", 900.0, "u", None)], 1000.0, [])])


def test_migracao_em_dois_processos_ao_mesmo_tempo(tmp_path):
    """Bot e monitor abrindo um banco antigo juntos: nenhum dos dois quebra com 'duplicate column'."""
    import sqlite3
    import threading
    from monitor.storage import Storage

    path = tmp_path / "v.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE precos (id INTEGER PRIMARY KEY, loja TEXT NOT NULL, titulo TEXT NOT NULL,"
                " preco REAL NOT NULL, parcelas INTEGER, preco_pix REAL, url TEXT NOT NULL, vendedor TEXT,"
                " coletado_em TEXT NOT NULL, produto TEXT, preco_parcelado REAL)")
    con.commit()
    con.close()
    erros = []

    def abrir():
        try:
            Storage(path).close()
        except Exception as e:  # pragma: no cover - só em caso de falha
            erros.append(e)

    threads = [threading.Thread(target=abrir) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert erros == []


def test_menor_por_loja_usa_url_e_cupom_da_mesma_linha(tmp_path):
    from dataclasses import replace
    from monitor.storage import Storage

    s = Storage(tmp_path / "p.db")
    sem = replace(oferta(preco=900.0, produto="P"), url="https://k/sem")
    com = replace(cupons.aplicar(oferta(preco=1000.0, produto="P"), [Cupom(loja="kabum", codigo="C", valor=100)]),
                  url="https://k/com")
    s.salvar([sem, com])
    (linha,) = s.menor_por_loja("P", datetime.now() - timedelta(days=1))
    assert (linha[2], linha[3]) in (("https://k/sem", None), ("https://k/com", "cupom C (R$ 100,00)"))
    s.close()
