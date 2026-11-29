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
- Toda rota `/orders/{n}/...` passa por `pedido_do_usuario`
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

from flask import Blueprint, Response, request
from sqlalchemy.orm import Session

from app.api.deps import get_email_sender, pedido_do_usuario, usuario_atual
from app.api.http import ErroHttp, consulta, corpo, json
from app.api.schemas import (
    CheckoutIn,
    DesistenciaOut,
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
from app.config import Settings, get_settings
from app.domain import tracking
from app.domain.address import Endereco, EnderecoInvalidoError
from app.domain.mail import EmailSender
from app.domain.money import Money
from app.domain.orders import OrderStatus, desistir_ate, pode_desistir
from app.domain.payments import FakeGateway, PaymentMethod, PaymentStatus
from app.domain.stock import InsufficientStockError
from app.infra.db import db
from app.infra.models import Order
from app.services import checkout as servico
from app.services.notify import enviar_comprovante, enviar_confirmacao_de_desistencia

bp = Blueprint("checkout", __name__, url_prefix="/api")

#: O gateway da vez. Trocar por `MercadoPagoGateway()` é uma linha — é para
#: isso que o contrato é um Protocol. Nenhum endpoint abaixo sabe qual é.
GATEWAY = FakeGateway()


def _comprovante_se_pago(
    session: Session,
    resultado: servico.ResultadoDoEvento,
    sender: EmailSender,
    settings: Settings,
) -> None:
    """Dispara o comprovante quando o evento acabou de deixar o pedido pago.

    Os dois caminhos que aprovam pagamento — webhook do PSP e o endpoint de
    simulação — passam por aqui, e é de propósito: o botão da demo tem que
    produzir exatamente o que o PSP produziria, inclusive o e-mail.

    `aplicado` falso quer dizer evento repetido ou pedido que já não estava
    pendente. Nos dois casos não há nada novo a comunicar.
    """
    if not resultado.aplicado or resultado.pedido is None:
        return
    if resultado.pedido.status is not OrderStatus.PAID:
        return
    enviar_comprovante(session, resultado.pedido, sender, settings)


def _endereco_de(pedido: Order) -> EnderecoOut | None:
    """Monta o endereço de saída, ou nada.

    Pedido anterior à Fase 4.2 não tem endereço: as colunas entraram com
    string vazia nas linhas que já existiam. `Endereco` recusaria isso, e com
    razão — então o que sai é `None`, que a tela sabe tratar.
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
        pode_desistir=pode_desistir(
            pedido.status, servico.entrega_prevista(pedido), datetime.now(UTC)
        ),
        desistir_ate=desistir_ate(pedido.status, servico.entrega_prevista(pedido)),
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


@bp.post("/checkout")
def criar_checkout() -> Response:
    """Cria o pedido e reserva o estoque."""
    # Login obrigatório desde o trabalho final, e conferido antes do corpo: o
    # pedido precisa de dono para que as rotas `/orders/{n}` possam conferir
    # quem está perguntando. Pedido de convidado qualquer um enxergaria.
    usuario = usuario_atual()
    dados_in = corpo(CheckoutIn)
    session = db.session
    idempotency_key = request.headers.get("Idempotency-Key")
    if not idempotency_key:
        raise ErroHttp(
            400, "Idempotency-Key é obrigatório: sem ela, duplo clique vira dois pedidos"
        )

    try:
        endereco = Endereco.limpo(
            logradouro=dados_in.logradouro,
            numero=dados_in.numero,
            complemento=dados_in.complemento,
            bairro=dados_in.bairro,
            cidade=dados_in.cidade,
            uf=dados_in.uf,
            cep=servico.normalizar_cep(dados_in.cep),
        )
    except (EnderecoInvalidoError, servico.CheckoutError) as e:
        raise ErroHttp(422, str(e)) from e

    dados = servico.DadosDoPedido(
        nome=dados_in.nome,
        email=str(dados_in.email),
        cep=dados_in.cep,
        endereco=endereco,
        itens=[servico.ItemPedido(sku=i.sku, quantidade=i.quantidade) for i in dados_in.itens],
    )

    try:
        pedido, criado = servico.criar_pedido(
            session, dados, idempotency_key, usuario_id=usuario.id
        )
    except InsufficientStockError as e:
        # 409 e não 400: o pedido está correto, o mundo é que mudou entre a
        # vitrine e o botão. Adianta tentar de novo com menos peças.
        raise ErroHttp(409, f"{e.sku}: pedido {e.requested}, disponível {e.available}") from e
    except servico.LimiteDePedidosError as e:
        raise ErroHttp(409, str(e)) from e
    except servico.CheckoutError as e:
        raise ErroHttp(400, str(e)) from e

    # Repetição da mesma chave devolve 200 com o pedido original, não 201:
    # o cliente precisa saber que nada novo foi criado.
    return json(_saida(pedido), 201 if criado else 200)


@bp.post("/orders/<numero>/payments")
def abrir_pagamento(numero: str) -> Response:
    """Abre a cobrança do pedido."""
    pedido = pedido_do_usuario(numero)
    dados_in = corpo(PagamentoIn)
    session = db.session
    if dados_in.metodo is PaymentMethod.CARD and not dados_in.card_token:
        raise ErroHttp(400, "cartão exige card_token (token de teste do sandbox)")

    try:
        servico.abrir_cobranca(
            session, pedido, dados_in.metodo, GATEWAY, card_token=dados_in.card_token
        )
    except servico.TentativasDeCartaoError as e:
        raise ErroHttp(429, str(e)) from e
    except servico.CheckoutError as e:
        raise ErroHttp(409, str(e)) from e

    session.refresh(pedido)

    # O cartão aprova aqui, de forma síncrona, sem passar por webhook — é o
    # segundo caminho que leva um pedido a PAID. A trava de `receipt_sent_at`
    # garante que o comprovante não saia duas vezes.
    if pedido.status is OrderStatus.PAID:
        enviar_comprovante(session, pedido, get_email_sender(), get_settings())

    return json(_saida(pedido))


@bp.post("/orders/<numero>/desistir")
def desistir(numero: str) -> Response:
    """Desistência da compra (CDC art. 49 e Decreto 7.962/2013, art. 5º).

    Pelo mesmo meio da compra, com confirmação imediata: o protocolo volta na
    resposta e por e-mail. Pendente cancela; pago estorna (até 7 dias da entrega).
    """
    pedido = pedido_do_usuario(numero)
    session = db.session
    try:
        protocolo = servico.desistir(session, pedido)
    except servico.CheckoutError as e:
        raise ErroHttp(409, str(e)) from e
    atual = servico.buscar_pedido(session, numero)
    assert atual is not None
    enviar_confirmacao_de_desistencia(atual, protocolo, get_email_sender(), get_settings())
    return json(DesistenciaOut(protocolo=protocolo, pedido=_saida(atual)))


@bp.get("/orders/<numero>")
def consultar_pedido(numero: str) -> Response:
    """Consulta o pedido."""
    pedido = pedido_do_usuario(numero)
    session = db.session
    # Varre os vencidos antes de responder. Em produção isto é um job; aqui
    # roda na consulta para a expiração ser observável sem agendador. O dono
    # já foi conferido; o pedido é relido porque a varredura pode ter mudado
    # o status dele.
    numero = pedido.number
    servico.expirar_vencidos(session)

    atual = servico.buscar_pedido(session, numero)
    if atual is None:  # pragma: no cover - apagado entre as duas consultas
        raise ErroHttp(404, "Pedido não encontrado")
    return json(_saida(atual))


@bp.post("/webhooks/payments")
def webhook_pagamento() -> Response:
    """Evento de pagamento do PSP (idempotente)."""
    settings = get_settings()
    x_webhook_secret = request.headers.get("X-Webhook-Secret")
    # Público (quem chama é o PSP), então a prova de origem é o segredo.
    # `compare_digest` e não `==`: comparação que para no primeiro byte
    # diferente vaza, pelo tempo de resposta, quantos bytes estavam certos.
    if not settings.webhook_secret or not secrets.compare_digest(
        (x_webhook_secret or "").encode(), settings.webhook_secret.encode()
    ):
        raise ErroHttp(401, "webhook não autenticado")

    dados_in = corpo(WebhookIn)
    session = db.session
    evento = GATEWAY.parse_event(dados_in.model_dump())
    resultado = servico.aplicar_evento(session, evento, GATEWAY.name)
    _comprovante_se_pago(session, resultado, get_email_sender(), settings)

    # Sempre 200, inclusive quando nada foi aplicado. Responder 4xx a um
    # evento repetido faz o PSP reentregar para sempre.
    return json(
        WebhookOut(
            aplicado=resultado.aplicado,
            motivo=resultado.motivo,
            order_number=resultado.pedido.number if resultado.pedido else None,
            order_status=resultado.pedido.status if resultado.pedido else None,
        )
    )


@bp.post("/orders/<numero>/simulate")
def simular_evento(numero: str) -> Response:
    """Atalho de demonstração — e só de demonstração.

    Monta o payload que o PSP mandaria e entrega ao **mesmo** caminho do
    webhook, com a mesma trava de idempotência. Num sistema de verdade este
    endpoint não existe; aqui ele é o botão que faz o Pix ser pago.

    Só responde com `DEMO_PAGAMENTOS=true`, e só para o dono do pedido ou o
    admin (`pedido_do_usuario` cuida disso). Desligado, devolve 404: para
    quem está de fora, a rota nem existe. O desfecho vem na query string
    (`?desfecho=approved`, o padrão).
    """
    pedido = pedido_do_usuario(numero)
    settings = get_settings()
    if not settings.demo_pagamentos:
        raise ErroHttp(404, "Not Found")
    desfecho = consulta("desfecho", PaymentStatus, PaymentStatus.APPROVED)
    session = db.session
    numero = pedido.number

    if not pedido.payments:
        raise ErroHttp(409, "nenhuma cobrança aberta neste pedido")
    # A última cobrança, e não a última *pendente*: reentregar o evento de um
    # pedido já pago é justamente o caso que a idempotência existe para cobrir.
    cobranca = pedido.payments[-1]

    evento = GATEWAY.parse_event(
        {
            # Determinístico no par cobrança+desfecho: chamar duas vezes é
            # reentrega do mesmo evento.
            "event_id": f"sim_{cobranca.provider_id}_{desfecho}",
            "provider_id": cobranca.provider_id,
            "status": desfecho,
            "message": "Evento simulado",
        }
    )
    resultado = servico.aplicar_evento(session, evento, GATEWAY.name)
    _comprovante_se_pago(session, resultado, get_email_sender(), settings)

    # Relê o pedido em vez de reaproveitar o objeto de cima. Quando o evento é
    # repetido, `aplicar_evento` dá rollback para desfazer o INSERT recusado —
    # e o rollback expira tudo o que estava na sessão; o número foi guardado
    # antes, e o status é lido de novo do banco.
    final = servico.buscar_pedido(session, numero)

    return json(
        WebhookOut(
            aplicado=resultado.aplicado,
            motivo=resultado.motivo,
            order_number=numero,
            order_status=final.status if final else None,
        )
    )


def _ponto(p: tracking.Ponto) -> PontoOut:
    return PontoOut(nome=p.nome, uf=p.uf, lat=p.lat, lon=p.lon)


@bp.get("/orders/<numero>/tracking")
def rastrear(numero: str) -> Response:
    """Onde a encomenda está."""
    pedido = pedido_do_usuario(numero)
    remessa = pedido.shipment
    if remessa is None:
        # 409 e não 404: o pedido existe, o que não existe é remessa. A
        # diferença diz à tela se ela mostra "não achei" ou "ainda não
        # despachou".
        raise ErroHttp(
            409, "Este pedido ainda não tem remessa — ela nasce quando o pagamento entra"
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
            # Carimbo real de quando cada parada começou: a lista tem que
            # contar a passagem do tempo.
            quando=(
                remessa.started_at + timedelta(seconds=tracking.inicio_de(i))
                if i <= posicao.indice
                else None
            ),
        )
        for i, parada in enumerate(tracking.ITINERARIO)
    ]

    saida = TrackingOut(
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
    return json(saida)
