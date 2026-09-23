"""Os números do painel, derivados dos mesmos dados que a loja vende.

Nada aqui guarda resultado. Não existe tabela de faturamento, contador de
vendas nem cache de saldo: cada número é calculado dos pedidos e do ledger no
instante em que é pedido. É o que faz a sincronização ser real em vez de
combinada — uma compra fechada na loja aparece no painel porque os dois olham
a mesma linha, não porque alguém lembrou de avisar.

**Três decisões que valem explicação.**

1. **Faturamento é dinheiro que entrou.** Só contam pedidos em `paid`,
   `shipped` e `delivered`. Pedido pendente é intenção, e somá-lo produziria
   um faturamento que some sozinho quando a reserva vence — o pior tipo de
   número, o que muda para baixo sem nada ter acontecido.

2. **O eixo do tempo é a data do pedido.** A loja não guarda o instante da
   aprovação; guarda quando o pedido nasceu. Como pagamento aqui é
   instantâneo ou expira em trinta minutos, a diferença é menor que o balde
   de um dia. Está dito no rótulo do gráfico em vez de escondido.

3. **Saldo de estoque não é reimplementado em SQL.** A regra mora em
   `compute_balance`, no domínio, e este módulo carrega os lançamentos e
   chama a mesma função que a vitrine chama. Escrever o `CASE WHEN kind` de
   novo aqui seria uma segunda fonte de verdade sobre quanto existe de cada
   peça — e as duas divergiriam no primeiro tipo de lançamento novo. O preço
   é carregar os lançamentos; a saída, quando o catálogo crescer, é uma
   tabela de saldo materializada pelo próprio domínio, não uma segunda regra.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.identity import Role
from app.domain.money import Money
from app.domain.orders import OrderStatus
from app.domain.stock import (
    LedgerInconsistencyError,
    StockBalance,
    compute_balance,
)
from app.infra.models import Modality, Order, OrderItem, Product, User, Variant

logger = logging.getLogger("drop.painel")

#: Os estados em que o dinheiro entrou. Ver decisão 1 no topo.
FATURAVEIS = (OrderStatus.PAID, OrderStatus.SHIPPED, OrderStatus.DELIVERED)


# ------------------------------------------------------------------ período


@dataclass(frozen=True, slots=True)
class Periodo:
    """Uma janela de tempo fechada, já resolvida em instantes.

    O painel fala em "30 dias" e o banco fala em `datetime`. A tradução
    acontece uma vez, aqui, e não em cada consulta — senão cada gráfico
    inventa o próprio significado de "hoje".
    """

    inicio: datetime
    fim: datetime
    rotulo: str

    @property
    def dias(self) -> int:
        return max(1, (self.fim - self.inicio).days)

    @property
    def balde(self) -> str:
        """De quanto em quanto tempo agrupar: dia, semana ou mês.

        A escolha é do tamanho da janela e não do gosto: um ano em baldes de
        dia são 365 colunas de dois pixels, e um dia em baldes de mês é uma
        coluna só. A regra fica aqui porque o eixo e a legenda precisam
        concordar com ela.
        """
        if self.dias <= 2:
            return "hora"
        if self.dias <= 62:
            return "dia"
        if self.dias <= 200:
            return "semana"
        return "mes"


def periodo_de(
    faixa: str = "30d",
    de: date | None = None,
    ate: date | None = None,
    agora: datetime | None = None,
) -> Periodo:
    """Traduz o atalho da tela (`hoje`, `7d`, `1a`…) numa janela concreta.

    `de`/`ate` vencem o atalho — é o período personalizado. O fim é sempre o
    instante seguinte ao último dia pedido, para que "até 18/09" inclua o dia
    18 inteiro; comparar com `<=` a meia-noite de 18 jogaria fora quase um dia
    de vendas sem ninguém notar.
    """
    agora = agora or datetime.now(UTC)

    if de is not None or ate is not None:
        inicio = (
            datetime.combine(de, datetime.min.time(), tzinfo=UTC)
            if de
            else agora - timedelta(days=30)
        )
        fim = (
            datetime.combine(ate, datetime.min.time(), tzinfo=UTC) + timedelta(days=1)
            if ate
            else agora
        )
        if fim <= inicio:
            raise ValueError("o fim do período precisa ser depois do início")
        return Periodo(inicio=inicio, fim=fim, rotulo="período personalizado")

    hoje = datetime.combine(agora.date(), datetime.min.time(), tzinfo=UTC)
    tabela: dict[str, tuple[datetime, str]] = {
        "hoje": (hoje, "hoje"),
        "7d": (hoje - timedelta(days=6), "últimos 7 dias"),
        "30d": (hoje - timedelta(days=29), "últimos 30 dias"),
        "3m": (hoje - timedelta(days=89), "últimos 3 meses"),
        "6m": (hoje - timedelta(days=179), "últimos 6 meses"),
        "1a": (hoje - timedelta(days=364), "último ano"),
    }
    if faixa not in tabela:
        raise ValueError(f"período desconhecido: {faixa}")
    inicio, rotulo = tabela[faixa]
    return Periodo(inicio=inicio, fim=agora, rotulo=rotulo)


# `Select[Any]`: estas duas funções são cláusulas reaproveitadas por
# consultas de formatos diferentes (soma, contagem, colunas). Amarrar a
# tupla de saída aqui obrigaria uma sobrecarga por chamador, sem ganho —
# o que elas garantem é o `WHERE`, não o formato.
def _no_periodo(consulta: Select[Any], periodo: Periodo | None) -> Select[Any]:
    if periodo is None:
        return consulta
    return consulta.where(
        Order.created_at >= periodo.inicio, Order.created_at < periodo.fim
    )


def _faturaveis(consulta: Select[Any]) -> Select[Any]:
    return consulta.where(Order.status.in_(FATURAVEIS))


# ------------------------------------------------------------------ estoque


@dataclass(frozen=True, slots=True)
class SaldoDeVariante:
    """Uma variante com o saldo já derivado e a situação já decidida."""

    sku: str
    produto: str
    slug: str
    medida: str
    cor: str
    categoria: str
    preco_cents: int
    ativa: bool
    saldo: StockBalance
    minimo: int

    @property
    def disponivel(self) -> int:
        return self.saldo.available

    @property
    def situacao(self) -> str:
        """`zerado`, `baixo` ou `normal` — nesta ordem, que não é arbitrária.

        Zerado antes de baixo porque zero também é menor que o mínimo, e a
        peça que acabou precisa aparecer como acabada, não como quase
        acabando.
        """
        if self.disponivel <= 0:
            return "zerado"
        if self.disponivel <= self.minimo:
            return "baixo"
        return "normal"


async def saldos(
    session: AsyncSession,
    minimo_padrao: int,
    *,
    apenas_ativas: bool = True,
) -> list[SaldoDeVariante]:
    """Todas as variantes com saldo calculado pelo domínio.

    Duas consultas no total: as variantes (com produto e modalidade) e os
    lançamentos, que o `selectin` do relacionamento traz em lote. Não é N+1 —
    e a conta de quanto existe continua sendo a do `compute_balance`.
    """
    consulta = (
        select(Variant)
        .options(
            selectinload(Variant.product).selectinload(Product.modality),
            selectinload(Variant.stock_entries),
        )
        # `populate_existing` é obrigatório aqui, e o motivo é concreto: a
        # sessão não expira objeto no commit (`expire_on_commit=False`), então
        # uma variante que já esteja no mapa de identidade volta com a coleção
        # de lançamentos que tinha antes. Sem isto, o painel que acabou de
        # lançar uma entrada de dez peças relê e responde o saldo velho — e a
        # tela mostra "0 em estoque" logo depois de a pessoa ter recebido
        # mercadoria. Foi exatamente o que o teste do ledger pegou.
        .execution_options(populate_existing=True)
        .order_by(Variant.sku)
    )
    if apenas_ativas:
        consulta = consulta.where(Variant.active.is_(True))

    resultado: list[SaldoDeVariante] = []
    for variante in (await session.scalars(consulta)).unique().all():
        try:
            saldo = compute_balance(variante.to_domain_entries())
        except LedgerInconsistencyError:
            # Mesma política de degradação da vitrine: a variante com ledger
            # corrompido vira "esgotada" em vez de derrubar o painel inteiro.
            # O painel é justamente onde alguém vai olhar para descobrir o
            # problema; não pode ser a tela que o esconde atrás de um 500.
            logger.exception("ledger inconsistente no SKU %s", variante.sku)
            saldo = StockBalance(on_hand=0, reserved=0)

        produto = variante.product
        resultado.append(
            SaldoDeVariante(
                sku=variante.sku,
                produto=produto.name,
                slug=produto.slug,
                medida=variante.size,
                cor=variante.color,
                categoria=produto.modality.name if produto.modality else "Sem categoria",
                preco_cents=variante.price.cents,
                ativa=variante.active,
                saldo=saldo,
                minimo=variante.min_stock if variante.min_stock is not None else minimo_padrao,
            )
        )
    return resultado


async def vendidos_por_sku(
    session: AsyncSession, periodo: Periodo | None = None
) -> dict[str, int]:
    """Quantas peças de cada SKU saíram, em pedidos que viraram dinheiro."""
    consulta = _faturaveis(
        _no_periodo(
            select(OrderItem.sku, func.sum(OrderItem.quantity))
            .join(Order, Order.id == OrderItem.order_id)
            .group_by(OrderItem.sku),
            periodo,
        )
    )
    return {sku: int(quantidade) for sku, quantidade in (await session.execute(consulta)).all()}


# ------------------------------------------------------------------- resumo


@dataclass(frozen=True, slots=True)
class Resumo:
    faturamento_cents: int
    vendas: int
    ticket_medio_cents: int
    produtos_vendidos: int
    produtos_em_estoque: int
    estoque_baixo: int
    sem_estoque: int
    clientes: int
    pedidos_pendentes: int
    #: Quanto do faturamento veio do período anterior de mesmo tamanho. É o
    #: que permite ao cartão dizer "+12% contra os 30 dias anteriores" em vez
    #: de um número solto, que não responde a pergunta que se faz ao olhar.
    faturamento_anterior_cents: int


async def resumo(
    session: AsyncSession, periodo: Periodo, minimo_padrao: int
) -> Resumo:
    faturamento = await session.scalar(
        _faturaveis(_no_periodo(select(func.coalesce(func.sum(Order.total_cents), 0)), periodo))
    )
    vendas = await session.scalar(
        _faturaveis(_no_periodo(select(func.count(Order.id)), periodo))
    )

    anterior = Periodo(
        inicio=periodo.inicio - (periodo.fim - periodo.inicio),
        fim=periodo.inicio,
        rotulo="período anterior",
    )
    faturamento_antes = await session.scalar(
        _faturaveis(_no_periodo(select(func.coalesce(func.sum(Order.total_cents), 0)), anterior))
    )

    pecas = await session.scalar(
        _faturaveis(
            _no_periodo(
                select(func.coalesce(func.sum(OrderItem.quantity), 0)).join(
                    Order, Order.id == OrderItem.order_id
                ),
                periodo,
            )
        )
    )

    pendentes = await session.scalar(
        select(func.count(Order.id)).where(Order.status == OrderStatus.PENDING)
    )
    # Administrador não é cliente: sem o filtro, uma loja recém-aberta anuncia
    # "1 cliente cadastrado" que é a própria pessoa lendo o painel.
    clientes = await session.scalar(
        select(func.count(User.id)).where(User.role != Role.ADMIN)
    )

    lista = await saldos(session, minimo_padrao)
    por_situacao: defaultdict[str, int] = defaultdict(int)
    for item in lista:
        por_situacao[item.situacao] += 1

    faturamento = int(faturamento or 0)
    vendas = int(vendas or 0)

    return Resumo(
        faturamento_cents=faturamento,
        vendas=vendas,
        # Divisão inteira e não arredondamento para cima: ticket médio é
        # dinheiro, e dinheiro nesta base é `int` de centavos do começo ao fim.
        ticket_medio_cents=faturamento // vendas if vendas else 0,
        produtos_vendidos=int(pecas or 0),
        produtos_em_estoque=por_situacao["normal"] + por_situacao["baixo"],
        estoque_baixo=por_situacao["baixo"],
        sem_estoque=por_situacao["zerado"],
        clientes=int(clientes or 0),
        pedidos_pendentes=int(pendentes or 0),
        faturamento_anterior_cents=int(faturamento_antes or 0),
    )


# ------------------------------------------------------------------- séries


@dataclass(frozen=True, slots=True)
class PontoDaSerie:
    instante: datetime
    rotulo: str
    faturamento_cents: int
    vendas: int


def _chave_do_balde(quando: datetime, balde: str) -> datetime:
    quando = quando.astimezone(UTC)
    if balde == "hora":
        return quando.replace(minute=0, second=0, microsecond=0)
    dia = quando.replace(hour=0, minute=0, second=0, microsecond=0)
    if balde == "dia":
        return dia
    if balde == "semana":
        return dia - timedelta(days=dia.weekday())
    return dia.replace(day=1)


def _proximo_balde(atual: datetime, balde: str) -> datetime:
    if balde == "hora":
        return atual + timedelta(hours=1)
    if balde == "dia":
        return atual + timedelta(days=1)
    if balde == "semana":
        return atual + timedelta(days=7)
    # Mês: cair no dia 28 do mês seguinte e normalizar evita a aritmética de
    # 30/31 dias e o fevereiro.
    return (atual.replace(day=28) + timedelta(days=4)).replace(day=1)


def _rotulo(quando: datetime, balde: str) -> str:
    if balde == "hora":
        return quando.strftime("%Hh")
    if balde == "mes":
        return quando.strftime("%m/%Y")
    return quando.strftime("%d/%m")


async def serie(session: AsyncSession, periodo: Periodo) -> list[PontoDaSerie]:
    """Faturamento e número de vendas por balde de tempo.

    **Os baldes vazios entram com zero.** Um gráfico que pula o dia sem venda
    desenha uma linha contínua por cima do buraco e mente sobre a frequência:
    três vendas em três dias seguidos e três vendas em três meses viram a
    mesma figura.

    A agregação é feita em Python de propósito. `strftime` é do SQLite e
    `date_trunc` é do Postgres; fazer no banco amarraria o painel ao dialeto
    que o projeto pretende trocar. Com o volume de uma loja de portfólio o
    custo é irrelevante, e a nota fica para quando não for: aí isto vira
    consulta agregada por dialeto, não Python mais esperto.
    """
    linhas = (
        await session.execute(
            _faturaveis(
                _no_periodo(select(Order.created_at, Order.total_cents), periodo)
            ).order_by(Order.created_at)
        )
    ).all()

    balde = periodo.balde
    somas: defaultdict[datetime, list[int]] = defaultdict(lambda: [0, 0])
    for quando, total in linhas:
        chave = _chave_do_balde(quando, balde)
        somas[chave][0] += int(total)
        somas[chave][1] += 1

    pontos: list[PontoDaSerie] = []
    cursor = _chave_do_balde(periodo.inicio, balde)
    limite = periodo.fim
    while cursor < limite:
        faturamento, vendas = somas.get(cursor, [0, 0])
        pontos.append(
            PontoDaSerie(
                instante=cursor,
                rotulo=_rotulo(cursor, balde),
                faturamento_cents=faturamento,
                vendas=vendas,
            )
        )
        cursor = _proximo_balde(cursor, balde)
    return pontos


# ------------------------------------------------------- rankings e fatias


@dataclass(frozen=True, slots=True)
class LinhaDeRanking:
    rotulo: str
    detalhe: str
    quantidade: int
    faturamento_cents: int


async def mais_vendidos(
    session: AsyncSession, periodo: Periodo, limite: int = 8
) -> list[LinhaDeRanking]:
    """Os produtos que mais saíram, por peça vendida.

    Agrupa por **nome copiado na linha do pedido**, e não pelo produto do
    catálogo: o `variant_id` é anulável (variante descontinuada não apaga o
    histórico), então agrupar pela chave estrangeira jogaria fora justamente
    as vendas de quem saiu de linha — que é o dado mais interessante de um
    ranking histórico.
    """
    consulta = (
        _faturaveis(
            _no_periodo(
                select(
                    OrderItem.name,
                    func.sum(OrderItem.quantity),
                    func.sum(OrderItem.unit_price_cents * OrderItem.quantity),
                ).join(Order, Order.id == OrderItem.order_id),
                periodo,
            )
        )
        .group_by(OrderItem.name)
        .order_by(func.sum(OrderItem.quantity).desc())
        .limit(limite)
    )
    return [
        LinhaDeRanking(
            rotulo=nome, detalhe="", quantidade=int(quantidade), faturamento_cents=int(total)
        )
        for nome, quantidade, total in (await session.execute(consulta)).all()
    ]


async def por_categoria(
    session: AsyncSession, periodo: Periodo, limite: int = 8
) -> list[LinhaDeRanking]:
    """Vendas por modalidade — que é o que esta loja chama de categoria.

    O `LEFT JOIN` é obrigatório nos dois saltos: a linha do pedido pode ter
    perdido a variante, e o produto pode não ter modalidade (o FK é anulável
    de propósito desde a Fase 0.5). Com `JOIN` interno essas vendas sumiriam
    da distribuição, e a soma das fatias deixaria de bater com o faturamento
    do cartão — o tipo de divergência que faz perder a confiança no painel
    inteiro.
    """
    consulta = (
        _faturaveis(
            _no_periodo(
                select(
                    func.coalesce(Modality.name, "Sem categoria"),
                    func.sum(OrderItem.quantity),
                    func.sum(OrderItem.unit_price_cents * OrderItem.quantity),
                )
                .select_from(OrderItem)
                .join(Order, Order.id == OrderItem.order_id)
                .outerjoin(Variant, Variant.id == OrderItem.variant_id)
                .outerjoin(Product, Product.id == Variant.product_id)
                .outerjoin(Modality, Modality.id == Product.modality_id),
                periodo,
            )
        )
        .group_by(func.coalesce(Modality.name, "Sem categoria"))
        .order_by(func.sum(OrderItem.unit_price_cents * OrderItem.quantity).desc())
        .limit(limite)
    )
    return [
        LinhaDeRanking(
            rotulo=nome, detalhe="", quantidade=int(quantidade), faturamento_cents=int(total)
        )
        for nome, quantidade, total in (await session.execute(consulta)).all()
    ]


# ------------------------------------------------------------------ dinheiro


def reais(cents: int) -> str:
    """Centavos em decimal, para a saída JSON. Nunca `float` no meio."""
    return str(Money(cents).as_decimal)


@dataclass(slots=True)
class ClienteAgregado:
    """Um comprador, com ou sem conta.

    A loja vende para os dois, então o painel precisa dos dois. A chave é o
    e-mail em minúsculas: é o que liga o pedido de convidado de terça à conta
    criada na quinta, e é o mesmo critério de identidade que o cadastro usa.
    """

    email: str
    nome: str
    tem_conta: bool
    pedidos: int = 0
    total_cents: int = 0
    ultima_compra: datetime | None = None
    cadastro: datetime | None = None
    historico: list[Order] = field(default_factory=list)
