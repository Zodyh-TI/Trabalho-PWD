"""Pagamento: o contrato e a implementação falsa.

O gateway é um `Protocol`, não uma classe base. A loja depende da forma
("sabe criar cobrança e ler evento"), não de uma hierarquia — e é isso que
permite o teste rodar sem rede e o Mercado Pago entrar depois sem tocar em
nenhum router.

O que este módulo deliberadamente **não** faz
---------------------------------------------
Não existe número de cartão em lugar nenhum, nem aqui nem no banco. O que
circula é um *token de teste*, exatamente como num PSP de verdade: o cartão
nunca passa pelo servidor da loja. Isso não é só postura de segurança — é a
modelagem correta, e uma loja que guarda PAN é uma loja que escolheu entrar
no escopo de PCI-DSS sem precisar.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Protocol


class PaymentMethod(StrEnum):
    PIX = "pix"
    CARD = "card"


class PaymentStatus(StrEnum):
    PENDING = "pending"      # cobrança criada, dinheiro não entrou
    APPROVED = "approved"
    DECLINED = "declined"
    EXPIRED = "expired"      # o Pix venceu sem pagamento
    REFUNDED = "refunded"


#: Tokens de teste. É o vocabulário do sandbox: quem chama escolhe o desfecho
#: pelo token, como se escolhe pelo número mágico do cartão nos sandboxes
#: reais. Token desconhecido é recusado — o padrão nunca é "aprovar".
TOKENS_DE_TESTE: dict[str, tuple[PaymentStatus, str]] = {
    "tok_aprovado": (PaymentStatus.APPROVED, "Aprovada"),
    "tok_recusado": (PaymentStatus.DECLINED, "Recusada pelo emissor"),
    "tok_sem_saldo": (PaymentStatus.DECLINED, "Saldo insuficiente"),
    "tok_antifraude": (PaymentStatus.DECLINED, "Reprovada na análise de risco"),
}

#: Quanto tempo um Pix fica de pé. O mesmo prazo vale para a reserva de
#: estoque do pedido: cobrança viva com peça liberada venderia duas vezes.
#: 15 minutos, como a tela promete: reserva longa deixa uma conta segurar o
#: estoque sem pagar (OWASP OAT-021, "Denial of Inventory").
VALIDADE_PIX = timedelta(minutes=15)


class PaymentError(Exception):
    """Falha ao criar ou ler uma cobrança."""


@dataclass(frozen=True, slots=True)
class PaymentIntent:
    """O pedido de cobrança, do lado da loja."""

    order_number: str
    amount_cents: int
    method: PaymentMethod
    payer_email: str
    #: Só para cartão. Nunca um número de cartão — ver o docstring do módulo.
    card_token: str | None = None

    def __post_init__(self) -> None:
        if self.amount_cents <= 0:
            raise ValueError("cobrança de valor não positivo")
        if self.method is PaymentMethod.CARD and not self.card_token:
            raise ValueError("cartão exige token")


@dataclass(frozen=True, slots=True)
class PaymentResult:
    """A resposta do gateway."""

    provider_id: str
    status: PaymentStatus
    message: str
    #: Pix: o copia-e-cola. Cartão: nulo.
    qr_payload: str | None = None
    expires_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class PaymentEvent:
    """O que chega pelo webhook.

    `event_id` é a chave de idempotência. Reentrega de evento é garantida que
    vai acontecer — todo PSP reenvia quando não recebe 2xx a tempo — e pedido
    duplicado não pode acontecer nunca. O par é resolvido por um UNIQUE no
    banco, não por um `if já_vi`.
    """

    event_id: str
    provider_id: str
    status: PaymentStatus
    message: str = ""


class PaymentGateway(Protocol):
    """O contrato. Duas operações: abrir cobrança e traduzir evento."""

    name: str

    def create(self, intent: PaymentIntent) -> PaymentResult:
        """Abre a cobrança. Síncrono no cartão, pendente no Pix."""
        ...

    def parse_event(self, payload: dict[str, object]) -> PaymentEvent:
        """Traduz o corpo do webhook para o vocabulário da loja."""
        ...


class FakeGateway:
    """Gateway determinístico: mesmo pedido, mesmo id; mesmo token, mesmo fim.

    Determinismo é requisito de teste, não conveniência. Um id aleatório faria
    o teste de idempotência do webhook depender de sorte, e é exatamente o
    teste que não pode ser instável.
    """

    name = "fake"

    def __init__(self, agora: datetime | None = None) -> None:
        # Relógio injetável: teste de expiração de Pix não pode esperar
        # trinta minutos nem depender de quando a suíte rodou.
        self._agora = agora

    def _now(self) -> datetime:
        return self._agora or datetime.now(UTC)

    @staticmethod
    def _id(prefixo: str, semente: str) -> str:
        digest = hashlib.sha256(semente.encode()).hexdigest()[:16]
        return f"{prefixo}_{digest}"

    def create(self, intent: PaymentIntent) -> PaymentResult:
        provider_id = self._id("fake", f"{intent.order_number}:{intent.method}")

        if intent.method is PaymentMethod.PIX:
            expira = self._now() + VALIDADE_PIX
            return PaymentResult(
                provider_id=provider_id,
                status=PaymentStatus.PENDING,
                message="Aguardando pagamento do Pix",
                qr_payload=self._brcode(intent, provider_id),
                expires_at=expira,
            )

        status, mensagem = TOKENS_DE_TESTE.get(
            intent.card_token or "", (PaymentStatus.DECLINED, "Token de teste desconhecido")
        )
        return PaymentResult(provider_id=provider_id, status=status, message=mensagem)

    def parse_event(self, payload: dict[str, object]) -> PaymentEvent:
        try:
            bruto = str(payload["status"])
            evento = PaymentEvent(
                event_id=str(payload["event_id"]),
                provider_id=str(payload["provider_id"]),
                status=PaymentStatus(bruto),
                message=str(payload.get("message", "")),
            )
        except (KeyError, ValueError) as e:
            raise PaymentError(f"evento malformado: {e}") from e
        return evento

    @staticmethod
    def _brcode(intent: PaymentIntent, provider_id: str) -> str:
        """Um copia-e-cola com a cara de um BR Code, sem ser um.

        Segue o formato EMV em campos `IDTAMANHOVALOR` para que a tela mostre
        algo plausível, mas o CRC final é fixo: um payload válido de verdade
        seria escaneável por aplicativo de banco, e esta loja não cobra
        ninguém. Parecer real sem ser real é o ponto.
        """
        valor = f"{intent.amount_cents / 100:.2f}"
        campos = [
            "000201",
            "010212",
            f"26{len(provider_id) + 22:02d}0014BR.GOV.BCB.PIX01{len(provider_id):02d}{provider_id}",
            "52040000",
            "5303986",
            f"54{len(valor):02d}{valor}",
            "5802BR",
            "5904DROP",
            "6008SAOPAULO",
            "62070503***",
        ]
        return "".join(campos) + "6304SIMU"


@dataclass
class GatewayEmMemoria:
    """Registro do que o gateway falso cobrou, para inspeção em teste.

    Não faz parte do contrato: é instrumentação. Quem precisa provar que a
    loja não cobrou duas vezes olha aqui.
    """

    gateway: FakeGateway = field(default_factory=FakeGateway)
    cobrancas: list[PaymentIntent] = field(default_factory=list)

    name: str = "fake"

    def create(self, intent: PaymentIntent) -> PaymentResult:
        self.cobrancas.append(intent)
        return self.gateway.create(intent)

    def parse_event(self, payload: dict[str, object]) -> PaymentEvent:
        return self.gateway.parse_event(payload)
