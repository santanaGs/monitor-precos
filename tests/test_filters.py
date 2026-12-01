import pytest

from monitor.config import load_config
from monitor.filters import is_switch_oled
from monitor.main import decidir_alertas
from monitor.models import Offer
from monitor.scrapers.base import parse_brl, parse_parcelamento

CFG = load_config()


def ok(titulo, preco=2200.0):
    return is_switch_oled(titulo, preco, CFG.obrigatorias, CFG.proibidas, CFG.preco_min, CFG.preco_max)


@pytest.mark.parametrize("titulo", [
    "Console Nintendo Switch OLED Branco",
    "Console Nintendo Switch OLED 64gb – Edição Super Mario Bros Wonder",
    "Bundle Nintendo Switch OLED + Super Mario Bros Wonder + 3 Meses de Assinatura",
    "Nintendo, Console + Jogo, Switch OLED Branco, Jogo Digital Mario Kart 8 Deluxe",
    "Console - Nintendo Switch OLED - Vermelho e Azul Neon",
])
def test_aceita_consoles(titulo):
    assert ok(titulo)


@pytest.mark.parametrize("titulo", [
    "Capa Protetora Silicone Para Nintendo Switch OLED Preta",
    "Película De Vidro Protetora Glass Para Nintendo Switch OLED",
    "Console Nintendo Switch 2 - Modelo Internacional",
    "Bundle Nintendo Switch 2 + EA Sports FC 27",
    "Nintendo Switch Lite Turquesa",
    "Bundle Nintendo Switch + Mario Kart 8 Deluxe",  # modelo comum, sem OLED
    "Nintendo Switch OLED Usado Seminovo",
    "Nintendo Switch OLED Recondicionado",
])
def test_rejeita_outros(titulo):
    assert not ok(titulo)


def test_faixa_de_preco():
    assert not ok("Console Nintendo Switch OLED Branco", 89.90)
    assert not ok("Console Nintendo Switch OLED Branco", 9999.0)


def test_parse_brl():
    assert parse_brl("R$\xa02.137,50") == 2137.50
    assert parse_brl("R$ 85,49") == 85.49
    assert parse_brl("R$ 1.995") == 1995.0


def test_parse_parcelamento():
    assert parse_parcelamento("ou em até 12x de R$ 152,24R$152,24 sem juros") == (12, 152.24)
    assert parse_parcelamento("10x de R$ 1.259,89") == (10, 1259.89)
    assert parse_parcelamento("à vista no Pix") is None


def _o(preco, url):
    return Offer(loja="X", titulo="Console Nintendo Switch OLED", preco=preco, url=url)


def test_alerta_preco_alvo():
    alertas = decidir_alertas([_o(CFG.preco_alvo - 1, "a"), _o(CFG.preco_alvo + 500, "b")], CFG, 2500)
    assert [a[0].url for a in alertas] == ["a"]


def test_alerta_novo_minimo_respeita_queda_minima():
    alto = CFG.preco_alvo + 1000
    # queda pequena (< queda_minima_pct) não alerta
    assert decidir_alertas([_o(alto - 1, "a")], CFG, alto) == []
    # queda grande alerta
    alertas = decidir_alertas([_o(alto * 0.9, "a")], CFG, alto)
    assert alertas and alertas[0][1] == "Novo menor preço histórico"


def test_primeira_execucao_sem_alerta_de_minimo():
    assert decidir_alertas([_o(CFG.preco_alvo + 1000, "a")], CFG, None) == []
