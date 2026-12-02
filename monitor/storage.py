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
    -- produto, preco_parcelado, preco_sem_cupom e cupom são adicionados por Storage._migrar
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
# `preco` é o que se paga (já com cupom). Histórico, gráfico e "novo mínimo" usam o preço da loja, sem cupom:
# assim um cupom cadastrado não parece uma queda de preço.
PRECO_LOJA = "COALESCE(preco_sem_cupom, preco)"


class Storage:
    def __init__(self, path: Path):
        # o bot do Telegram e o monitor agendado usam o mesmo banco ao mesmo tempo
        self.conn = sqlite3.connect(path, timeout=30)
        self.conn.executescript(SCHEMA)
        self._migrar()
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_precos_produto ON precos(produto, coletado_em)")

    def _migrar(self) -> None:
        colunas = {r[1] for r in self.conn.execute("PRAGMA table_info(precos)")}
        if {"produto", "preco_sem_cupom", "cupom"} <= colunas:
            return
        # tudo numa transação só (ALTER + UPDATE): se o processo morrer no meio, nada fica pela metade.
        # IMMEDIATE trava o banco: se o bot e o monitor abrirem juntos, o segundo espera e vê o banco já migrado.
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self._migrar_colunas({r[1] for r in self.conn.execute("PRAGMA table_info(precos)")})
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    def _migrar_colunas(self, colunas: set[str]) -> None:
        if "produto" not in colunas:
            # versão antiga (só Switch OLED, preço parcelado): o histórico existente é desse produto
            self.conn.execute("ALTER TABLE precos ADD COLUMN produto TEXT")
            self.conn.execute("ALTER TABLE precos ADD COLUMN preco_parcelado REAL")
            self.conn.execute("UPDATE precos SET produto=?, preco_parcelado=preco", (PRODUTO_LEGADO,))
        if "cupom" not in colunas:
            self.conn.execute("ALTER TABLE precos ADD COLUMN cupom TEXT")
        if "preco_sem_cupom" not in colunas:
            self.conn.execute("ALTER TABLE precos ADD COLUMN preco_sem_cupom REAL")
            # a versão anterior (de 02/12/2026) já gravava `preco` com cupom, sem guardar o preço da loja.
            # Linha cujo preço não bate com o PIX nem com o parcelado = teve cupom. O banco não sabe se o produto
            # era à vista ou parcelado: abaixo do PIX, supõe à vista (PIX); entre os dois, só pode ser parcelado.
            # (Só erra num parcelado cujo cupom levou o preço abaixo do PIX; a versão afetada durou menos de 1h.)
            self.conn.execute(
                """UPDATE precos SET cupom = 'cupom', preco_sem_cupom = CASE
                       WHEN preco_pix > preco + 0.01 THEN preco_pix ELSE preco_parcelado END
                   WHERE coletado_em >= '2026-12-02'
                     AND ABS(preco - COALESCE(preco_pix, -1)) > 0.01
                     AND ABS(preco - COALESCE(preco_parcelado, -1)) > 0.01
                     AND (preco_pix > preco + 0.01 OR preco_parcelado > preco + 0.01)"""
            )

    def close(self) -> None:
        self.conn.close()

    def menor_preco_historico(self, produto: str) -> float | None:
        """Menor preço da loja (sem cupom) já visto."""
        return self.conn.execute(f"SELECT MIN({PRECO_LOJA}) FROM precos WHERE produto=?", (produto,)).fetchone()[0]

    def salvar(self, offers: list[Offer]) -> None:
        self.conn.executemany(
            "INSERT INTO precos (produto, loja, titulo, preco, preco_pix, preco_parcelado, parcelas, url,"
            " vendedor, coletado_em, preco_sem_cupom, cupom) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [(o.produto, o.loja, o.titulo, o.preco, o.preco_pix, o.preco_parcelado, o.parcelas, o.url,
              o.vendedor, o.coletado_em.isoformat(), o.preco_sem_cupom, o.cupom_usado) for o in offers],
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

    def menor_por_loja(self, produto: str, desde: datetime) -> list[tuple[str, float, str, str | None]]:
        """Menor preço (o que se paga, com cupom) de cada loja, coletado desde `desde`: (loja, preco, url, cupom)."""
        d = desde.isoformat()
        return self.conn.execute(
            """
            SELECT loja, preco, url, cupom FROM (
                -- uma linha por loja: a mais barata (empate: a mais recente), com a URL e o cupom dela
                SELECT loja, preco, url, cupom,
                       ROW_NUMBER() OVER (PARTITION BY loja ORDER BY preco, coletado_em DESC) AS n
                FROM precos WHERE produto=? AND coletado_em>=?
            ) WHERE n=1 ORDER BY preco
            """,
            (produto, d),
        ).fetchall()

    def serie_precos(self, produto: str, desde: datetime) -> dict[str, list[tuple[datetime, float]]]:
        """Para o gráfico: {loja: [(momento, menor preço naquela coleta), ...]} em ordem de tempo."""
        linhas = self.conn.execute(
            # uma coleta de uma loja leva segundos: agrupar por minuto junta os anúncios da mesma coleta
            f"SELECT loja, MIN(coletado_em), MIN({PRECO_LOJA}) FROM precos WHERE produto=? AND coletado_em>=?"
            " GROUP BY loja, substr(coletado_em, 1, 16) ORDER BY 2",
            (produto, desde.isoformat()),
        ).fetchall()
        serie: dict[str, list[tuple[datetime, float]]] = {}
        for loja, momento, preco in linhas:
            serie.setdefault(loja, []).append((datetime.fromisoformat(momento), preco))
        return serie

    def ultimos_por_loja(self, produto: str) -> list[tuple[str, float, str, str | None]]:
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
