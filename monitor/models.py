from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Offer:
    loja: str
    titulo: str
    preco: float  # total parcelado SEM JUROS: é o valor comparado com o preço alvo
    url: str
    parcelas: int | None = None  # número máximo de parcelas sem juros
    preco_pix: float | None = None  # preço à vista (só informativo)
    vendedor: str | None = None
    coletado_em: datetime = field(default_factory=datetime.now)

    @property
    def valor_parcela(self) -> float | None:
        return self.preco / self.parcelas if self.parcelas else None

    def __str__(self) -> str:
        parc = f" ({self.parcelas}x sem juros)" if self.parcelas else ""
        pix = f" | PIX R$ {self.preco_pix:,.2f}" if self.preco_pix else ""
        return f"[{self.loja}] R$ {self.preco:,.2f}{parc}{pix} - {self.titulo[:70]} ({self.url})"
