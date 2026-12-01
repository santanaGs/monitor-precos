import sqlite3

import pytest

from monitor.config import ROOT, Produto, load_config
from monitor.filters import oferta_valida, preco_valido
from monitor.main import decidir_alertas
from monitor.models import Offer
from monitor.scrapers.base import parse_brl, parse_parcelamento
from monitor.storage import Storage


@pytest.mark.parametrize("titulo", [
    "Console Nintendo Switch OLED Branco",
    "Console Nintendo Switch OLED 64gb – Edição Super Mario Bros Wonder",
    "Bundle Nintendo Switch OLED + Super Mario Bros Wonder + 3 Meses de Assinatura",
    "Nintendo, Console + Jogo, Switch OLED Branco, Jogo Digital Mario Kart 8 Deluxe",
    "Console - Nintendo Switch OLED - Vermelho e Azul Neon",
])
def test_switch_aceita_consoles(titulo, switch):
    assert oferta_valida(titulo, 2200.0, switch)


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
def test_switch_rejeita_outros(titulo, switch):
    assert not oferta_valida(titulo, 2200.0, switch)


@pytest.mark.parametrize("titulo", [
    "Grand Theft Auto VI - PlayStation 5",
    "Jogo Grand Theft Auto VI Edição Standard Gta 6 Playstation 5",
    "GTA VI PS5 Mídia Física",
])
def test_gta_aceita_jogo_ps5(titulo, gta):
    assert oferta_valida(titulo, 400.0, gta)


@pytest.mark.parametrize("titulo", [
    "Jogo Gta V 5, Grand Theft Auto 5, Playstation 5 - Mídia Física",
    "Jogo Grand Theft Auto V Gta 5 Playstation 4 Premium Edition",
    "Suporte Para Controle Dualsense Playstation 5 Gta 6",
    "Bundle GTA VI PlayStation 5 + Controle sem fio PlayStation DualSense",
    "Grand Theft Auto VI - Xbox Series X",
    "Grand Theft Auto VI PS5 Código Digital",
    "Grand Theft Auto VI - PlayStation 4",
])
def test_gta_rejeita_outros(titulo, gta):
    assert not oferta_valida(titulo, 400.0, gta)


def test_faixa_de_preco(switch):
    assert not oferta_valida("Console Nintendo Switch OLED Branco", 89.90, switch)
    assert not oferta_valida("Console Nintendo Switch OLED Branco", 9999.0, switch)
    assert not oferta_valida("Console Nintendo Switch OLED Branco", None, switch)  # sem parcelamento s/ juros


def test_preco_valido_usa_o_tipo_do_produto(switch, gta):
    o = Offer(loja="X", titulo="Grand Theft Auto VI - PlayStation 5 Switch OLED", url="u",
              preco_pix=400.0, preco_parcelado=2000.0, parcelas=10)
    assert preco_valido(o, gta) == 400.0
    assert preco_valido(o, switch) == 2000.0
    assert preco_valido(Offer(loja="X", titulo="Switch OLED", url="u", preco_pix=2000.0), switch) is None


def test_tipo_preco_invalido():
    with pytest.raises(ValueError):
        Produto(nome="x", busca="x", preco_alvo=1, tipo_preco="boleto")


def test_config_de_exemplo_carrega():
    assert load_config(ROOT / "config.example.toml").produtos


def test_config_ausente_explica_o_que_fazer(tmp_path):
    with pytest.raises(FileNotFoundError, match="config.example.toml"):
        load_config(tmp_path / "config.toml")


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


def test_alerta_preco_alvo(switch):
    alertas = decidir_alertas([_o(switch.preco_alvo - 1, "a"), _o(switch.preco_alvo + 500, "b")], switch, 2500)
    assert [a[0].url for a in alertas] == ["a"]


def test_alerta_novo_minimo_respeita_queda_minima(switch):
    alto = switch.preco_alvo + 1000
    assert decidir_alertas([_o(alto - 1, "a")], switch, alto) == []
    alertas = decidir_alertas([_o(alto * 0.9, "a")], switch, alto)
    assert alertas and alertas[0][1] == "minimo"


def test_primeira_execucao_sem_alerta_de_minimo(switch):
    assert decidir_alertas([_o(switch.preco_alvo + 1000, "a")], switch, None) == []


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


def test_banco_novo(tmp_path):
    s = Storage(tmp_path / "novo.db")
    s.salvar([Offer(loja="X", titulo="t", url="u", preco_pix=10.0, produto="P", preco=10.0)])
    assert s.menor_preco_historico("P") == 10.0
    s.close()
