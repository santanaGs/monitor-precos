from html.parser import HTMLParser

from monitor import mensagens
from monitor.config import load_config
from monitor.models import Offer

PRODUTOS = {p.nome: p for p in load_config().produtos}
SWITCH = PRODUTOS["Nintendo Switch OLED"]
GTA = PRODUTOS["GTA 6 (PS5, mídia física)"]
TAGS_TELEGRAM = {"b", "i", "a"}


class _Checa(HTMLParser):
    """Telegram rejeita a mensagem inteira se o HTML estiver malformado."""

    def __init__(self):
        super().__init__()
        self.pilha: list[str] = []

    def handle_starttag(self, tag, attrs):
        assert tag in TAGS_TELEGRAM, f"tag não suportada: {tag}"
        self.pilha.append(tag)

    def handle_endtag(self, tag):
        assert self.pilha and self.pilha.pop() == tag, f"tag fechada fora de ordem: {tag}"


def html_ok(texto: str) -> None:
    p = _Checa()
    p.feed(texto)
    assert not p.pilha, f"tags não fechadas: {p.pilha}"


def _oferta(preco_pix, preco_parcelado=None, parcelas=None, titulo="Grand Theft Auto VI - PlayStation 5 <PS5> & cia"):
    return Offer(loja="Amazon", titulo=titulo, url="https://www.amazon.com.br/dp/X?a=1&b=2",
                 preco_pix=preco_pix, preco_parcelado=preco_parcelado, parcelas=parcelas, vendedor="LOJA TESTE LTDA")


def test_alerta_avista_abaixo_do_alvo():
    o = _oferta(289.90, 309.90, 10)
    o.preco = 289.90
    msg = mensagens.alerta(o, GTA, "alvo", 417.57)
    html_ok(msg)
    assert "PREÇO ABAIXO DO ALVO" in msg
    assert "<b>R$ 289,90 no PIX</b>" in msg
    assert "R$ 10,10 abaixo" in msg
    assert "−30,6%" in msg
    assert "&lt;PS5&gt; &amp; cia" in msg  # título escapado
    assert 'href="https://www.amazon.com.br/dp/X?a=1&amp;b=2"' in msg


def test_alerta_parcelado_novo_minimo():
    o = _oferta(1700.0, 1790.0, 12, titulo="Console Nintendo Switch OLED")
    o.preco = 1790.0
    msg = mensagens.alerta(o, SWITCH, "minimo", 1826.88)
    html_ok(msg)
    assert "NOVO MENOR PREÇO" in msg
    assert "<b>R$ 1.790,00 em 12x de R$ 149,17 sem juros</b>" in msg
    assert "ou R$ 1.700,00 no PIX" in msg
    assert "faltam R$ 190,00" in msg


def test_inicio_e_teste():
    o = _oferta(417.57, 448.92, 12)
    o.preco = 417.57
    html_ok(mensagens.inicio(o, GTA))
    html_ok(mensagens.teste(list(PRODUTOS.values())))


def test_resumo():
    msg = mensagens.resumo([
        (SWITCH, [("Amazon", 1826.88, "https://a.com/1"), ("Kabum", 2422.0, "https://k.com/2")], 1826.88, []),
        (GTA, [], None, ["kabum: busca sem nenhum resultado (layout mudou?)"]),
    ])
    html_ok(msg)
    assert "🥇" in msg and "faltam R$ 226,88" in msg
    assert "Nenhuma oferta" in msg and "⚠️" in msg
