"""Monta o histórico da conta a partir do banco e calcula o placar do DROP Clube.

A regra mora em `app/domain/fidelidade.py`; aqui só se pergunta ao banco o que
a regra precisa saber — sempre filtrando por `user_id`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.fidelidade import Historico, Placar, calcular, pontos_por_pedido
from app.domain.orders import OrderStatus
from app.infra.models import (
    AddressRow,
    Family,
    FavoriteRow,
    Modality,
    Order,
    OrderItem,
    Product,
    Variant,
)

PAGOS = (OrderStatus.PAID, OrderStatus.SHIPPED, OrderStatus.DELIVERED)


@dataclass(frozen=True, slots=True)
class LancamentoDePontos:
    numero: str
    data: datetime
    total_cents: int
    pontos: int


async def placar_da_conta(
    session: AsyncSession, user_id: int
) -> tuple[Placar, list[LancamentoDePontos]]:
    pedidos = (
        await session.execute(
            select(Order.id, Order.number, Order.created_at, Order.total_cents)
            .where(Order.user_id == user_id, Order.status.in_(PAGOS))
            .order_by(Order.created_at.desc())
        )
    ).all()
    ids = [p.id for p in pedidos]

    familias: set[str] = set()
    limitada = False
    if ids:
        linhas = (
            await session.execute(
                select(Family.slug, Product.limited_edition)
                .select_from(OrderItem)
                .join(Variant, Variant.id == OrderItem.variant_id)
                .join(Product, Product.id == Variant.product_id)
                .outerjoin(Modality, Modality.id == Product.modality_id)
                .outerjoin(Family, Family.id == Modality.family_id)
                .where(OrderItem.order_id.in_(ids))
            )
        ).all()
        familias = {f for f, _ in linhas if f}
        limitada = any(lim for _, lim in linhas)

    favoritos = await session.scalar(
        select(func.count(FavoriteRow.id)).where(FavoriteRow.user_id == user_id)
    ) or 0
    enderecos = await session.scalar(
        select(func.count(AddressRow.id)).where(AddressRow.user_id == user_id)
    ) or 0

    placar = calcular(
        Historico(
            totais_pagos_cents=tuple(p.total_cents for p in pedidos),
            familias_compradas=frozenset(familias),
            comprou_edicao_limitada=limitada,
            favoritos=favoritos,
            enderecos=enderecos,
        )
    )
    extrato = [
        LancamentoDePontos(p.number, p.created_at, p.total_cents, pontos_por_pedido(p.total_cents))
        for p in pedidos
    ]
    return placar, extrato
