from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
TIPOS_PRECO = ("avista", "parcelado")


@dataclass
class Produto:
    nome: str
    busca: str
    preco_alvo: float
    tipo_preco: str = "avista"
    preco_min: float = 0.0
    preco_max: float = 1_000_000.0
    queda_minima_pct: float = 3.0
    # cada item é um termo, ou uma lista de termos alternativos (basta um deles)
    obrigatorias: list[str | list[str]] = field(default_factory=list)
    proibidas: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.tipo_preco not in TIPOS_PRECO:
            raise ValueError(f"[{self.nome}] tipo_preco deve ser um de {TIPOS_PRECO}, não {self.tipo_preco!r}")

    @property
    def descricao_preco(self) -> str:
        return "parcelado sem juros" if self.tipo_preco == "parcelado" else "à vista/PIX"


@dataclass
class Cupom:
    """Cupom cadastrado pelo usuário (/cupom no Telegram). Vale para todos os produtos da loja."""
    loja: str  # chave da loja, como em `lojas` (ex.: "kabum")
    codigo: str
    pct: float = 0.0  # desconto em %, ou
    valor: float = 0.0  # desconto em R$
    minimo: float = 0.0  # só vale para compras a partir deste valor
    ate: str = ""  # validade, "AAAA-MM-DD" (vazio = sem validade)

    def __post_init__(self) -> None:
        if (self.pct > 0) == (self.valor > 0) or not 0 <= self.pct < 100 or self.valor < 0:
            raise ValueError(f"Cupom {self.codigo}: informe pct (entre 0 e 100) OU valor, maiores que zero")
        if self.ate:
            date.fromisoformat(self.ate)  # ValueError se a data for inválida

    def vencido(self, hoje: date | None = None) -> bool:
        return bool(self.ate) and date.fromisoformat(self.ate) < (hoje or date.today())


@dataclass
class Config:
    produtos: list[Produto]
    horas_antispam: int = 24
    resumo_diario: bool = True
    # de quanto em quanto tempo (minutos) mandar os menores preços, mesmo sem mudança; 0 = só alertas
    intervalo_precos: int = 0
    # no envio de preços, pula quando nada mudou desde o último envio
    so_com_mudanca: bool = False
    hora_resumo: int = 9
    lojas: list[str] = field(default_factory=lambda: ["kabum", "amazon"])
    telegram_token: str | None = None
    telegram_chat_id: str | None = None
    db_path: Path = ROOT / "precos.db"
    cupons: list[Cupom] = field(default_factory=list)


def _checar_campos(cls, data: dict) -> None:
    desconhecidos = set(data) - {f.name for f in fields(cls)}
    if desconhecidos:
        raise ValueError(f"Opções desconhecidas no config.toml: {', '.join(sorted(desconhecidos))}")


def load_config(path: Path | None = None) -> Config:
    load_dotenv(ROOT / ".env")
    path = path or ROOT / "config.toml"
    if not path.exists():
        raise FileNotFoundError(
            f"{path.name} não encontrado. Copie o exemplo: copy config.example.toml config.toml"
        )
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    produtos_raw = data.pop("produtos", [])
    cupons_raw = data.pop("cupons", [])
    if not produtos_raw:
        raise ValueError("Nenhum produto em config.toml: adicione pelo menos um bloco [[produtos]]")
    for p in produtos_raw:
        _checar_campos(Produto, p)
    for c in cupons_raw:
        _checar_campos(Cupom, c)
    _checar_campos(Config, data)
    produtos = [Produto(**p) for p in produtos_raw]
    nomes = [p.nome for p in produtos]
    if len(set(nomes)) != len(nomes):
        raise ValueError("Cada [[produtos]] precisa de um 'nome' diferente")
    cfg = Config(produtos=produtos, cupons=[Cupom(**c) for c in cupons_raw], **data)
    if cfg.intervalo_precos < 0:
        raise ValueError("intervalo_precos não pode ser negativo (0 = só alertas)")
    cfg.telegram_token = os.getenv("TELEGRAM_BOT_TOKEN") or None
    cfg.telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID") or None
    return cfg
