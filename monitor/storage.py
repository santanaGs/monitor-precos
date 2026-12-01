from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .models import Offer

SCHEMA = """
CREATE TABLE IF NOT EXISTS precos (
    id INTEGER PRIMARY KEY,
    loja TEXT NOT NULL,
    titulo TEXT NOT NULL,
    preco REAL NOT NULL,          -- preço comparado com o alvo (à vista ou parcelado, conforme o produto)
    parcelas INTEGER,
    preco_pix REAL,
    url TEXT NOT NULL,
    vendedor TEXT,
    coletado_em TEXT NOT NULL
    -- produto e preco_parcelado são adicionados por Storage._migrar
);
CREATE TABLE IF NOT EXISTS alertas_enviados (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL,
    preco REAL NOT NULL,
    enviado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT);
"""

# Bancos criados quando o monitor só acompanhava o Switch OLED (preço parcelado)
PRODUTO_LEGADO = "Nintendo Switch OLED"


class Storage:
    def __init__(self, path: Path):
        # o bot do Telegram e o monitor agendado usam o mesmo banco ao mesmo tempo
        self.conn = sqlite3.connect(path, timeout=30)
        self.conn.executescript(SCHEMA)
        self._migrar()
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_precos_produto ON precos(produto, coletado_em)")

    def _migrar(self) -> None:
        colunas = {r[1] for r in self.conn.execute("PRAGMA table_info(precos)")}
        if "produto" in colunas:
            return
        # versão antiga (só Switch OLED, preço parcelado): o histórico existente é desse produto
        self.conn.execute("ALTER TABLE precos ADD COLUMN produto TEXT")
        self.conn.execute("ALTER TABLE precos ADD COLUMN preco_parcelado REAL")
        self.conn.execute("UPDATE precos SET produto=?, preco_parcelado=preco", (PRODUTO_LEGADO,))
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def menor_preco_historico(self, produto: str) -> float | None:
        return self.conn.execute("SELECT MIN(preco) FROM precos WHERE produto=?", (produto,)).fetchone()[0]

    def salvar(self, offers: list[Offer]) -> None:
        self.conn.executemany(
            "INSERT INTO precos (produto, loja, titulo, preco, preco_pix, preco_parcelado, parcelas, url,"
            " vendedor, coletado_em) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(o.produto, o.loja, o.titulo, o.preco, o.preco_pix, o.preco_parcelado, o.parcelas, o.url,
              o.vendedor, o.coletado_em.isoformat()) for o in offers],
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

    def menor_por_loja(self, produto: str, desde: datetime) -> list[tuple[str, float, str]]:
        """Menor preço de cada loja para o produto, coletado desde `desde`: (loja, preco, url)."""
        d = desde.isoformat()
        return self.conn.execute(
            """
            SELECT p.loja, p.preco, p.url FROM precos p
            JOIN (SELECT loja, MIN(preco) AS mp FROM precos
                  WHERE produto=? AND coletado_em>=? GROUP BY loja) m
              ON p.loja=m.loja AND p.preco=m.mp
            WHERE p.produto=? AND p.coletado_em>=?
            GROUP BY p.loja ORDER BY p.preco
            """,
            (produto, d, produto, d),
        ).fetchall()

    def serie_precos(self, produto: str, desde: datetime) -> dict[str, list[tuple[datetime, float]]]:
        """Para o gráfico: {loja: [(momento, menor preço naquela coleta), ...]} em ordem de tempo."""
        linhas = self.conn.execute(
            # uma coleta de uma loja leva segundos: agrupar por minuto junta os anúncios da mesma coleta
            "SELECT loja, MIN(coletado_em), MIN(preco) FROM precos WHERE produto=? AND coletado_em>=?"
            " GROUP BY loja, substr(coletado_em, 1, 16) ORDER BY 2",
            (produto, desde.isoformat()),
        ).fetchall()
        serie: dict[str, list[tuple[datetime, float]]] = {}
        for loja, momento, preco in linhas:
            serie.setdefault(loja, []).append((datetime.fromisoformat(momento), preco))
        return serie

    def ultimos_por_loja(self, produto: str) -> list[tuple[str, float, str]]:
        """Menor preço de cada loja na coleta mais recente do produto."""
        ultima = self.conn.execute("SELECT MAX(coletado_em) FROM precos WHERE produto=?", (produto,)).fetchone()[0]
        if not ultima:
            return []
        # uma execução leva segundos; 15 min de margem pega a coleta inteira sem misturar com a anterior
        return self.menor_por_loja(produto, datetime.fromisoformat(ultima) - timedelta(minutes=15))

    def salvar_status(self, lojas: dict[str, dict]) -> None:
        """Resultado da última execução do monitor, por loja (lido pelo /status do bot)."""
        self.set_meta("status_execucao", json.dumps({"quando": datetime.now().isoformat(), "lojas": lojas}))

    def ler_status(self) -> tuple[datetime, dict[str, dict]] | None:
        bruto = self.get_meta("status_execucao")
        if not bruto:
            return None
        dados = json.loads(bruto)
        return datetime.fromisoformat(dados["quando"]), dados["lojas"]

    def pausado_ate(self) -> datetime | None:
        valor = self.get_meta("pausado_ate")
        if valor and datetime.fromisoformat(valor) > datetime.now():
            return datetime.fromisoformat(valor)
        return None

    def pausar(self, ate: datetime | None) -> None:
        self.set_meta("pausado_ate", ate.isoformat() if ate else "")

    def get_meta(self, chave: str) -> str | None:
        row = self.conn.execute("SELECT valor FROM meta WHERE chave=?", (chave,)).fetchone()
        return row[0] if row else None

    def set_meta(self, chave: str, valor: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES (?,?)", (chave, valor))
        self.conn.commit()
