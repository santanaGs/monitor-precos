import sqlite3

import pytest

from monitor.config import Produto, load_config
from monitor.filters import oferta_valida
from monitor.main import decidir_alertas
from monitor.models import Offer
from monitor.scrapers.base import parse_brl, parse_parcelamento
from monitor.storage import Storage

CFG = load_config()
PRODUTOS = {p.nome: p for p in CFG.produtos}
SWITCH = PRODUTOS["Nintendo Switch OLED"]
GTA = PRODUTOS["GTA 6 (PS5, mídia física)"]


@pytest.mark.parametrize("titulo", [
    "Console Nintendo Switch OLED Branco",
    "Console Nintendo Switch OLED 64gb – Edição Super Mario Bros Wonder",
    "Bundle Nintendo Switch OLED + Super Mario Bros Wonder + 3 Meses de Assinatura",
    "Nintendo, Console + Jogo, Switch OLED Branco, Jogo Digital Mario Kart 8 Deluxe",
    "Console - Nintendo Switch OLED - Vermelho e Azul Neon",
])
def test_switch_aceita_consoles(titulo):
    assert oferta_valida(titulo, 2200.0, SWITCH)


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
def test_switch_rejeita_outros(titulo):
    assert not oferta_valida(titulo, 2200.0, SWITCH)


@pytest.mark.parametrize("titulo", [
    "Grand Theft Auto VI - PlayStation 5",
    "Jogo Grand Theft Auto VI Edição Standard Gta 6 Playstation 5",
    "GTA VI PS5 Mídia Física",
])
def test_gta_aceita_jogo_ps5(titulo):
    assert oferta_valida(titulo, 400.0, GTA)


@pytest.mark.parametrize("titulo", [
    "Jogo Gta V 5, Grand Theft Auto 5, Playstation 5 - Mídia Física",
    "Jogo Grand Theft Auto V Gta 5 Playstation 4 Premium Edition",
    "Suporte Para Controle Dualsense Playstation 5 Gta 6",
    "Bundle GTA VI PlayStation 5 + Controle sem fio PlayStation DualSense",
    "Grand Theft Auto VI - Xbox Series X",
    "Grand Theft Auto VI PS5 Código Digital",
    "Grand Theft Auto VI - PlayStation 4",
])
def test_gta_rejeita_outros(titulo):
    assert not oferta_valida(titulo, 400.0, GTA)


def test_faixa_de_preco():
    assert not oferta_valida("Console Nintendo Switch OLED Branco", 89.90, SWITCH)
    assert not oferta_valida("Console Nintendo Switch OLED Branco", 9999.0, SWITCH)
    assert not oferta_valida("Console Nintendo Switch OLED Branco", None, SWITCH)  # sem parcelamento s/ juros


def test_tipo_preco_escolhe_o_preco_certo():
    o = Offer(loja="X", titulo="t", url="u", preco_pix=1800.0, preco_parcelado=1900.0, parcelas=10)
    assert o.preco_por_tipo("avista") == 1800.0
    assert o.preco_por_tipo("parcelado") == 1900.0
    sem_parcelamento = Offer(loja="X", titulo="t", url="u", preco_pix=400.0)
    assert sem_parcelamento.preco_por_tipo("parcelado") is None


def test_tipo_preco_invalido():
    with pytest.raises(ValueError):
        Produto(nome="x", busca="x", preco_alvo=1, tipo_preco="boleto")


def test_parse_brl():
    assert parse_brl("R$\xa02.137,50") == 2137.50
    assert parse_brl("R$ 85,49") == 85.49
    assert parse_brl("R$ 1.995") == 1995.0


def test_parse_parcelamento():
    assert parse_parcelamento("ou em até 12x de R$ 152,24R$152,24 sem juros") == (12, 152.24)
    assert parse_parcelamento("10x de R$ 1.259,89") == (10, 1259.89)
    assert parse_parcelamento("à vista no Pix") is None


def _o(preco, url):
    return Offer(loja="X", titulo="Console Nintendo Switch OLED", url=url, preco=preco)


def test_alerta_preco_alvo():
    alertas = decidir_alertas([_o(SWITCH.preco_alvo - 1, "a"), _o(SWITCH.preco_alvo + 500, "b")], SWITCH, 2500)
    assert [a[0].url for a in alertas] == ["a"]


def test_alerta_novo_minimo_respeita_queda_minima():
    alto = SWITCH.preco_alvo + 1000
    assert decidir_alertas([_o(alto - 1, "a")], SWITCH, alto) == []
    alertas = decidir_alertas([_o(alto * 0.9, "a")], SWITCH, alto)
    assert alertas and alertas[0][1] == "minimo"


def test_primeira_execucao_sem_alerta_de_minimo():
    assert decidir_alertas([_o(SWITCH.preco_alvo + 1000, "a")], SWITCH, None) == []


def test_migra_banco_antigo(tmp_path):
    """Bancos da versão só-Switch ganham as colunas novas e o histórico vai para o Switch OLED."""
    db = tmp_path / "antigo.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE precos (id INTEGER PRIMARY KEY, loja TEXT NOT NULL, titulo TEXT NOT NULL,"
                 " preco REAL NOT NULL, parcelas INTEGER, preco_pix REAL, url TEXT NOT NULL, vendedor TEXT,"
                 " coletado_em TEXT NOT NULL)")
    conn.execute("INSERT INTO precos (loja, titulo, preco, parcelas, preco_pix, url, coletado_em)"
                 " VALUES ('Amazon', 'Switch OLED', 1826.88, 12, 1804.05, 'u', '2026-12-01T15:00:00')")
    conn.commit()
    conn.close()
    s = Storage(db)
    assert s.menor_preco_historico("Nintendo Switch OLED") == 1826.88
    assert s.menor_preco_historico("GTA 6 (PS5, mídia física)") is None
    s.close()
