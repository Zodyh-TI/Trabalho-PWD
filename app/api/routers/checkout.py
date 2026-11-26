"""Checkout, cobrança e webhook.

Os quatro endpoints desta fase:

    POST /api/checkout                cria o pedido e reserva o estoque
    POST /api/orders/{n}/payments     abre a cobrança (Pix ou cartão)
    GET  /api/orders/{n}              consulta o pedido
    POST /api/webhooks/payments       recebe o evento do PSP, uma vez só

E um que só existe porque a loja é uma demonstração:

    POST /api/orders/{n}/simulate     dispara o evento que o banco dispararia

Proteção (trabalho final):

- `POST /checkout` exige login e grava o dono em `order.user_id`.
- Toda rota `/orders/{n}/...` passa por `PedidoDoUsuarioDep`
  (`app/api/deps.py`): quem não é dono recebe 404, o admin passa.
- `/simulate` só existe com `DEMO_PAGAMENTOS=true`.
- `/webhooks/payments` é público, mas exige `X-Webhook-Secret`.

Esse último é o que torna o Pix observável sem banco de verdade do outro
lado. Ele monta o mesmo payload que o PSP mandaria e chama o **mesmo**
caminho do webhook — não um atalho que pula a idempotência. Simulação que
desvia do código de produção não prova nada sobre o código de produção.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    EmailSenderDep,
    PedidoDoUsuarioDep,
    SessionDep,
    SettingsDep,
    UsuarioDep,
)
from app.api.schemas import (
    CheckoutIn,
    EnderecoOut,
    OrderItemOut,
    OrderOut,
    PagamentoIn,
    ParadaOut,
    PaymentOut,
    PontoOut,
    PosicaoOut,
    TrackingOut,
    WebhookIn,
    WebhookOut,
)
from app.config import Settings
from app.domain import tracking
from app.domain.address import Endereco, EnderecoInvalidoError
from app.domain.mail import EmailSender
from app.domain.money import Money
from app.domain.orders import OrderStatus
from app.domain.payments import FakeGateway, PaymentMethod, PaymentStatus
from app.domain.stock import InsufficientStockError
from app.infra.models import Order
from app.services import checkout as servico
from app.services.notify import enviar_comprovante

router = APIRouter(prefix="/api", tags=["checkout"])

#: O gateway da vez. Trocar por `MercadoPagoGateway()` é uma linha — é para
#: isso que o contrato é um Protocol. Nenhum endpoint abaixo sabe qual é.
GATEWAY = FakeGateway()


async def _comprovante_se_pago(
    session: AsyncSession,
    resultado: servico.ResultadoDoEvento,
    sender: EmailSender,
    settings: Settings,
) -> None:
    """Dispara o comprovante quando o evento acabou de deixar o pedido pago.

    Os dois caminhos que aprovam pagamento — webhook do PSP e o endpoint de
    simulação — passam por aqui, e é de propósito: o botão da demo tem que
    produzir exatamente o que o PSP produziria, inclusive o e-mail. Caminho
    de demonstração que pula o comprovante não prova que o comprovante sai.

    `aplicado` falso quer dizer evento repetido ou pedido que já não estava
    pendente. Nos dois casos não há nada novo a comunicar.
    """
    if not resultado.aplicado or resultado.pedido is None:
        return
    if resultado.pedido.status is not OrderStatus.PAID:
        return
    await enviar_comprovante(session, resultado.pedido, sender, settings)


def _endereco_de(pedido: Order) -> EnderecoOut | None:
    """Monta o endereço de saída, ou nada.

    Pedido anterior à Fase 4.2 não tem endereço: as colunas entraram com
    string vazia nas linhas que já existiam. `Endereco` recusaria isso, e com
    razão — então o que sai é `None`, que a tela sabe tratar, em vez de um
    endereço de mentira que passa despercebido.
    """
    if not pedido.street:
        return None
    endereco = Endereco(
        logradouro=pedido.street,
        numero=pedido.street_number,
        complemento=pedido.complement,
        bairro=pedido.district,
        cidade=pedido.city,
        uf=pedido.state,
        cep=pedido.zip_code,
    )
    return EnderecoOut(
        logradouro=endereco.logradouro,
        numero=endereco.numero,
        complemento=endereco.complemento,
        bairro=endereco.bairro,
        cidade=endereco.cidade,
        uf=endereco.uf,
        cep=endereco.cep,
        linha_1=endereco.linha_1,
        linha_2=endereco.linha_2,
    )


def _saida(pedido: Order) -> OrderOut:
    return OrderOut(
        number=pedido.number,
        status=pedido.status,
        payer_name=pedido.payer_name,
        payer_email=pedido.payer_email,
        zip_code=pedido.zip_code,
        endereco=_endereco_de(pedido),
        receipt_sent_at=pedido.receipt_sent_at,
        subtotal=Money(pedido.subtotal_cents).as_decimal,
        shipping=Money(pedido.shipping_cents).as_decimal,
        total=Money(pedido.total_cents).as_decimal,
        created_at=pedido.created_at,
        reserved_until=pedido.reserved_until,
        items=[
            OrderItemOut(
                sku=i.sku,
                name=i.name,
                size=i.size,
                color=i.color,
                unit_price=Money(i.unit_price_cents).as_decimal,
                quantity=i.quantity,
                total=Money(i.unit_price_cents * i.quantity).as_decimal,
            )
            for i in pedido.items
        ],
        payments=[
            PaymentOut(
                id=p.id,
                method=p.method,
                status=p.status,
                message=p.message,
                amount=Money(p.amount_cents).as_decimal,
                qr_payload=p.qr_payload or None,
                expires_at=p.expires_at,
            )
            for p in pedido.payments
        ],
    )


@router.post(
    "/checkout",
    response_model=OrderOut,
    status_code=status.HTTP_201_CREATED,
    summary="Cria o pedido e reserva o estoque",
)
async def criar_checkout(
    corpo: CheckoutIn,
    session: SessionDep,
    resposta: Response,
    # Obrigatório desde o trabalho final: o pedido precisa de dono para que
    # as rotas `/orders/{n}` possam conferir quem está perguntando. Pedido de
    # convidado seria um pedido que qualquer um com o número enxerga.
    usuario: UsuarioDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> OrderOut:
    if not idempotency_key:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key é obrigatório: sem ela, duplo clique vira dois pedidos",
        )

    try:
        endereco = Endereco.limpo(
            logradouro=corpo.logradouro,
            numero=corpo.numero,
            complemento=corpo.complemento,
            bairro=corpo.bairro,
            cidade=corpo.cidade,
            uf=corpo.uf,
            cep=servico.normalizar_cep(corpo.cep),
        )
    except (EnderecoInvalidoError, servico.CheckoutError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e

    dados = servico.DadosDoPedido(
        nome=corpo.nome,
        email=str(corpo.email),
        cep=corpo.cep,
        endereco=endereco,
        itens=[servico.ItemPedido(sku=i.sku, quantidade=i.quantidade) for i in corpo.itens],
    )

    try:
        pedido, criado = await servico.criar_pedido(
            session, dados, idempotency_key, usuario_id=usuario.id
        )
    except InsufficientStockError as e:
        # 409 e não 400: o pedido está correto, o mundo é que mudou entre a
        # vitrine e o botão. A diferença importa para o cliente saber que
        # adianta tentar de novo com menos peças.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"{e.sku}: pedido {e.requested}, disponível {e.available}",
        ) from e
    except servico.CheckoutError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    # Repetição da mesma chave devolve 200 com o pedido original, não 201:
    # o cliente precisa saber que nada novo foi criado.
    if not criado:
        resposta.status_code = status.HTTP_200_OK
    return _saida(pedido)


@router.post(
    "/orders/{numero}/payments",
    response_model=OrderOut,
    summary="Abre a cobrança do pedido",
)
async def abrir_pagamento(
    pedido: PedidoDoUsuarioDep,
    corpo: PagamentoIn,
    session: SessionDep,
    sender: EmailSenderDep,
    settings: SettingsDep,
) -> OrderOut:
    if corpo.metodo is PaymentMethod.CARD and not corpo.card_token:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="cartão exige card_token (token de teste do sandbox)",
        )

    try:
        await servico.abrir_cobranca(
            session, pedido, corpo.metodo, GATEWAY, card_token=corpo.card_token
        )
    except servico.CheckoutError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(e)) from e

    await session.refresh(pedido)

    # O cartão aprova aqui, de forma síncrona, sem passar por webhook — é o
    # segundo caminho que leva um pedido a PAID. O comprovante tem que sair
    # dos dois, e a trava de `receipt_sent_at` garante que sair dos dois não
    # significa sair duas vezes.
    if pedido.status is OrderStatus.PAID:
        await enviar_comprovante(session, pedido, sender, settings)

    return _saida(pedido)


@router.get("/orders/{numero}", response_model=OrderOut, summary="Consulta o pedido")
async def consultar_pedido(pedido: PedidoDoUsuarioDep, session: SessionDep) -> OrderOut:
    # Varre os vencidos antes de responder. Em produção isto é um job; aqui
    # roda na consulta para a expiração ser observável sem agendador. A
    # dependência já conferiu o dono; o pedido é relido porque a varredura
    # pode ter mudado o status dele.
    numero = pedido.number
    await servico.expirar_vencidos(session)

    atual = await servico.buscar_pedido(session, numero)
    if atual is None:  # pragma: no cover - apagado entre as duas consultas
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Pedido não encontrado")
    return _saida(atual)


@router.post(
    "/webhooks/payments",
    response_model=WebhookOut,
    summary="Evento de pagamento do PSP (idempotente)",
)
async def webhook_pagamento(
    corpo: WebhookIn,
    session: SessionDep,
    sender: EmailSenderDep,
    settings: SettingsDep,
    x_webhook_secret: Annotated[str | None, Header(alias="X-Webhook-Secret")] = None,
) -> WebhookOut:
    # Público (quem chama é o PSP), então a prova de origem é o segredo.
    # `compare_digest` e não `==`: comparação que para no primeiro byte
    # diferente vaza, pelo tempo de resposta, quantos bytes estavam certos.
    if not settings.webhook_secret or not secrets.compare_digest(
        (x_webhook_secret or "").encode(), settings.webhook_secret.encode()
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="webhook não autenticado")

    evento = GATEWAY.parse_event(corpo.model_dump())
    resultado = await servico.aplicar_evento(session, evento, GATEWAY.name)
    await _comprovante_se_pago(session, resultado, sender, settings)

    # Sempre 200, inclusive quando nada foi aplicado. Responder 4xx a um
    # evento repetido faz o PSP reentregar para sempre — o "erro" aqui é do
    # ponto de vista da loja, não do protocolo.
    return WebhookOut(
        aplicado=resultado.aplicado,
        motivo=resultado.motivo,
        order_number=resultado.pedido.number if resultado.pedido else None,
        order_status=resultado.pedido.status if resultado.pedido else None,
    )


@router.post(
    "/orders/{numero}/simulate",
    response_model=WebhookOut,
    summary="Dispara o evento que o banco dispararia (só na demonstração)",
)
async def simular_evento(
    pedido: PedidoDoUsuarioDep,
    session: SessionDep,
    sender: EmailSenderDep,
    settings: SettingsDep,
    desfecho: PaymentStatus = PaymentStatus.APPROVED,
) -> WebhookOut:
    """Atalho de demonstração — e só de demonstração.

    Monta o payload que o PSP mandaria e entrega ao **mesmo** caminho do
    webhook, com a mesma trava de idempotência. Num sistema de verdade este
    endpoint não existe; aqui ele é o botão que faz o Pix ser pago.

    Por isso só responde com `DEMO_PAGAMENTOS=true`, e só para o dono do
    pedido ou o admin (a dependência cuida disso). Desligado, devolve 404:
    para quem está de fora, a rota nem existe.
    """
    if not settings.demo_pagamentos:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not Found")
    numero = pedido.number

    if not pedido.payments:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="nenhuma cobrança aberta neste pedido"
        )
    # A última cobrança, e não a última *pendente*: reentregar o evento de um
    # pedido já pago é justamente o caso que a idempotência existe para
    # cobrir, e recusar aqui esconderia a trava em vez de exercitá-la.
    cobranca = pedido.payments[-1]

    evento = GATEWAY.parse_event(
        {
            # Determinístico no par cobrança+desfecho: chamar duas vezes é
            # reentrega do mesmo evento, que é justamente o caso que a
            # idempotência precisa cobrir.
            "event_id": f"sim_{cobranca.provider_id}_{desfecho}",
            "provider_id": cobranca.provider_id,
            "status": desfecho,
            "message": "Evento simulado",
        }
    )
    resultado = await servico.aplicar_evento(session, evento, GATEWAY.name)
    await _comprovante_se_pago(session, resultado, sender, settings)

    # Relê o pedido em vez de reaproveitar o objeto de cima. Quando o evento é
    # repetido, `aplicar_evento` dá rollback para desfazer o INSERT recusado —
    # e o rollback expira tudo o que estava na sessão. Tocar em `pedido.number`
    # aqui dispararia um refresh, que em contexto async estoura MissingGreenlet.
    final = await servico.buscar_pedido(session, numero)

    return WebhookOut(
        aplicado=resultado.aplicado,
        motivo=resultado.motivo,
        order_number=numero,
        order_status=final.status if final else None,
    )


def _ponto(p: tracking.Ponto) -> PontoOut:
    return PontoOut(nome=p.nome, uf=p.uf, lat=p.lat, lon=p.lon)


@router.get(
    "/orders/{numero}/tracking",
    response_model=TrackingOut,
    summary="Onde a encomenda está",
)
async def rastrear(pedido: PedidoDoUsuarioDep) -> TrackingOut:
    remessa = pedido.shipment
    if remessa is None:
        # 409 e não 404: o pedido existe, o que não existe é remessa. A
        # diferença diz à tela se ela mostra "não achei" ou "ainda não
        # despachou".
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Este pedido ainda não tem remessa — ela nasce quando o pagamento entra",
        )

    agora = datetime.now(UTC)
    decorrido = (agora - remessa.started_at).total_seconds()
    posicao = tracking.posicao_em(decorrido)
    destino = remessa.destino

    paradas = [
        ParadaOut(
            etapa=parada.etapa,
            rotulo=parada.rotulo,
            onde=parada.onde.format(destino=f"{destino.nome}, {destino.uf}"),
            duracao=parada.duracao,
            cumprida=i < posicao.indice or posicao.entregue,
            atual=i == posicao.indice and not posicao.entregue,
            # Carimbo real de quando cada parada começou, e não a hora do
            # pagamento repetida oito vezes: a lista tem que contar a
            # passagem do tempo, que é a única coisa que ela tem para contar.
            quando=(
                remessa.started_at + timedelta(seconds=tracking.inicio_de(i))
                if i <= posicao.indice
                else None
            ),
        )
        for i, parada in enumerate(tracking.ITINERARIO)
    ]

    return TrackingOut(
        order_number=pedido.number,
        code=remessa.code,
        origem=_ponto(tracking.ZURIQUE),
        escala=_ponto(tracking.GUARULHOS),
        destino=_ponto(destino),
        zip_code=remessa.zip_code,
        paradas=paradas,
        posicao=PosicaoOut(
            etapa=posicao.etapa,
            trecho=posicao.trecho,
            fracao=posicao.fracao,
            entregue=posicao.entregue,
        ),
        started_at=remessa.started_at,
        previsao=remessa.started_at + timedelta(seconds=tracking.DURACAO_TOTAL),
        agora=agora,
    )
