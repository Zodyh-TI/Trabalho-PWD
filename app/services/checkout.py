"""Checkout, cobrança e baixa de estoque.

As três regras que esta camada existe para garantir:

1. **O preço é do servidor.** O que o navegador manda é sugestão. Sempre.
2. **A peça é reservada antes de a cobrança abrir.** Cobrar por algo que
   acabou de sair do estoque é o pior desfecho possível para o cliente.
3. **Nada é aplicado duas vezes.** Duplo clique não gera dois pedidos;
   reentrega de webhook não aprova dois pagamentos. As duas garantias são
   do banco (UNIQUE), não de um `if` em Python.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_hex

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.address import Endereco
from app.domain.orders import (
    COM_RESERVA,
    OrderStatus,
    transicionar,
)
from app.domain.payments import (
    VALIDADE_PIX,
    PaymentEvent,
    PaymentGateway,
    PaymentIntent,
    PaymentMethod,
    PaymentStatus,
)
from app.domain.stock import InsufficientStockError, StockEntryKind, compute_balance
from app.domain.tracking import CepForaDeCoberturaError, destino_por_cep
from app.infra.models import (
    Order,
    OrderItem,
    PaymentRow,
    ProcessedEvent,
    Shipment,
    StockEntryRow,
    Variant,
)


class CheckoutError(Exception):
    """Pedido que não pode ser criado como veio."""


@dataclass(frozen=True, slots=True)
class ItemPedido:
    sku: str
    quantidade: int


@dataclass(frozen=True, slots=True)
class DadosDoPedido:
    nome: str
    email: str
    cep: str
    endereco: Endereco
    itens: list[ItemPedido]


# --------------------------------------------------------------------- frete

#: Frete simulado por faixa de CEP. Não é tabela de transportadora: é o
#: suficiente para o checkout fechar com um valor coerente, que é o escopo
#: declarado no PLANO. Frete real é problema de operação com CNPJ.
FAIXAS_DE_FRETE: tuple[tuple[int, int, int], ...] = (
    (1000000, 19999999, 2490),   # SP
    (20000000, 28999999, 2990),  # RJ / ES
    (30000000, 39999999, 3290),  # MG
    (40000000, 65999999, 4490),  # Nordeste
    (66000000, 69999999, 5890),  # Norte
    (70000000, 79999999, 3690),  # Centro-Oeste
    (80000000, 99999999, 3290),  # Sul
)

#: Acima disto o frete é cortesia — é a regra que a barra de avisos anuncia.
FRETE_GRATIS_ACIMA_DE = 89900


def normalizar_cep(cep: str) -> str:
    digitos = "".join(c for c in cep if c.isdigit())
    if len(digitos) != 8:
        raise CheckoutError("CEP precisa ter oito dígitos")
    return f"{digitos[:5]}-{digitos[5:]}"


def calcular_frete(cep: str, subtotal_cents: int, volumes: int) -> int:
    """Frete simulado: faixa de CEP mais um adicional por volume.

    O adicional por volume existe para o número não ser sempre o mesmo e dar
    a sensação certa — carrinho grande custa mais para despachar.
    """
    if subtotal_cents >= FRETE_GRATIS_ACIMA_DE:
        return 0

    numero = int(cep.replace("-", ""))
    for inicio, fim, valor in FAIXAS_DE_FRETE:
        if inicio <= numero <= fim:
            return valor + max(volumes - 1, 0) * 490
    raise CheckoutError("CEP fora das faixas atendidas")


# ------------------------------------------------------------------- pedido


def _numero_de_pedido() -> str:
    """Número visível ao cliente.

    Aleatório, e não sequencial, de propósito: pedido número 7 conta para o
    mundo quantos pedidos a loja já teve.
    """
    return f"DRP-{datetime.now(UTC):%y%m}-{token_hex(3).upper()}"


async def _saldo_da_variante(session: AsyncSession, variant: Variant) -> int:
    entradas = variant.to_domain_entries()
    return compute_balance(entradas).available


async def criar_pedido(
    session: AsyncSession,
    dados: DadosDoPedido,
    idempotency_key: str,
    usuario_id: int | None = None,
) -> tuple[Order, bool]:
    """Cria o pedido e reserva o estoque. Devolve `(pedido, criado_agora)`.

    `criado_agora` é falso quando a mesma `Idempotency-Key` já tinha criado
    um pedido: o segundo clique recebe o primeiro pedido, não um novo.

    `usuario_id` é o dono, quando há um logado. Padrão `None` e assinatura
    opcional porque comprar sem conta continua sendo o caminho principal da
    loja — a Fase 2 acrescentou a conta, não a exigiu. O nome e o e-mail do
    pagador continuam vindo do formulário mesmo para quem está logado: quem
    compra presente manda para outro endereço e em outro nome, e sobrescrever
    com os dados da conta seria adivinhar.
    """
    if not dados.itens:
        raise CheckoutError("carrinho vazio")

    existente = await _por_chave(session, idempotency_key)
    if existente is not None:
        # A chave é global na tabela. Sem esta conferência, quem reusasse a
        # chave de outra pessoa receberia o pedido dela de volta — um IDOR
        # pela porta da idempotência.
        if existente.user_id != usuario_id:
            raise CheckoutError("Idempotency-Key já usada; gere uma nova")
        return existente, False

    cep = normalizar_cep(dados.cep)

    # `with_for_update` é o lock pessimista no SKU. No Postgres vira
    # `SELECT ... FOR UPDATE` e é o que impede dois checkouts de reservarem a
    # mesma última peça. No SQLite o dialeto ignora a cláusula, e a garantia
    # que sobra é o lock de escrita da transação — mais grosso, mesmo efeito
    # para uma peça só. O código já está escrito para o banco de produção.
    skus = [i.sku for i in dados.itens]
    resultado = await session.execute(
        # `selectinload` do produto não é otimização: `Variant.price` cai no
        # preço-base do produto quando a variante não tem preço próprio, e
        # `OrderItem.name` copia o nome dele. Sem carregar aqui, o acesso
        # dispara lazy load dentro do contexto async e estoura MissingGreenlet.
        select(Variant)
        .where(Variant.sku.in_(skus))
        .options(selectinload(Variant.product))
        .with_for_update()
    )
    variantes = {v.sku: v for v in resultado.scalars().unique().all()}

    faltando = sorted(set(skus) - set(variantes))
    if faltando:
        raise CheckoutError(f"SKU inexistente: {', '.join(faltando)}")

    pedido = Order(
        number=_numero_de_pedido(),
        idempotency_key=idempotency_key,
        status=OrderStatus.PENDING,
        user_id=usuario_id,
        payer_name=dados.nome.strip(),
        payer_email=dados.email.strip().lower(),
        zip_code=cep,
        street=dados.endereco.logradouro,
        street_number=dados.endereco.numero,
        complement=dados.endereco.complemento,
        district=dados.endereco.bairro,
        city=dados.endereco.cidade,
        state=dados.endereco.uf,
        reserved_until=datetime.now(UTC) + VALIDADE_PIX,
    )

    subtotal = 0
    for item in dados.itens:
        if item.quantidade <= 0:
            raise CheckoutError(f"quantidade inválida para {item.sku}")

        variante = variantes[item.sku]
        if not variante.active:
            raise CheckoutError(f"{item.sku} não está mais à venda")

        disponivel = await _saldo_da_variante(session, variante)
        if disponivel < item.quantidade:
            raise InsufficientStockError(item.sku, item.quantidade, disponivel)

        # O preço vem da variante, agora. O que o navegador mandou não é nem
        # consultado — nem chega até aqui, e é de propósito.
        preco = variante.price.cents
        subtotal += preco * item.quantidade

        pedido.items.append(
            OrderItem(
                variant_id=variante.id,
                sku=variante.sku,
                name=variante.product.name,
                size=variante.size,
                color=variante.color,
                unit_price_cents=preco,
                quantity=item.quantidade,
            )
        )

    pedido.subtotal_cents = subtotal
    pedido.shipping_cents = calcular_frete(cep, subtotal, len(dados.itens))
    pedido.total_cents = pedido.subtotal_cents + pedido.shipping_cents

    session.add(pedido)
    await session.flush()

    for item in dados.itens:
        session.add(
            StockEntryRow(
                variant_id=variantes[item.sku].id,
                kind=StockEntryKind.RESERVE,
                quantity=item.quantidade,
                reference=pedido.number,
            )
        )

    try:
        await session.commit()
    except IntegrityError:
        # Corrida na mesma chave: o outro request ganhou o UNIQUE. Devolve o
        # pedido dele, que é exatamente o que o cliente espera de um duplo
        # clique — um pedido, não um erro.
        await session.rollback()
        vencedor = await _por_chave(session, idempotency_key)
        if vencedor is None:
            raise
        return vencedor, False

    await session.refresh(pedido)
    return pedido, True


async def _por_chave(session: AsyncSession, chave: str) -> Order | None:
    resultado = await session.execute(
        select(Order).where(Order.idempotency_key == chave)
    )
    return resultado.scalars().unique().one_or_none()


async def buscar_pedido(session: AsyncSession, numero: str) -> Order | None:
    resultado = await session.execute(select(Order).where(Order.number == numero))
    return resultado.scalars().unique().one_or_none()


# ----------------------------------------------------------------- cobrança


async def abrir_cobranca(
    session: AsyncSession,
    pedido: Order,
    metodo: PaymentMethod,
    gateway: PaymentGateway,
    card_token: str | None = None,
) -> PaymentRow:
    """Abre a cobrança no gateway e persiste o resultado.

    Cartão resolve na hora; Pix nasce pendente e espera o webhook. Quando o
    cartão já volta aprovado, a baixa de estoque acontece aqui mesmo — não
    faz sentido esperar um evento que a loja já conhece.
    """
    if pedido.status is not OrderStatus.PENDING:
        raise CheckoutError(f"pedido {pedido.number} não está aguardando pagamento")

    intent = PaymentIntent(
        order_number=pedido.number,
        # O valor cobrado é o total gravado no pedido, calculado pelo
        # servidor no checkout. Nenhum caminho deixa o cliente escolhê-lo.
        amount_cents=pedido.total_cents,
        method=metodo,
        payer_email=pedido.payer_email,
        card_token=card_token,
    )
    resultado = gateway.create(intent)

    cobranca = PaymentRow(
        order_id=pedido.id,
        provider=gateway.name,
        provider_id=resultado.provider_id,
        method=metodo,
        status=resultado.status,
        amount_cents=pedido.total_cents,
        message=resultado.message,
        qr_payload=resultado.qr_payload or "",
        expires_at=resultado.expires_at,
    )
    session.add(cobranca)

    if resultado.status is PaymentStatus.APPROVED:
        await _aprovar(session, pedido)

    await session.commit()
    await session.refresh(cobranca)
    return cobranca


async def _aprovar(session: AsyncSession, pedido: Order) -> None:
    """Pagamento entrou: pedido vira PAID, a reserva vira saída e a remessa
    começa a andar.

    COMMIT e não um segundo RESERVE: a peça deixa o depósito e sai dos dois
    contadores de uma vez. Ver `compute_balance`.
    """
    pedido.status = transicionar(pedido.status, OrderStatus.PAID)
    pedido.reserved_until = None

    for item in pedido.items:
        if item.variant_id is None:
            continue
        session.add(
            StockEntryRow(
                variant_id=item.variant_id,
                kind=StockEntryKind.COMMIT,
                quantity=item.quantity,
                reference=pedido.number,
            )
        )

    await _abrir_remessa(session, pedido)


def _codigo_de_rastreio() -> str:
    """O código que o cliente informa no suporte.

    Formato de encomenda internacional: duas letras de serviço, nove
    dígitos, duas letras do país de origem. Não é padrão UPU de verdade —
    não há dígito verificador — mas tem a forma certa, que é o que uma tela
    de rastreio precisa para parecer o que é.
    """
    return f"DR{secrets.randbelow(10**9):09d}CH"


async def _abrir_remessa(session: AsyncSession, pedido: Order) -> None:
    """Cria a remessa do pedido pago. Idempotente por construção: o UNIQUE
    em `order_id` recusaria a segunda, mas a checagem evita chegar lá."""
    if pedido.shipment is not None:
        return

    try:
        destino = destino_por_cep(pedido.zip_code)
    except CepForaDeCoberturaError:
        # Pagamento aprovado não pode ser desfeito porque a geografia do CEP
        # não foi resolvida. Fica sem remessa, e a tela de rastreio diz isso
        # — é muito melhor que estornar uma cobrança boa.
        return

    session.add(
        Shipment(
            order_id=pedido.id,
            code=_codigo_de_rastreio(),
            zip_code=pedido.zip_code,
            dest_name=destino.nome,
            dest_uf=destino.uf,
            dest_lat=destino.lat,
            dest_lon=destino.lon,
            started_at=datetime.now(UTC),
        )
    )


async def _liberar(session: AsyncSession, pedido: Order, destino: OrderStatus) -> None:
    """Pedido morreu: a peça volta para a vitrine.

    Só solta quando o pedido ainda segurava reserva. Soltar duas vezes
    deixaria `reserved` negativo, e o ledger recusa esse estado —
    corretamente, porque ele descreve peça que nunca foi presa.
    """
    segurava = pedido.status in COM_RESERVA
    pedido.status = transicionar(pedido.status, destino)
    pedido.reserved_until = None

    if not segurava:
        return

    for item in pedido.items:
        if item.variant_id is None:
            continue
        session.add(
            StockEntryRow(
                variant_id=item.variant_id,
                kind=StockEntryKind.RELEASE,
                quantity=item.quantity,
                reference=pedido.number,
            )
        )


# ------------------------------------------------------------------ webhook


@dataclass(frozen=True, slots=True)
class ResultadoDoEvento:
    aplicado: bool
    pedido: Order | None
    motivo: str


async def aplicar_evento(
    session: AsyncSession,
    evento: PaymentEvent,
    provider: str,
) -> ResultadoDoEvento:
    """Aplica um evento de pagamento, uma vez só.

    A trava é o INSERT em `processed_events`: se o UNIQUE recusar, o evento
    já foi aplicado e a resposta é 200 sem efeito. Tem que ser 200 — 4xx faz
    o PSP reentregar para sempre.
    """
    session.add(
        ProcessedEvent(
            event_id=evento.event_id,
            provider=provider,
            provider_id=evento.provider_id,
            status=evento.status,
        )
    )
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        return ResultadoDoEvento(False, None, "evento já processado")

    resultado = await session.execute(
        select(PaymentRow).where(
            PaymentRow.provider == provider,
            PaymentRow.provider_id == evento.provider_id,
        )
    )
    cobranca = resultado.scalars().unique().one_or_none()
    if cobranca is None:
        await session.commit()
        return ResultadoDoEvento(False, None, "cobrança desconhecida")

    cobranca.status = evento.status
    if evento.message:
        cobranca.message = evento.message

    pedido = await session.get(Order, cobranca.order_id)
    if pedido is None:
        await session.commit()
        return ResultadoDoEvento(False, None, "pedido desconhecido")

    # Evento que chega para pedido que já saiu de PENDING não é erro: é
    # corrida normal entre o retorno síncrono e o webhook. Registra e sai.
    if pedido.status is not OrderStatus.PENDING:
        await session.commit()
        return ResultadoDoEvento(False, pedido, f"pedido já está {pedido.status}")

    match evento.status:
        case PaymentStatus.APPROVED:
            await _aprovar(session, pedido)
            motivo = "pagamento aprovado"
        case PaymentStatus.EXPIRED:
            await _liberar(session, pedido, OrderStatus.EXPIRED)
            motivo = "cobrança expirada, estoque liberado"
        case PaymentStatus.DECLINED:
            # Recusa não mata o pedido: o cliente tenta outro cartão, e a
            # reserva continua de pé até o prazo dela.
            motivo = "pagamento recusado, pedido segue aguardando"
        case _:
            motivo = f"status {evento.status} registrado"

    await session.commit()
    return ResultadoDoEvento(True, pedido, motivo)


async def expirar_vencidos(session: AsyncSession, agora: datetime | None = None) -> int:
    """Solta a reserva dos pedidos cujo prazo passou.

    Em produção isto é um job. Aqui roda a cada consulta de pedido, que é o
    bastante para a demonstração e tem a vantagem de ser observável: dá para
    ver a peça voltar para a vitrine sem esperar um agendador.
    """
    limite = agora or datetime.now(UTC)
    resultado = await session.execute(
        select(Order).where(
            Order.status == OrderStatus.PENDING,
            Order.reserved_until.is_not(None),
            Order.reserved_until < limite,
        )
    )
    vencidos = list(resultado.scalars().unique().all())
    for pedido in vencidos:
        await _liberar(session, pedido, OrderStatus.EXPIRED)
    if vencidos:
        await session.commit()
    return len(vencidos)


def prazo_da_reserva() -> timedelta:
    return VALIDADE_PIX
