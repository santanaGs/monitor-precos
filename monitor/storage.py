from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .models import Offer

SCHEMA = """
CREATE TABLE IF NOT EXISTS precos (
    id INTEGER PRIMARY KEY,
    loja TEXT NOT NULL,
    titulo TEXT NOT NULL,
    preco REAL NOT NULL,          -- total parcelado sem juros
    parcelas INTEGER,
    preco_pix REAL,
    url TEXT NOT NULL,
    vendedor TEXT,
    coletado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_precos_loja ON precos(loja, coletado_em);
CREATE TABLE IF NOT EXISTS alertas_enviados (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL,
    preco REAL NOT NULL,
    enviado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);
"""


class Storage:
    def __init__(self, path: Path):
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def menor_preco_historico(self) -> float | None:
        row = self.conn.execute("SELECT MIN(preco) FROM precos").fetchone()
        return row[0]

    def salvar(self, offers: list[Offer]) -> None:
        self.conn.executemany(
            "INSERT INTO precos (loja, titulo, preco, parcelas, preco_pix, url, vendedor, coletado_em)"
            " VALUES (?,?,?,?,?,?,?,?)",
            [(o.loja, o.titulo, o.preco, o.parcelas, o.preco_pix, o.url, o.vendedor, o.coletado_em.isoformat())
             for o in offers],
        )
        self.conn.commit()

    def alerta_recente(self, url: str, preco: float, horas: int) -> bool:
        limite = (datetime.now() - timedelta(hours=horas)).isoformat()
        row = self.conn.execute(
            "SELECT 1 FROM alertas_enviados WHERE url=? AND ABS(preco-?)<0.01 AND enviado_em>=? LIMIT 1",
            (url, preco, limite),
        ).fetchone()
        return row is not None

    def registrar_alerta(self, url: str, preco: float) -> None:
        self.conn.execute(
            "INSERT INTO alertas_enviados (url, preco, enviado_em) VALUES (?,?,?)",
            (url, preco, datetime.now().isoformat()),
        )
        self.conn.commit()

    def menor_por_loja(self, desde: datetime) -> list[tuple[str, float, str]]:
        """Menor preço de cada loja coletado desde `desde`: (loja, preco, url)."""
        return self.conn.execute(
            """
            SELECT p.loja, p.preco, p.url FROM precos p
            JOIN (SELECT loja, MIN(preco) AS mp FROM precos WHERE coletado_em>=? GROUP BY loja) m
              ON p.loja=m.loja AND p.preco=m.mp
            WHERE p.coletado_em>=?
            GROUP BY p.loja ORDER BY p.preco
            """,
            (desde.isoformat(), desde.isoformat()),
        ).fetchall()

    def get_meta(self, chave: str) -> str | None:
        row = self.conn.execute("SELECT valor FROM meta WHERE chave=?", (chave,)).fetchone()
        return row[0] if row else None

    def set_meta(self, chave: str, valor: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES (?,?)", (chave, valor))
        self.conn.commit()
