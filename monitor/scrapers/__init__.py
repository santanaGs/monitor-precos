from importlib import import_module

# nome no config.toml -> módulo em monitor/scrapers/
MODULOS = {
    "kabum": "kabum",
    "amazon": "amazon",
    "carrefour": "carrefour",
    "americanas": "americanas",
    "mercadolivre": "mercadolivre",
}


def get_scraper(nome: str):
    return import_module(f"{__name__}.{MODULOS[nome]}").buscar


def nome_loja(chave: str) -> str:
    """'mercadolivre' -> 'Mercado Livre' (o nome que aparece nas ofertas)."""
    try:
        return import_module(f"{__name__}.{MODULOS[chave]}").LOJA
    except (KeyError, ImportError, AttributeError):
        return chave


def fechar_recursos() -> None:
    """Fecha o navegador compartilhado dos scrapers. Para processos que continuam vivos, como o bot."""
    from .base import fechar_navegador

    fechar_navegador()
