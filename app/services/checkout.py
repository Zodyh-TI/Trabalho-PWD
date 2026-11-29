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

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm import selectinload

from app.domain.address import Endereco
from app.domain.orders import (
    COM_RESERVA,
    PAGOS,
    OrderStatus,
    pode_desistir,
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
from app.domain.tracking import DURACAO_TOTAL, CepForaDeCoberturaError, destino_por_cep
from app.infra.db import travar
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


class LimiteDePedidosError(CheckoutError):
    """Conta com pedidos demais aguardando pagamento."""


class TentativasDeCartaoError(CheckoutError):
    """Cartões recusados demais: cara de teste de cartão roubado (carding)."""


#: Pedidos aguardando pagamento por conta. Cada um segura estoque por 15 min;
#: sem teto, uma conta prendia a vitrine inteira sem pagar (OWASP OAT-021).
MAX_PEDIDOS_PENDENTES = 3

#: Cartões recusados aceitos num mesmo pedido, e por conta em uma hora. Testar
#: uma lista de cartões roubados é exatamente uma sequência de recusas
#: (OWASP OAT-001 "Carding"). Quem erra o cartão de verdade erra uma ou duas
#: vezes e passa para o Pix.
MAX_RECUSAS_POR_PEDIDO = 3
MAX_RECUSAS_POR_CONTA_HORA = 6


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


def _saldo_da_variante(session: Session, variant: Variant) -> int:
    entradas = variant.to_domain_entries()
    return compute_balance(entradas).available


def criar_pedido(
    session: Session,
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
    if any(i.quantidade <= 0 for i in dados.itens):
        raise CheckoutError("quantidade inválida")

    # O mesmo SKU em duas linhas vira uma linha só. Conferidas separadas, cada
    # linha via o saldo inteiro e o pedido reservava além do estoque.
    quantidades: dict[str, int] = {}
    for item in dados.itens:
        quantidades[item.sku] = quantidades.get(item.sku, 0) + item.quantidade
    itens = [ItemPedido(sku, q) for sku, q in quantidades.items()]

    cep = normalizar_cep(dados.cep)

    # Trava as variantes ANTES de olhar idempotência e saldo: quem chega junto
    # espera aqui e, ao passar, já vê a reserva e o pedido de quem chegou antes.
    skus = list(quantidades)
    travar(session, Variant, session.scalars(select(Variant.id).where(Variant.sku.in_(skus))).all())

    existente = _por_chave(session, idempotency_key)
    if existente is not None:
        # A chave é global na tabela. Sem esta conferência, quem reusasse a
        # chave de outra pessoa receberia o pedido dela de volta — um IDOR
        # pela porta da idempotência.
        if existente.user_id != usuario_id:
            session.rollback()
            raise CheckoutError("Idempotency-Key já usada; gere uma nova")
        session.commit()  # solta a trava
        return existente, False

    if usuario_id is not None:
        pendentes = session.scalar(
            select(func.count(Order.id)).where(
                Order.user_id == usuario_id,
                Order.status == OrderStatus.PENDING,
                Order.reserved_until > datetime.now(UTC),
            )
        )
        if (pendentes or 0) >= MAX_PEDIDOS_PENDENTES:
            session.rollback()
            raise LimiteDePedidosError(
                f"Você já tem {pendentes} pedidos aguardando pagamento. "
                "Pague ou cancele um deles antes de abrir outro."
            )

    # `with_for_update` é o lock pessimista no SKU. No Postgres vira
    # `SELECT ... FOR UPDATE` e é o que impede dois checkouts de reservarem a
    # mesma última peça. No SQLite o dialeto ignora a cláusula, e a garantia
    # que sobra é o lock de escrita da transação — mais grosso, mesmo efeito
    # para uma peça só. O código já está escrito para o banco de produção.
    resultado = session.execute(
        # `selectinload` do produto: `Variant.price` cai no preço-base do
        # produto quando a variante não tem preço próprio, e `OrderItem.name`
        # copia o nome dele. Carregar junto evita uma consulta por item.
        select(Variant)
        .where(Variant.sku.in_(skus))
        .options(selectinload(Variant.product), selectinload(Variant.stock_entries))
        .with_for_update()
        .execution_options(populate_existing=True)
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
    for item in itens:
        variante = variantes[item.sku]
        if not variante.active:
            raise CheckoutError(f"{item.sku} não está mais à venda")

        disponivel = _saldo_da_variante(session, variante)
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
    pedido.shipping_cents = calcular_frete(cep, subtotal, len(itens))
    pedido.total_cents = pedido.subtotal_cents + pedido.shipping_cents

    try:
        session.add(pedido)
        session.flush()
        for item in itens:
            session.add(
                StockEntryRow(
                    variant_id=variantes[item.sku].id,
                    kind=StockEntryKind.RESERVE,
                    quantity=item.quantidade,
                    reference=pedido.number,
                )
            )
        session.commit()
    except IntegrityError:
        # Corrida na mesma chave: o outro request ganhou o UNIQUE. Devolve o
        # pedido dele, que é exatamente o que o cliente espera de um duplo
        # clique — um pedido, não um erro.
        session.rollback()
        vencedor = _por_chave(session, idempotency_key)
        if vencedor is None:
            raise
        return vencedor, False

    session.refresh(pedido)
    return pedido, True


def _por_chave(session: Session, chave: str) -> Order | None:
    resultado = session.execute(
        select(Order).where(Order.idempotency_key == chave)
    )
    return resultado.scalars().unique().one_or_none()


def buscar_pedido(session: Session, numero: str) -> Order | None:
    resultado = session.execute(select(Order).where(Order.number == numero))
    return resultado.scalars().unique().one_or_none()


# ----------------------------------------------------------------- cobrança


def abrir_cobranca(
    session: Session,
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
    # Trava o pedido e relê o status: oito abas pagando ao mesmo tempo viam
    # todas "pendente" e o cartão era cobrado oito vezes.
    travar(session, Order, [pedido.id])
    session.refresh(pedido)
    if pedido.status is not OrderStatus.PENDING:
        session.rollback()
        raise CheckoutError(f"pedido {pedido.number} não está aguardando pagamento")
    if metodo is PaymentMethod.CARD:
        _conferir_recusas(session, pedido)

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
        _aprovar(session, pedido)

    session.commit()
    session.refresh(cobranca)
    return cobranca


def _conferir_recusas(session: Session, pedido: Order) -> None:
    recusadas = PaymentRow.status == PaymentStatus.DECLINED
    no_pedido = session.scalar(
        select(func.count(PaymentRow.id)).where(PaymentRow.order_id == pedido.id, recusadas)
    )
    if (no_pedido or 0) >= MAX_RECUSAS_POR_PEDIDO:
        session.rollback()
        raise TentativasDeCartaoError(
            "Cartões recusados demais neste pedido. Pague com Pix ou fale com o atendimento."
        )
    if pedido.user_id is None:
        return
    na_conta = session.scalar(
        select(func.count(PaymentRow.id))
        .join(Order, Order.id == PaymentRow.order_id)
        .where(
            Order.user_id == pedido.user_id,
            recusadas,
            PaymentRow.created_at > datetime.now(UTC) - timedelta(hours=1),
        )
    )
    if (na_conta or 0) >= MAX_RECUSAS_POR_CONTA_HORA:
        session.rollback()
        raise TentativasDeCartaoError(
            "Cartões recusados demais na última hora. Tente de novo mais tarde ou pague com Pix."
        )


def _aprovar(session: Session, pedido: Order) -> None:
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

    _abrir_remessa(session, pedido)


def _codigo_de_rastreio() -> str:
    """O código que o cliente informa no suporte.

    Formato de encomenda internacional: duas letras de serviço, nove
    dígitos, duas letras do país de origem. Não é padrão UPU de verdade —
    não há dígito verificador — mas tem a forma certa, que é o que uma tela
    de rastreio precisa para parecer o que é.
    """
    return f"DR{secrets.randbelow(10**9):09d}CH"


def _abrir_remessa(session: Session, pedido: Order) -> None:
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


def _liberar(session: Session, pedido: Order, destino: OrderStatus) -> None:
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


def aplicar_evento(
    session: Session,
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
        session.flush()
    except IntegrityError:
        session.rollback()
        return ResultadoDoEvento(False, None, "evento já processado")

    resultado = session.execute(
        select(PaymentRow).where(
            PaymentRow.provider == provider,
            PaymentRow.provider_id == evento.provider_id,
        )
    )
    cobranca = resultado.scalars().unique().one_or_none()
    if cobranca is None:
        session.commit()
        return ResultadoDoEvento(False, None, "cobrança desconhecida")

    # O pedido pode estar na sessão desde antes (a rota já o carregou para
    # conferir o dono): trava e relê, senão aprovação e expiração simultâneas
    # viam as duas "pendente" e o estoque recebia baixa E devolução.
    travar(session, Order, [cobranca.order_id])
    pedido = session.get(Order, cobranca.order_id, populate_existing=True)
    if pedido is not None:
        session.refresh(cobranca)
        cobranca.status = evento.status
        if evento.message:
            cobranca.message = evento.message
    if pedido is None:
        session.commit()
        return ResultadoDoEvento(False, None, "pedido desconhecido")

    # Evento que chega para pedido que já saiu de PENDING não é erro: é
    # corrida normal entre o retorno síncrono e o webhook. Registra e sai.
    if pedido.status is not OrderStatus.PENDING:
        session.commit()
        return ResultadoDoEvento(False, pedido, f"pedido já está {pedido.status}")

    match evento.status:
        case PaymentStatus.APPROVED:
            _aprovar(session, pedido)
            motivo = "pagamento aprovado"
        case PaymentStatus.EXPIRED:
            _liberar(session, pedido, OrderStatus.EXPIRED)
            motivo = "cobrança expirada, estoque liberado"
        case PaymentStatus.DECLINED:
            # Recusa não mata o pedido: o cliente tenta outro cartão, e a
            # reserva continua de pé até o prazo dela.
            motivo = "pagamento recusado, pedido segue aguardando"
        case _:
            motivo = f"status {evento.status} registrado"

    session.commit()
    return ResultadoDoEvento(True, pedido, motivo)


def expirar_vencidos(session: Session, agora: datetime | None = None) -> int:
    """Solta a reserva dos pedidos cujo prazo passou.

    Em produção isto é um job. Aqui roda a cada consulta de pedido, que é o
    bastante para a demonstração e tem a vantagem de ser observável: dá para
    ver a peça voltar para a vitrine sem esperar um agendador.
    """
    limite = agora or datetime.now(UTC)
    filtro = (
        Order.status == OrderStatus.PENDING,
        Order.reserved_until.is_not(None),
        Order.reserved_until < limite,
    )
    candidatos = session.scalars(select(Order.id).where(*filtro)).all()
    if not candidatos:
        return 0
    # Várias abas abrindo o mesmo pedido vencido: trava e relê, senão cada uma
    # devolvia a reserva de novo e o estoque ficava com reserva negativa.
    travar(session, Order, candidatos)
    resultado = session.execute(
        select(Order)
        .where(Order.id.in_(candidatos), *filtro)
        .execution_options(populate_existing=True)
    )
    vencidos = list(resultado.scalars().unique().all())
    for pedido in vencidos:
        _liberar(session, pedido, OrderStatus.EXPIRED)
    session.commit()  # grava as devoluções, ou só solta a trava
    return len(vencidos)


# --------------------------------------------------------------- desistência


def entrega_prevista(pedido: Order) -> datetime | None:
    """Quando a encomenda chega: início da remessa + duração do trajeto simulado."""
    if pedido.shipment is None:
        return None
    return pedido.shipment.started_at + timedelta(seconds=DURACAO_TOTAL)


def desistir(session: Session, pedido: Order, agora: datetime | None = None) -> str:
    """Desistência da compra (CDC art. 49). Devolve o protocolo.

    - Pendente: cancela e devolve a reserva de estoque na hora.
    - Pago/enviado/entregue, até 7 dias depois da entrega: cancela e estorna a
      cobrança aprovada (o gateway simulado marca como estornada). O estoque
      **não** volta sozinho: a peça ainda está com o cliente ou a caminho; a
      operação lança a entrada no painel quando ela chegar de volta.

    Os pontos do DROP Clube saem sozinhos: são calculados só de pedidos pagos.
    """
    agora = agora or datetime.now(UTC)
    travar(session, Order, [pedido.id])
    session.refresh(pedido)
    if not pode_desistir(pedido.status, entrega_prevista(pedido), agora):
        session.rollback()
        if pedido.status in PAGOS:
            raise CheckoutError(
                "O prazo de 7 dias para desistir desta compra já passou. "
                "Para defeito ou garantia, fale com o atendimento."
            )
        raise CheckoutError(f"Este pedido está {pedido.status.value} e não admite desistência.")

    if pedido.status is OrderStatus.PENDING:
        _liberar(session, pedido, OrderStatus.CANCELED)
        for cobranca in pedido.payments:
            if cobranca.status is PaymentStatus.PENDING:
                cobranca.status = PaymentStatus.EXPIRED
                cobranca.message = "Pedido cancelado pelo cliente"
    else:
        pedido.status = transicionar(pedido.status, OrderStatus.CANCELED)
        for cobranca in pedido.payments:
            if cobranca.status is PaymentStatus.APPROVED:
                cobranca.status = PaymentStatus.REFUNDED
                cobranca.message = "Estornado: desistência da compra (CDC art. 49)"
    session.commit()
    return f"DES-{pedido.number.removeprefix('DRP-')}-{agora:%d%m%H%M}"


def prazo_da_reserva() -> timedelta:
    return VALIDADE_PIX
