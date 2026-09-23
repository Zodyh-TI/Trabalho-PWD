"""A área da administração.

    GET /api/admin/orders   os pedidos da loja, de todo mundo

Um endpoint só, e é de propósito: o papel de administrador precisava existir
para valer alguma coisa. Papel que não guarda nada é decoração — e decoração
não tem teste, então ninguém descobre quando ela para de funcionar.

O que protege este router não é o prefixo `/admin` no caminho: é a dependência
`AdminDep`, declarada no `APIRouter`. Segurança por nome de rota é a falha que
se descobre quando alguém adivinha a rota.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import SessionDep, admin_atual
from app.api.schemas import PedidoAdminOut
from app.domain.money import Money
from app.domain.orders import OrderStatus
from app.infra.models import Order, OrderItem, User

router = APIRouter(
    prefix="/api/admin",
    tags=["administração"],
    # Na declaração do router, não em cada função. Endpoint novo entra
    # protegido por padrão; proteger um a um é um convite a esquecer o
    # próximo — e o esquecimento não tem sintoma nenhum até ser explorado.
    dependencies=[Depends(admin_atual)],
)


@router.get("/orders", response_model=list[PedidoAdminOut])
async def listar_pedidos(
    session: SessionDep,
    status: Annotated[OrderStatus | None, Query(description="Filtra por situação")] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[PedidoAdminOut]:
    """Os pedidos, do mais novo para o mais velho.

    `limite` tem teto de 200 no próprio schema. Sem teto, `?limite=999999`
    carrega a tabela inteira na memória do processo — e quem vai achar isso
    não é o administrador, é o primeiro robô que testar o parâmetro.
    """
    itens = func.count(OrderItem.id)
    consulta = (
        # O e-mail da conta entra como coluna do join, e não por relação
        # carregada: `Order` não tem `relationship` para `User` justamente
        # para que ninguém leia o dono do pedido sem perceber que está
        # pedindo mais uma consulta por linha.
        select(Order, User.email, itens)
        .outerjoin(OrderItem, OrderItem.order_id == Order.id)
        .outerjoin(User, User.id == Order.user_id)
        # `User.id` no `GROUP BY` junto com `Order.id`: o SQLite aceitaria
        # agrupar só pelo pedido, e o Postgres recusaria a consulta inteira
        # por causa do `User.email`, que não estaria agrupado. Agrupar pelas
        # duas chaves primárias vale nos dois.
        .group_by(Order.id, User.id)
        .order_by(Order.created_at.desc())
        .limit(limite)
    )
    if status is not None:
        consulta = consulta.where(Order.status == status)

    linhas = await session.execute(consulta)
    return [
        PedidoAdminOut(
            number=pedido.number,
            status=pedido.status,
            total=Money(pedido.total_cents).as_decimal,
            created_at=pedido.created_at,
            itens=quantos,
            payer_name=pedido.payer_name,
            payer_email=pedido.payer_email,
            conta=email_da_conta,
        )
        for pedido, email_da_conta, quantos in linhas.all()
    ]
