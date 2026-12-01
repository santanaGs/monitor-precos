from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    busca: str = "nintendo switch oled"
    preco_alvo: float = 1900.0
    queda_minima_pct: float = 3.0
    preco_min: float = 1200.0
    preco_max: float = 4000.0
    horas_antispam: int = 24
    resumo_diario: bool = True
    hora_resumo: int = 9
    lojas: list[str] = field(default_factory=list)
    obrigatorias: list[str] = field(default_factory=lambda: ["switch", "oled"])
    proibidas: list[str] = field(default_factory=list)
    telegram_token: str | None = None
    telegram_chat_id: str | None = None
    db_path: Path = ROOT / "precos.db"


def load_config(path: Path | None = None) -> Config:
    load_dotenv(ROOT / ".env")
    path = path or ROOT / "config.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    filtro = data.pop("filtro", {})
    cfg = Config(**{k: v for k, v in data.items() if k in Config.__dataclass_fields__})
    cfg.obrigatorias = filtro.get("obrigatorias", cfg.obrigatorias)
    cfg.proibidas = filtro.get("proibidas", cfg.proibidas)
    cfg.telegram_token = os.getenv("TELEGRAM_BOT_TOKEN") or None
    cfg.telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID") or None
    return cfg
