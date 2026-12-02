from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Offer:
    loja: str
    titulo: str
    url: str
    preco_pix: float | None = None  # preço à vista / PIX
    preco_parcelado: float | None = None  # total parcelado SEM JUROS (None se não houver)
    parcelas: int | None = None  # número máximo de parcelas sem juros
    vendedor: str | None = None
    coletado_em: datetime = field(default_factory=datetime.now)
    # cupom mostrado no anúncio. Com valor (Amazon): cupom_pct ou cupom_valor; só o selo (Kabum, Americanas): só o texto
    cupom: str | None = None
    cupom_pct: float | None = None
    cupom_valor: float | None = None
    # preenchidos pelo main, conforme o produto pesquisado
    produto: str = ""
    preco: float = 0.0  # o preço comparado com o alvo (à vista ou parcelado, já com o melhor cupom)
    preco_sem_cupom: float | None = None  # preenchido só quando um cupom foi aplicado
    cupom_usado: str | None = None  # ex.: "cupom PROMO10 (10%)", "cupom de 15% da Amazon"

    def preco_por_tipo(self, tipo: str) -> float | None:
        return self.preco_parcelado if tipo == "parcelado" else self.preco_pix

    @property
    def valor_parcela(self) -> float | None:
        if self.preco_parcelado and self.parcelas:
            return self.preco_parcelado / self.parcelas
        return None

    def __str__(self) -> str:
        partes = []
        if self.preco_pix:
            partes.append(f"PIX R$ {self.preco_pix:,.2f}")
        if self.preco_parcelado:
            partes.append(f"{self.parcelas}x s/ juros R$ {self.preco_parcelado:,.2f}")
        return f"[{self.loja}] {' | '.join(partes)} - {self.titulo[:70]} ({self.url})"
