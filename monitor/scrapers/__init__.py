from importlib import import_module

# nome no config.toml -> módulo em monitor/scrapers/
MODULOS = {
    "kabum": "kabum",
    "amazon": "amazon",
    "mercadolivre": "mercadolivre",
}


def get_scraper(nome: str):
    return import_module(f"{__name__}.{MODULOS[nome]}").buscar
