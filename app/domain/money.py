"""Valor monetário.

Dinheiro é armazenado como inteiro em centavos. `float` nunca entra aqui:
0.1 + 0.2 != 0.3 em binário, e num carrinho isso vira divergência de fechamento.
`Decimal` aparece só nas bordas (entrada humana e exibição).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Self

CENTS = Decimal("0.01")


@dataclass(frozen=True, slots=True, order=True)
class Money:
    cents: int
    currency: str = "BRL"

    def __post_init__(self) -> None:
        if self.cents < 0:
            raise ValueError("Money não aceita valor negativo")

    # ------------------------------------------------------------ construção
    @classmethod
    def from_decimal(cls, amount: Decimal | str | int, currency: str = "BRL") -> Self:
        """Converte reais para centavos, arredondando como banco (half-up)."""
        quantized = Decimal(amount).quantize(CENTS, rounding=ROUND_HALF_UP)
        return cls(int(quantized * 100), currency)

    @classmethod
    def zero(cls, currency: str = "BRL") -> Self:
        return cls(0, currency)

    # ------------------------------------------------------------ aritmética
    def _same_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise ValueError(f"Moedas diferentes: {self.currency} e {other.currency}")

    def __add__(self, other: Money) -> Money:
        self._same_currency(other)
        return Money(self.cents + other.cents, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._same_currency(other)
        return Money(self.cents - other.cents, self.currency)

    def __mul__(self, qty: int) -> Money:
        if not isinstance(qty, int):
            raise TypeError("Money só multiplica por inteiro (quantidade)")
        return Money(self.cents * qty, self.currency)

    # ------------------------------------------------------------ exibição
    @property
    def as_decimal(self) -> Decimal:
        return (Decimal(self.cents) / 100).quantize(CENTS)

    def format_br(self) -> str:
        inteiro, _, centavos = f"{self.as_decimal:.2f}".partition(".")
        milhar = f"{int(inteiro):,}".replace(",", ".")
        return f"R$ {milhar},{centavos}"

    def __str__(self) -> str:
        return self.format_br()
