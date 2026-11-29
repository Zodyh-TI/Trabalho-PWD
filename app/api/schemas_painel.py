"""Schemas do painel administrativo.

Ficam à parte de `schemas.py` porque a audiência é outra: **nada aqui é
servido ao cliente da loja**. São números de operação — custo, saldo, quem
comprou o quê — e manter no mesmo arquivo dos schemas públicos é o caminho
mais curto para um campo de margem aparecer sem querer numa resposta de
vitrine.

O vocabulário também é diferente, e de propósito. A API pública fala em
`price`, `available`, `status`; o painel fala em `preco`, `disponivel`,
`situacao`. Quem lê o JSON sabe imediatamente de que lado está.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, EmailStr, Field

from app.api.schemas import EnderecoOut, OrderItemOut, PaymentOut
from app.domain.orders import OrderStatus
from app.domain.payments import PaymentMethod


class ResumoOut(BaseModel):
    """Os oito cartões da visão geral, mais o comparativo."""

    faturamento: Decimal
    vendas: int
    ticket_medio: Decimal
    produtos_vendidos: int
    produtos_em_estoque: int
    estoque_baixo: int
    sem_estoque: int
    clientes: int
    pedidos_pendentes: int

    #: Faturamento do período anterior de mesmo tamanho, e a variação já
    #: calculada. Vem do servidor porque é conta sobre dinheiro: fazer no
    #: JavaScript convidaria `float` para perto de centavo.
    faturamento_anterior: Decimal
    variacao_percentual: float | None = Field(
        default=None,
        description="Nulo quando o período anterior foi zero — de zero não se calcula variação",
    )

    periodo: str
    de: datetime
    ate: datetime


class PontoSerieOut(BaseModel):
    instante: datetime
    rotulo: str
    faturamento: Decimal
    vendas: int


class SerieOut(BaseModel):
    """A série temporal, com o balde declarado.

    O balde vai na resposta porque o rótulo do gráfico depende dele: "18/09"
    significa um dia quando o balde é dia e uma semana quando é semana, e a
    tela não deveria adivinhar qual dos dois olhando o tamanho da lista.
    """

    periodo: str
    balde: str
    pontos: list[PontoSerieOut]
    total: Decimal
    vendas: int


class RankingOut(BaseModel):
    rotulo: str
    quantidade: int
    faturamento: Decimal


class EstoqueItemOut(BaseModel):
    sku: str
    produto: str
    slug: str
    medida: str
    cor: str
    categoria: str
    preco: Decimal
    disponivel: int
    reservado: int
    em_maos: int
    minimo: int
    #: Nulo quando a variante não tem mínimo próprio e está usando o padrão
    #: da loja. A tela mostra os dois de formas diferentes: um número que
    #: alguém decidiu não é a mesma coisa que um número herdado.
    minimo_proprio: int | None
    vendidos: int
    situacao: str = Field(description="normal · baixo · zerado")
    ativa: bool


class EstoqueOut(BaseModel):
    itens: list[EstoqueItemOut]
    total: int
    normais: int
    baixos: int
    zerados: int


class AlertaOut(BaseModel):
    sku: str
    produto: str
    medida: str
    cor: str
    disponivel: int
    minimo: int
    situacao: str


class VendaLinhaOut(BaseModel):
    numero: str
    cliente: str
    email: EmailStr
    tem_conta: bool
    data: datetime
    itens: int
    pecas: int
    total: Decimal
    forma_de_pagamento: PaymentMethod | None = Field(
        default=None, description="Nulo em pedido que morreu antes de abrir cobrança"
    )
    situacao: OrderStatus


class VendaDetalheOut(BaseModel):
    numero: str
    situacao: OrderStatus
    cliente: str
    email: EmailStr
    tem_conta: bool
    data: datetime
    endereco: EnderecoOut | None
    subtotal: Decimal
    frete: Decimal
    #: Sempre zero hoje, e é um campo calculado, não uma coluna: a loja não
    #: concede desconto em lugar nenhum. Existe para o dia em que conceder —
    #: e enquanto não conceder, mostra a verdade.
    desconto: Decimal
    total: Decimal
    itens: list[OrderItemOut]
    pagamentos: list[PaymentOut]
    codigo_de_rastreio: str | None = None
    comprovante_em: datetime | None = None


class ClienteLinhaOut(BaseModel):
    nome: str
    email: EmailStr
    #: A loja **não coleta telefone** — decisão de escopo anterior ao painel,
    #: registrada no README: nada que a entrega não exija de fato. O campo
    #: existe na saída, sempre nulo, para a tela poder dizer "não coletado"
    #: em vez de deixar a coluna faltando sem explicação.
    telefone: str | None = None
    tem_conta: bool
    pedidos: int
    total_gasto: Decimal
    ultima_compra: datetime | None
    cadastro: datetime | None


class ClienteDetalheOut(ClienteLinhaOut):
    historico: list[VendaLinhaOut]
    #: DROP Clube (gamificação). Nulo para quem comprou como convidado.
    nivel: str | None = None
    pontos: int | None = None


class ProdutoAdminOut(BaseModel):
    slug: str
    nome: str
    descricao: str
    categoria: str | None
    tipo: str
    preco: Decimal = Field(description="Preço de tabela")
    preco_promocional: Decimal | None
    preco_vigente: Decimal = Field(description="O que a loja cobra hoje")
    variantes: int
    disponivel: int
    vendidos: int
    imagens: int
    ativo: bool
    criado_em: datetime
    atualizado_em: datetime | None


class ProdutoPatchIn(BaseModel):
    """O que o painel pode alterar num produto.

    A lista é curta de propósito. Slug não está aqui: ele é o endereço da
    página do produto, e trocá-lo quebraria todo link já compartilhado —
    exatamente o tipo de estrago silencioso que um campo de formulário não
    deveria poder causar.
    """

    nome: str | None = Field(default=None, min_length=2, max_length=160)
    descricao: str | None = Field(default=None, max_length=4000)
    preco: Decimal | None = Field(default=None, gt=0, le=Decimal("999999"))
    #: `Decimal` negativo não passa, e zero também não: promoção de R$ 0,00
    #: seria uma peça de graça por engano de digitação. Para **tirar** a
    #: promoção existe o campo abaixo, que é explícito.
    preco_promocional: Decimal | None = Field(default=None, gt=0, le=Decimal("999999"))
    remover_promocao: bool = False
    ativo: bool | None = None


class MovimentoIn(BaseModel):
    """Um lançamento de estoque feito pelo painel.

    Não existe "definir o estoque para N". O estoque desta loja é um ledger
    append-only — o saldo é derivado dos lançamentos — e um `set` viraria
    ou um UPDATE que o modelo não tem, ou um lançamento de ajuste inventado
    pelo servidor sem que ninguém tenha dito por quê. Quem recebe mercadoria
    lança entrada; quem conta a prateleira lança ajuste, com motivo.
    """

    tipo: str = Field(description="inbound (recebimento) ou adjustment (inventário/perda)")
    #: Limitada: um número gigante estourava o inteiro de 64 bits do banco (erro 500).
    quantidade: int = Field(
        ge=-100_000, le=100_000, description="Positiva em recebimento; negativa só em ajuste"
    )
    motivo: str = Field(default="", max_length=80)


class MinimoIn(BaseModel):
    """O estoque mínimo da variante. Nulo devolve a variante ao padrão da loja."""

    minimo: int | None = Field(default=None, ge=0, le=100_000)
