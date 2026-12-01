import sys
from importlib import import_module

# nome no config.toml -> módulo em monitor/scrapers/
MODULOS = {
    "kabum": "kabum",
    "amazon": "amazon",
    "mercadolivre": "mercadolivre",
}


def get_scraper(nome: str):
    return import_module(f"{__name__}.{MODULOS[nome]}").buscar


def fechar_recursos() -> None:
    """Fecha o que os scrapers deixaram aberto (ex.: o navegador da Amazon). Para processos que continuam vivos, como o bot."""
    for modulo in MODULOS.values():
        carregado = sys.modules.get(f"{__name__}.{modulo}")
        if carregado and hasattr(carregado, "fechar"):
            carregado.fechar()
