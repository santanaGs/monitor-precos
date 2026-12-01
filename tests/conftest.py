"""Produtos de teste definidos aqui, para os testes não dependerem do config.toml de cada usuário."""
import pytest

from monitor.config import Produto


@pytest.fixture
def switch() -> Produto:
    return Produto(
        nome="Nintendo Switch OLED",
        busca="nintendo switch oled",
        preco_alvo=1600.0,
        tipo_preco="parcelado",
        preco_min=1200.0,
        preco_max=4000.0,
        obrigatorias=["switch", "oled"],
        proibidas=["switch 2", "lite", "usado", "recondicionado", "seminovo", "capa", "pelicula", "protetor"],
    )


@pytest.fixture
def gta() -> Produto:
    return Produto(
        nome="GTA 6 (PS5, mídia física)",
        busca="gta 6 ps5",
        preco_alvo=300.0,
        tipo_preco="avista",
        preco_min=150.0,
        preco_max=1000.0,
        obrigatorias=[["gta 6", "gta vi", "grand theft auto vi"], ["ps5", "playstation 5"]],
        proibidas=["gta 5", "gta v", "grand theft auto v", "ps4", "playstation 4", "xbox",
                   "digital", "codigo", "bundle", "controle", "suporte"],
    )
