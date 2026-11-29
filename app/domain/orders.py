"""O pedido e as suas transições.

A máquina de estados é **declarada**, não espalhada por `if`s nos routers. É a
diferença entre "o código provavelmente não deixa pular etapa" e "o código não
consegue pular etapa": qualquer caminho novo precisa aparecer aqui, onde é
revisável de uma olhada.

Não há banco nem framework neste módulo. Testar `PENDING → DELIVERED` estourar
não deve exigir subir Postgres.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class OrderStatus(StrEnum):
    PENDING = "pending"        # criado, estoque reservado, aguardando pagamento
    PAID = "paid"              # pagamento aprovado, reserva virou saída
    SHIPPED = "shipped"        # despachado
    DELIVERED = "delivered"    # entregue
    CANCELED = "canceled"      # cancelado por alguém (cliente ou operação)
    EXPIRED = "expired"        # a reserva venceu antes de o dinheiro entrar


#: Transições permitidas. O que não está aqui não acontece.
#:
#: Três decisões que valem explicação:
#:
#: * `PAID` não volta para `PENDING`. Dinheiro que entrou e precisa voltar é
#:   estorno, que é um evento com nome próprio — não um passo atrás no fluxo.
#: * `EXPIRED` e `CANCELED` são folhas. Pedido morto não ressuscita; o cliente
#:   faz outro. Reaproveitar o pedido antigo é como se perde o rastro de qual
#:   reserva de estoque pertencia a qual tentativa.
#: * `DELIVERED` só vem de `SHIPPED`. Entregar o que nunca despachou é erro de
#:   digitação da operação, e o lugar de barrar isso é aqui.
#: * Pago, enviado ou entregue podem ir para `CANCELED` pela **desistência**
#:   (CDC art. 49): o cliente desiste em até 7 dias do recebimento e o valor
#:   volta. O prazo é conferido em `pode_desistir`, não aqui.
TRANSICOES: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING: frozenset(
        {OrderStatus.PAID, OrderStatus.CANCELED, OrderStatus.EXPIRED}
    ),
    OrderStatus.PAID: frozenset({OrderStatus.SHIPPED, OrderStatus.CANCELED}),
    OrderStatus.SHIPPED: frozenset({OrderStatus.DELIVERED, OrderStatus.CANCELED}),
    OrderStatus.DELIVERED: frozenset({OrderStatus.CANCELED}),
    OrderStatus.CANCELED: frozenset(),
    OrderStatus.EXPIRED: frozenset(),
}

#: Estados em que a reserva de estoque ainda está de pé. Fora deles, ou a peça
#: saiu (COMMIT) ou voltou para a vitrine (RELEASE) — nunca fica presa.
COM_RESERVA = frozenset({OrderStatus.PENDING})

#: Estados finais: não sai mais dali, e nenhum job precisa olhar de novo.
#: (`DELIVERED` ainda aceita a desistência, mas nenhum job automático o move.)
FINAIS = frozenset(
    {OrderStatus.DELIVERED, OrderStatus.CANCELED, OrderStatus.EXPIRED}
)

#: Estados em que o dinheiro entrou.
PAGOS = frozenset({OrderStatus.PAID, OrderStatus.SHIPPED, OrderStatus.DELIVERED})

#: Prazo do direito de arrependimento em compra fora do estabelecimento
#: (Código de Defesa do Consumidor, art. 49), contado do recebimento.
PRAZO_DE_DESISTENCIA = timedelta(days=7)


def desistir_ate(status: OrderStatus, entrega_prevista: datetime | None) -> datetime | None:
    """Até quando o cliente pode desistir, ou `None` se a desistência não cabe.

    - Pendente: pode cancelar a qualquer momento (ainda não pagou), sem prazo.
    - Pago, enviado ou entregue: até 7 dias depois da entrega. Enquanto a
      encomenda não chegou, o prazo nem começou a correr.
    - Cancelado ou expirado: não há o que desistir.
    """
    if status in PAGOS and entrega_prevista is not None:
        return entrega_prevista + PRAZO_DE_DESISTENCIA
    return None


def pode_desistir(status: OrderStatus, entrega_prevista: datetime | None, agora: datetime) -> bool:
    if status is OrderStatus.PENDING:
        return True
    limite = desistir_ate(status, entrega_prevista)
    return limite is not None and agora <= limite


class InvalidTransitionError(Exception):
    """Transição que a máquina de estados não declara."""

    def __init__(self, de: OrderStatus, para: OrderStatus) -> None:
        self.de = de
        self.para = para
        permitidas = ", ".join(sorted(TRANSICOES[de])) or "nenhuma (estado final)"
        super().__init__(f"{de} → {para} não é permitida. Daqui só se vai para: {permitidas}")


def pode_ir(de: OrderStatus, para: OrderStatus) -> bool:
    return para in TRANSICOES[de]


def transicionar(de: OrderStatus, para: OrderStatus) -> OrderStatus:
    """Devolve o estado novo, ou estoura.

    Transição para o mesmo estado também é recusada, e de propósito: em
    checkout, "aplicar duas vezes" quase nunca é inofensivo — é reentrega de
    webhook, e quem trata isso é a tabela de eventos processados, não um
    `if igual: return`.
    """
    if not pode_ir(de, para):
        raise InvalidTransitionError(de, para)
    return para


@dataclass(frozen=True, slots=True)
class LinhaDoPedido:
    """Uma linha congelada no momento da compra.

    Guarda nome e preço **copiados**, não referenciados. O catálogo muda: se o
    pedido apontasse para o preço atual da variante, o histórico de compra
    mudaria junto com a próxima promoção — e a nota fiscal de ontem passaria a
    discordar do que foi cobrado.
    """

    sku: str
    nome: str
    medida: str
    cor: str
    preco_unitario_cents: int
    quantidade: int

    def __post_init__(self) -> None:
        if self.quantidade <= 0:
            raise ValueError("linha de pedido com quantidade não positiva")
        if self.preco_unitario_cents < 0:
            raise ValueError("preço unitário negativo")

    @property
    def total_cents(self) -> int:
        return self.preco_unitario_cents * self.quantidade
