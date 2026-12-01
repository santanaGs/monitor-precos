"""Leitores das lojas com HTML no formato das páginas reais (sem acessar a internet)."""
from monitor.scrapers import americanas, carrefour


def _card_carrefour(titulo, pix, parcelado=None, so_cartao_loja=True, href="/produto/x-1"):
    parc = ""
    if parcelado:
        onde = "nos Cartões Carrefour" if so_cartao_loja else "no cartão"
        parc = f'<p>ou <span>R$ {parcelado}</span> em <span>15x</span> sem juros {onde}</p>'
    return (f'<div data-testid="search-product-card"><a href="{href}"><h2>{titulo}</h2></a>'
            f'<span>R$ {pix}</span><span>à vista no Pix</span><p>De:</p><span>R$ 9.999,00</span>{parc}</div>')


def test_carrefour_le_pix_e_ignora_parcelado_so_no_cartao_da_loja():
    html = (_card_carrefour("Console Nintendo Switch OLED", "1.804,05", "1.899,00", href="/produto/a-1")
            + _card_carrefour("Jogo GTA VI PS5", "449,91", "470,00", so_cartao_loja=False, href="/produto/b-2")
            + '<div data-testid="search-product-card"><a href="/produto/c"><h2>Indisponível</h2></a></div>')
    a, b = carrefour.parse(html)
    assert (a.titulo, a.preco_pix, a.preco_parcelado) == ("Console Nintendo Switch OLED", 1804.05, None)
    assert a.url == "https://www.carrefour.com.br/produto/a-1"
    assert (b.preco_parcelado, b.parcelas) == (470.0, 15)


def _card_americanas(titulo, pix, parcela=None, n=8, href="/produto-x/p"):
    parc = f"<span>em {n}x de R$\xa0{parcela} sem juros no cartão de credito</span>" if parcela else ""
    return (f'<a href="{href}"><h3>{titulo}</h3><div>(0)</div><span>avaliações</span>'
            f"<span>R$\xa02.699,99</span><span>32%</span><p>R$\xa0{pix} no Pix</p>{parc}</a>")


def test_americanas_le_pix_e_parcelado():
    html = ('<a href="/categoria"><h3>Veja também</h3></a>'  # sem preço: não é produto
            + _card_americanas("Bundle Nintendo Switch OLED", "1.842,03", "237,37", href="/bundle/p")
            + _card_americanas("Jogo GTA VI PS5", "426,55", href="https://www.americanas.com.br/gta/p")
            + _card_americanas("Bundle Nintendo Switch OLED", "1.842,03", "237,37", href="/bundle/p"))  # repetido
    ofertas = americanas.parse(html)
    assert len(ofertas) == 2
    switch, gta = ofertas
    assert (switch.preco_pix, switch.preco_parcelado, switch.parcelas) == (1842.03, 1898.96, 8)
    assert switch.url == "https://www.americanas.com.br/bundle/p"
    assert (gta.preco_parcelado, gta.url) == (None, "https://www.americanas.com.br/gta/p")
