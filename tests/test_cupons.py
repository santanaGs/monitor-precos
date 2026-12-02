from datetime import date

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
