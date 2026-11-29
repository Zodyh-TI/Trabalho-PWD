"""Quem monta e dispara o comprovante quando o pagamento entra.

Três decisões, e as três são sobre o que acontece quando dá errado.

**O envio não derruba o pagamento.** Se o provedor de e-mail estiver fora do
ar, o pedido continua pago, o estoque continua baixado e a remessa continua
andando. Um webhook que responde 5xx porque o e-mail falhou faz o PSP
reentregar o evento para sempre — e o dinheiro já entrou. O e-mail é
consequência do pagamento, não condição dele.

**O envio acontece depois do commit.** Mandar de dentro da transação
significa que um rollback posterior deixa o cliente com um comprovante de
uma compra que não existe. E-mail não tem rollback.

**Uma vez só.** `receipt_sent_at` é gravado quando a entrega volta. Se o
mesmo pagamento for aprovado de novo — reentrega, reprocessamento manual — o
carimbo já está lá e o segundo envio não sai.
"""

from __future__ import annotations

import logging
from html import escape
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.address import Endereco, EnderecoInvalidoError
from app.domain.mail import EmailError, EmailSender, Mensagem
from app.domain.money import Money
from app.domain.payments import PaymentMethod, PaymentStatus
from app.infra.models import Order
from app.services.receipt import Comprovante, ItemDoComprovante, montar_mensagem

log = logging.getLogger(__name__)

#: Como cada forma de pagamento se chama no comprovante. O `enum` é
#: vocabulário de código; o cliente lê "Pix" e "Cartão de crédito".
NOME_DA_FORMA: dict[PaymentMethod, str] = {
    PaymentMethod.PIX: "Pix",
    PaymentMethod.CARD: "Cartão de crédito",
}


def montar_comprovante(pedido: Order, settings: Settings) -> Comprovante | None:
    """Monta o comprovante a partir do pedido, ou devolve `None`.

    `None` quando o pedido não tem endereço — os que existem desde antes da
    Fase 4.2. Não há comprovante honesto a emitir para eles.
    """
    if not pedido.street:
        return None

    try:
        endereco = Endereco(
            logradouro=pedido.street,
            numero=pedido.street_number,
            complemento=pedido.complement,
            bairro=pedido.district,
            cidade=pedido.city,
            uf=pedido.state,
            cep=pedido.zip_code,
        )
    except EnderecoInvalidoError:
        # Endereço gravado que não passa na validação de hoje é dado velho ou
        # importado. Não emite e registra — silêncio aqui viraria "o cliente
        # não recebeu e ninguém soube".
        log.warning("pedido %s tem endereço inválido; comprovante não emitido", pedido.number)
        return None

    aprovado = next(
        (p for p in pedido.payments if p.status is PaymentStatus.APPROVED),
        None,
    )
    return Comprovante(
        empresa=settings.company_name,
        assinatura=settings.company_tagline,
        numero=pedido.number,
        cliente=pedido.payer_name,
        email=pedido.payer_email,
        endereco=endereco,
        itens=tuple(
            ItemDoComprovante(
                nome=i.name,
                medida=i.size,
                cor=i.color,
                quantidade=i.quantity,
                total=Money(i.unit_price_cents * i.quantity),
            )
            for i in pedido.items
        ),
        subtotal=Money(pedido.subtotal_cents),
        frete=Money(pedido.shipping_cents),
        total=Money(pedido.total_cents),
        forma_de_pagamento=(
            NOME_DA_FORMA.get(aprovado.method, str(aprovado.method)) if aprovado else "—"
        ),
        codigo_de_rastreio=pedido.shipment.code if pedido.shipment else "—",
    )


def enviar_confirmacao_de_desistencia(
    pedido: Order, protocolo: str, sender: EmailSender, settings: Settings
) -> bool:
    """Confirmação imediata da desistência (Decreto 7.962/2013, art. 5º, §4º).

    Não levanta: a desistência já foi gravada; um e-mail que falha vira log.
    """
    estornado = any(p.status is PaymentStatus.REFUNDED for p in pedido.payments)
    acao = (
        "O valor pago foi estornado para a forma de pagamento usada na compra."
        if estornado
        else "O pedido foi cancelado antes do pagamento; nada foi cobrado."
    )
    linhas = [
        f"Recebemos a sua desistência do pedido {pedido.number}.",
        f"Protocolo: {protocolo}",
        acao,
        "Se a peça já estiver com você, responda este e-mail para combinarmos a coleta.",
        f"— {settings.company_name}",
    ]
    try:
        sender.enviar(
            Mensagem(
                para=pedido.payer_email,
                assunto=f"Desistência registrada — pedido {pedido.number} ({protocolo})",
                html="".join(f"<p>{escape(linha)}</p>" for linha in linhas),
                texto="\n".join(linhas),
            )
        )
    except Exception:
        log.exception("confirmação de desistência do pedido %s não saiu", pedido.number)
        return False
    return True


def enviar_comprovante(
    session: Session,
    pedido: Order,
    sender: EmailSender,
    settings: Settings,
) -> bool:
    """Envia o comprovante. Devolve se saiu agora.

    Chamada **depois** do commit do pagamento. Não levanta: toda falha vira
    log, porque nenhum problema de e-mail deve virar problema de pagamento.
    """
    if pedido.receipt_sent_at is not None:
        return False

    comprovante = montar_comprovante(pedido, settings)
    if comprovante is None:
        return False

    try:
        entrega = sender.enviar(montar_mensagem(comprovante))
    except EmailError as erro:
        log.error("comprovante do pedido %s não saiu: %s", pedido.number, erro)
        return False
    except Exception:
        log.exception("comprovante do pedido %s falhou de forma inesperada", pedido.number)
        return False

    # O carimbo é gravado só depois da confirmação do provedor. Marcar antes
    # trocaria "pode enviar duas vezes" por "pode nunca enviar", e a segunda
    # é pior: o cliente fica sem comprovante e o sistema acha que mandou.
    pedido.receipt_sent_at = datetime.now(UTC)
    session.commit()

    log.info(
        "comprovante do pedido %s enviado por %s (id %s)",
        pedido.number,
        entrega.provedor,
        entrega.id,
    )
    return True
