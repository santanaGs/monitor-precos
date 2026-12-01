"""Gráfico do histórico de preços (para o /grafico do bot).

O SVG é montado aqui, em Python puro; o Chromium do Playwright (o mesmo da Amazon) só o converte em PNG,
para não precisar de uma biblioteca de gráficos.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from html import escape

from .config import Produto
from .notifier import fmt_brl

LARGURA, ALTURA = 800, 450
# área do gráfico; a margem direita abriga o rótulo no fim de cada linha
ESQ, DIR, TOPO, BASE = 78, LARGURA - 176, 112, ALTURA - 44

SUPERFICIE, TINTA, TINTA_2 = "#ffffff", "#191919", "#666666"
GRADE, EIXO = "#e7e7e7", "#c2c2c2"
FONTE = 'system-ui, -apple-system, "Segoe UI", sans-serif'
# cor fixa por loja (a cor segue a loja, nunca a posição); validada para daltonismo no fundo claro
CORES_LOJA = {"Amazon": "#257de0", "Kabum": "#f47230", "Mercado Livre": "#00b894",
              "Carrefour": "#f2a600", "Americanas": "#ee7fac"}
CORES_EXTRAS = ["#008a17", "#6a4ce2", "#ec4647"]

Serie = dict[str, list[tuple[datetime, float]]]


def _cores(lojas: list[str]) -> dict[str, str]:
    extras = iter(CORES_EXTRAS)
    return {loja: CORES_LOJA.get(loja) or next(extras, TINTA_2) for loja in lojas}


def _passo_redondo(intervalo: float, n: int = 4) -> float:
    bruto = intervalo / n
    mag = 10 ** math.floor(math.log10(bruto))
    return next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= bruto)


def _brl_curto(v: float) -> str:
    return fmt_brl(v)[:-3] if v == int(v) else fmt_brl(v)  # "R$ 1.800" em vez de "R$ 1.800,00"


def _afastar(posicoes: list[float], minimo: float = 17) -> list[float]:
    """Separa rótulos verticais que ficariam um em cima do outro, mantendo a ordem."""
    saida = list(posicoes)
    ordem = sorted(range(len(saida)), key=lambda i: saida[i])
    for a, b in zip(ordem, ordem[1:]):
        if saida[b] - saida[a] < minimo:
            saida[b] = saida[a] + minimo
    return saida


def _periodo(pontos: list[tuple[datetime, float]], dias: int) -> str:
    """'últimos 30 dias', ou 'desde 01/12 07:00' quando ainda não há tantos dias de dados."""
    inicio = min(t for t, _ in pontos)
    if datetime.now() - inicio >= timedelta(days=dias - 1):
        return f"últimos {dias} dias"
    return f"desde {inicio:%d/%m %H:%M}"


def montar_svg(produto: Produto, serie: Serie, dias: int) -> str:
    lojas = sorted(serie, key=lambda l: serie[l][-1][1])  # legenda do mais barato ao mais caro agora
    cores = _cores(sorted(serie))
    pontos = [p for l in lojas for p in serie[l]]
    t0, t1 = min(t for t, _ in pontos), max(t for t, _ in pontos)
    if t1 - t0 < timedelta(hours=1):
        t0, t1 = t0 - timedelta(minutes=30), t1 + timedelta(minutes=30)
    valores = [v for _, v in pontos] + [produto.preco_alvo]
    passo = _passo_redondo(max(valores) - min(valores) or max(valores) * 0.1)
    y0, y1 = math.floor(min(valores) / passo - 0.3) * passo, math.ceil(max(valores) / passo + 0.3) * passo
    y0 = max(y0, 0)

    def x(t: datetime) -> float:
        return ESQ + (t - t0) / (t1 - t0) * (DIR - ESQ)

    def y(v: float) -> float:
        return BASE - (v - y0) / (y1 - y0) * (BASE - TOPO)

    e = []  # elementos SVG
    # cabeçalho: título, subtítulo e legenda (texto sempre na tinta de texto; a cor fica na marca ao lado)
    e.append(f'<text x="24" y="36" font-size="19" font-weight="600" fill="{TINTA}">{escape(produto.nome)}</text>')
    e.append(f'<text x="24" y="60" font-size="13" fill="{TINTA_2}">Menor preço {produto.descricao_preco} '
             f'por loja a cada verificação · {_periodo(pontos, dias)}</text>')
    lx = 24
    for loja in lojas:
        e.append(f'<line x1="{lx}" y1="84" x2="{lx + 16}" y2="84" stroke="{cores[loja]}" stroke-width="3" '
                 f'stroke-linecap="round"/>')
        e.append(f'<text x="{lx + 22}" y="88.5" font-size="13" fill="{TINTA}">{escape(loja)}</text>')
        lx += 22 + 7 * len(loja) + 28  # ~7px por caractere em 13px
    # grade e eixo Y
    v = y0
    while v <= y1 + 1e-9:
        e.append(f'<line x1="{ESQ}" y1="{y(v):.1f}" x2="{DIR}" y2="{y(v):.1f}" stroke="{GRADE}" stroke-width="1"/>')
        e.append(f'<text x="{ESQ - 10}" y="{y(v) + 4:.1f}" font-size="12" fill="{TINTA_2}" text-anchor="end" '
                 f'style="font-variant-numeric: tabular-nums">{_brl_curto(v)}</text>')
        v += passo
    e.append(f'<line x1="{ESQ}" y1="{BASE}" x2="{DIR}" y2="{BASE}" stroke="{EIXO}" stroke-width="1"/>')
    # eixo X: 5 marcas de tempo
    duracao = t1 - t0
    formato = "%d/%m" if duracao > timedelta(days=2) else "%d/%m %Hh" if duracao > timedelta(hours=20) else "%H:%M"
    for i in range(5):
        t = t0 + (t1 - t0) * i / 4
        e.append(f'<text x="{x(t):.1f}" y="{BASE + 22}" font-size="12" fill="{TINTA_2}" text-anchor="middle">'
                 f'{t:{formato}}</text>')
    # linha do alvo: referência neutra tracejada (não é uma série)
    ya = y(produto.preco_alvo)
    e.append(f'<line x1="{ESQ}" y1="{ya:.1f}" x2="{DIR}" y2="{ya:.1f}" stroke="{TINTA_2}" stroke-width="1.5" '
             f'stroke-dasharray="6 5"/>')
    e.append(f'<text x="{ESQ + 6}" y="{ya - 7:.1f}" font-size="12" fill="{TINTA_2}">'
             f'alvo {_brl_curto(produto.preco_alvo)}</text>')
    # linhas por loja, ponto no valor atual e rótulo direto no fim
    finais = []
    for loja in lojas:
        pts = serie[loja]
        if len(pts) > 1:
            d = " ".join(f"{'M' if i == 0 else 'L'}{x(t):.1f},{y(v):.1f}" for i, (t, v) in enumerate(pts))
            e.append(f'<path d="{d}" fill="none" stroke="{cores[loja]}" stroke-width="2" '
                     f'stroke-linejoin="round" stroke-linecap="round"/>')
        t, v = pts[-1]
        e.append(f'<circle cx="{x(t):.1f}" cy="{y(v):.1f}" r="4.5" fill="{cores[loja]}" '
                 f'stroke="{SUPERFICIE}" stroke-width="2"/>')
        finais.append((loja, v, y(v)))
    for (loja, v, _), yr in zip(finais, _afastar([f[2] for f in finais])):
        e.append(f'<text x="{DIR + 12}" y="{yr + 4:.1f}" font-size="12.5" fill="{TINTA}">'
                 f'<tspan font-weight="600">{escape(loja)}</tspan> {fmt_brl(v)}</text>')

    corpo = "\n  ".join(e)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{LARGURA}" height="{ALTURA}" '
            f'viewBox="0 0 {LARGURA} {ALTURA}" font-family=\'{FONTE}\'>\n'
            f'  <rect width="100%" height="100%" fill="{SUPERFICIE}"/>\n  {corpo}\n</svg>')


def legenda(produto: Produto, serie: Serie, dias: int) -> str:
    """Texto que acompanha a imagem: os mesmos números do gráfico, em forma de tabela."""
    pontos = [p for pts in serie.values() for p in pts]
    linhas = [f"📈 <b>{escape(produto.nome)}</b> · {_periodo(pontos, dias)}",
              f"<i>{produto.descricao_preco} · alvo {fmt_brl(produto.preco_alvo)}</i>", ""]
    for loja in sorted(serie, key=lambda l: serie[l][-1][1]):
        valores = [v for _, v in serie[loja]]
        linhas.append(f"• <b>{escape(loja)}</b>: agora {fmt_brl(valores[-1])} · "
                      f"mín. {fmt_brl(min(valores))} · máx. {fmt_brl(max(valores))}")
    return "\n".join(linhas)


def renderizar_png(svg: str) -> bytes:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": LARGURA, "height": ALTURA}, device_scale_factor=2)
            page.set_content(f'<html><body style="margin:0;background:{SUPERFICIE}">{svg}</body></html>')
            return page.locator("svg").screenshot()
        finally:
            browser.close()
