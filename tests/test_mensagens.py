from html.parser import HTMLParser

from monitor import mensagens
from monitor.models import Offer

TAGS_TELEGRAM = {"b", "i", "a", "code"}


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


def _oferta(preco, preco_pix, preco_parcelado=None, parcelas=None,
            titulo="Grand Theft Auto VI - PlayStation 5 <PS5> & cia"):
    return Offer(loja="Amazon", titulo=titulo, url="https://www.amazon.com.br/dp/X?a=1&b=2", preco=preco,
                 preco_pix=preco_pix, preco_parcelado=preco_parcelado, parcelas=parcelas, vendedor="LOJA TESTE LTDA")


def test_alerta_avista_abaixo_do_alvo(gta):
    msg = mensagens.alerta(_oferta(289.90, 289.90, 309.90, 10), gta, "alvo", 417.57)
    html_ok(msg)
    assert "PREÇO ABAIXO DO ALVO" in msg
    assert "<b>R$ 289,90 no PIX</b>" in msg
    assert "R$ 10,10 abaixo" in msg
    assert "−30,6%" in msg
    assert "&lt;PS5&gt; &amp; cia" in msg  # título escapado
    assert 'href="https://www.amazon.com.br/dp/X?a=1&amp;b=2"' in msg


def test_alerta_parcelado_novo_minimo(switch):
    o = _oferta(1790.0, 1700.0, 1790.0, 12, titulo="Console Nintendo Switch OLED")
    msg = mensagens.alerta(o, switch, "minimo", 1826.88)
    html_ok(msg)
    assert "NOVO MENOR PREÇO" in msg
    assert "<b>R$ 1.790,00 em 12x de R$ 149,17 sem juros</b>" in msg
    assert "ou R$ 1.700,00 no PIX" in msg
    assert "faltam R$ 190,00" in msg


def test_inicio_e_teste(switch, gta):
    html_ok(mensagens.inicio(_oferta(417.57, 417.57, 448.92, 12), gta))
    html_ok(mensagens.teste([switch, gta]))


def test_resumo(switch, gta):
    msg = mensagens.resumo([
        (switch, [("Amazon", 1826.88, "https://a.com/1"), ("Kabum", 2422.0, "https://k.com/2")], 1826.88, []),
        (gta, [("Amazon", 280.0, "https://a.com/3")], 280.0, []),
        (gta, [], None, ["kabum: busca sem nenhum resultado (layout mudou?)"]),
    ])
    html_ok(msg)
    assert "🥇" in msg and "faltam R$ 226,88" in msg
    assert "R$ 20,00 abaixo" in msg
    assert "Nenhuma oferta" in msg and "⚠️" in msg


def test_menores_por_loja():
    from monitor.main import menores_por_loja
    from monitor.models import Offer
    from datetime import datetime

    def of(loja, preco, url):
        return Offer(loja, "x", url, preco, None, None, None, datetime.now(), preco=preco)

    r = menores_por_loja([of("Kabum", 500, "k1"), of("Amazon", 450, "a1"), of("Kabum", 400, "k2")])
    assert r == [("Kabum", 400, "k2", None), ("Amazon", 450, "a1", None)]


def test_resumo_marca_variacoes(switch, gta):
    blocos = [
        (switch, [("Amazon", 1800.0, "https://a.com/1"), ("Kabum", 2422.0, "https://k.com/2"),
                  ("Carrefour", 2000.0, "https://c.com/3")], None, []),
        (gta, [("Amazon", 280.0, "https://a.com/4")], None, []),
    ]
    anterior = {switch.nome: {"Amazon": 1826.88, "Kabum": 2400.0}}  # gta: produto novo, sem marcações
    msg = mensagens.resumo(blocos, anterior=anterior)
    html_ok(msg)
    assert "⬇️ −R$ 26,88" in msg and "⬆️ +R$ 22,00" in msg and msg.count("🆕") == 1
    assert "🆕" not in mensagens.resumo(blocos)  # sem envio anterior: sem marcações
    assert mensagens.fotografia(blocos)[gta.nome] == {"Amazon": 280.0}
