"""Estoque como ledger append-only.

Não existe coluna `quantidade` sendo somada e subtraída. Cada movimento é um
lançamento imutável e o saldo é derivado deles. Consequências:

* auditoria completa de graça — dá para responder "por que sumiu uma peça?";
* nenhum UPDATE concorrente corrompe saldo, só há INSERT;
* reserva de checkout é um lançamento como qualquer outro, e expira sozinha.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum


class StockEntryKind(StrEnum):
    INBOUND = "inbound"          # recebimento de mercadoria
    RESERVE = "reserve"          # checkout segurou a peça
    RELEASE = "release"          # reserva expirou ou pedido caiu
    COMMIT = "commit"            # pagamento aprovado, peça saiu de fato
    ADJUSTMENT = "adjustment"    # inventário, perda, devolução


@dataclass(frozen=True, slots=True)
class StockEntry:
    kind: StockEntryKind
    quantity: int

    def __post_init__(self) -> None:
        if self.quantity == 0:
            raise ValueError("lançamento de quantidade zero não tem sentido")
        # Só ADJUSTMENT admite sinal negativo (perda, quebra, inventário para baixo).
        # Nos demais o tipo já define a direção, então quantidade negativa é bug.
        if self.quantity < 0 and self.kind is not StockEntryKind.ADJUSTMENT:
            raise ValueError(f"{self.kind} exige quantidade positiva")


@dataclass(frozen=True, slots=True)
class StockBalance:
    on_hand: int   # fisicamente no depósito
    reserved: int  # preso em checkouts abertos

    @property
    def available(self) -> int:
        """O único número que a vitrine pode mostrar."""
        return self.on_hand - self.reserved

    @property
    def in_stock(self) -> bool:
        return self.available > 0


class LedgerInconsistencyError(Exception):
    """O ledger gravado descreve um estado fisicamente impossível."""


def compute_balance(entries: Iterable[StockEntry]) -> StockBalance:
    on_hand = 0
    reserved = 0

    for entry in entries:
        match entry.kind:
            case StockEntryKind.INBOUND:
                on_hand += entry.quantity
            case StockEntryKind.RESERVE:
                reserved += entry.quantity
            case StockEntryKind.RELEASE:
                reserved -= entry.quantity
            case StockEntryKind.COMMIT:
                # a peça reservada deixa o depósito: sai dos dois contadores
                on_hand -= entry.quantity
                reserved -= entry.quantity
            case StockEntryKind.ADJUSTMENT:
                on_hand += entry.quantity

    # Invariantes do ledger. Violação aqui significa sequência impossível gravada
    # (COMMIT sem RESERVE, RELEASE a mais, saída maior que a entrada) — ou seja,
    # dado corrompido. Silenciar produziria `available` inflado e venda fantasma:
    # com on_hand=3 e reserved=-2 a conta daria 5 peças que não existem.
    if reserved < 0:
        raise LedgerInconsistencyError(
            f"reserved negativo ({reserved}): COMMIT/RELEASE sem RESERVE"
        )
    if on_hand < 0:
        raise LedgerInconsistencyError(f"on_hand negativo ({on_hand}): saída maior que entrada")

    return StockBalance(on_hand=on_hand, reserved=reserved)


class InsufficientStockError(Exception):
    """Levantada quando a reserva pedida excede o disponível."""

    def __init__(self, sku: str, requested: int, available: int) -> None:
        self.sku = sku
        self.requested = requested
        self.available = available
        super().__init__(f"SKU {sku}: pedido {requested}, disponível {available}")
