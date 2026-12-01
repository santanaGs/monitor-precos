import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

from monitor import bot, grafico
from monitor.config import Produto
from monitor.models import Offer

from .test_bot import _r, cfg_path, db  # noqa: F401  (fixtures)
from .test_mensagens import html_ok

AGORA = datetime.now()


def _serie(*precos, horas=1):
    return [(AGORA - timedelta(hours=horas * (len(precos) - i)), p) for i, p in enumerate(precos)]


def test_svg_valido_com_alvo_e_rotulos(gta):
    serie = {"Amazon": _serie(417.57, 410.0, 289.9), "Kabum": _serie(450.0, 449.9, 449.9)}
    svg = grafico.montar_svg(gta, serie, 30)
    ET.fromstring(svg)  # XML bem formado
    assert "alvo R$ 300" in svg
    assert "Amazon</tspan> R$ 289,90" in svg and "Kabum</tspan> R$ 449,90" in svg
    assert grafico.CORES_LOJA["Amazon"] in svg and grafico.CORES_LOJA["Kabum"] in svg


def test_nome_com_caracteres_especiais_e_um_ponto_so():
    p = Produto(nome="Fone <Pro> & cia", busca="x", preco_alvo=100.0)
    svg = grafico.montar_svg(p, {"Loja Nova": [(AGORA, 120.0)]}, 7)
    ET.fromstring(svg)
    assert "Fone &lt;Pro&gt; &amp; cia" in svg
    assert "<path" not in svg and "<circle" in svg  # um ponto: só o marcador, sem linha


def test_rotulos_proximos_sao_afastados():
    assert grafico._afastar([100, 105, 300]) == [100, 117, 300]
    assert grafico._afastar([105, 100]) == [117, 100]


def test_legenda(gta):
    serie = {"Amazon": _serie(417.57, 289.9, 400.0)}
    texto = grafico.legenda(gta, serie, 30)
    html_ok(texto)
    assert "agora R$ 400,00 · mín. R$ 289,90 · máx. R$ 417,57" in texto


def test_png_de_verdade(gta):
    png = grafico.renderizar_png(grafico.montar_svg(gta, {"Amazon": _serie(417.57, 410.0)}, 30))
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 10_000


def test_comando_grafico(db, cfg_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(grafico, "renderizar_png", lambda svg: b"PNG:" + svg.encode())
    nome = "GTA 6 (PS5, mídia física)"
    for i, preco in enumerate((450.0, 420.0)):
        db.salvar([Offer(loja="Amazon", titulo="t", url="u", preco_pix=preco, preco=preco, produto=nome,
                         coletado_em=AGORA - timedelta(days=10 - i))])

    r = bot.responder("/grafico gta", db, cfg_path)
    assert r.foto and r.foto.startswith(b"PNG:") and "mín. R$ 420,00" in r.texto
    assert bot.responder("/grafico gta 5", db, cfg_path).foto is None  # nada nos últimos 5 dias
    assert "Ainda não há preços" in _r("/grafico gta 5d", db, cfg_path)
    assert "De qual produto" in _r("/grafico", db, cfg_path)
    assert "Nenhum produto" in _r("/grafico playstation", db, cfg_path)
