"""A API do painel administrativo.

    GET  /api/painel/resumo               os oito cartões
    GET  /api/painel/serie                faturamento e vendas no tempo
    GET  /api/painel/mais-vendidos        ranking de produto
    GET  /api/painel/categorias           distribuição por modalidade
    GET  /api/painel/estoque              a tabela de estoque, com filtros
    GET  /api/painel/alertas              estoque baixo e zerado
    GET  /api/painel/vendas               a tabela de vendas, com filtros
    GET  /api/painel/vendas/{numero}      o pedido inteiro
    GET  /api/painel/clientes             quem comprou, com conta ou sem
    GET  /api/painel/clientes/{email}     um cliente e o histórico dele
    GET  /api/painel/produtos             o catálogo do ponto de vista da operação
    PUT  /api/painel/produtos/{slug}      preço, promoção, texto, ativo
    PUT  /api/painel/variantes/{sku}/minimo       estoque mínimo da variante
    POST /api/painel/variantes/{sku}/movimento    lançamento no ledger
    GET  /api/painel/relatorios/{tipo}.csv        exportação

**Tudo aqui é leitura do mesmo banco que a loja usa.** Não há tabela de
métricas, nem job de consolidação, nem cópia de produto: o painel e a vitrine
leem as mesmas linhas. É por isso que uma compra aparece no painel sem que
ninguém tenha sincronizado nada — não existe o que sincronizar.

As duas escritas (produto e estoque) são o outro lado da mesma moeda: elas
gravam na tabela da loja, então o efeito aparece na vitrine na requisição
seguinte, pelo mesmo caminho de sempre.

O router inteiro exige administrador. A dependência está na declaração, não
em cada função — endpoint novo entra protegido por padrão.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import SessionDep, SettingsDep, admin_atual
from app.api.schemas import EnderecoOut, OrderItemOut, PaymentOut
from app.api.schemas_painel import (
    AlertaOut,
    ClienteDetalheOut,
    ClienteLinhaOut,
    EstoqueItemOut,
    EstoqueOut,
    MinimoIn,
    MovimentoIn,
    PontoSerieOut,
    ProdutoAdminOut,
    ProdutoPatchIn,
    RankingOut,
    ResumoOut,
    SerieOut,
    VendaDetalheOut,
    VendaLinhaOut,
)
from app.domain.address import Endereco
from app.domain.money import Money
from app.domain.orders import OrderStatus
from app.domain.payments import PaymentMethod, PaymentStatus
from app.domain.stock import StockEntryKind, compute_balance
from app.infra.models import Order, Product, StockEntryRow, User, Variant
from app.services import analytics
from app.services.fidelidade import placar_da_conta

router = APIRouter(
    prefix="/api/painel",
    tags=["painel"],
    dependencies=[Depends(admin_atual)],
)

FaixaDep = Annotated[str, Query(description="hoje · 7d · 30d · 3m · 6m · 1a")]
DeDep = Annotated[date | None, Query(description="Início do período personalizado")]
AteDep = Annotated[date | None, Query(description="Fim, incluído por inteiro")]


def _periodo(faixa: str, de: date | None, ate: date | None) -> analytics.Periodo:
    try:
        return analytics.periodo_de(faixa, de, ate)
    except ValueError as erro:
        # 422 e não 400: o pedido está bem formado, o valor é que não serve.
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(erro)) from erro


def _dinheiro(cents: int) -> Decimal:
    return Money(cents).as_decimal


# -------------------------------------------------------------------- cartões


@router.get("/resumo", response_model=ResumoOut, summary="Os oito cartões")
async def ver_resumo(
    session: SessionDep,
    settings: SettingsDep,
    faixa: FaixaDep = "30d",
    de: DeDep = None,
    ate: AteDep = None,
) -> ResumoOut:
    periodo = _periodo(faixa, de, ate)
    dados = await analytics.resumo(session, periodo, settings.estoque_minimo_padrao)

    # Variação contra o período anterior. `None` quando o anterior foi zero:
    # de zero para qualquer coisa não é "+100%", é "não havia base" — e
    # inventar um número aqui viraria um "+∞%" no cartão.
    variacao: float | None = None
    if dados.faturamento_anterior_cents:
        delta = dados.faturamento_cents - dados.faturamento_anterior_cents
        variacao = round(delta * 100 / dados.faturamento_anterior_cents, 1)

    return ResumoOut(
        faturamento=_dinheiro(dados.faturamento_cents),
        vendas=dados.vendas,
        ticket_medio=_dinheiro(dados.ticket_medio_cents),
        produtos_vendidos=dados.produtos_vendidos,
        produtos_em_estoque=dados.produtos_em_estoque,
        estoque_baixo=dados.estoque_baixo,
        sem_estoque=dados.sem_estoque,
        clientes=dados.clientes,
        pedidos_pendentes=dados.pedidos_pendentes,
        faturamento_anterior=_dinheiro(dados.faturamento_anterior_cents),
        variacao_percentual=variacao,
        periodo=periodo.rotulo,
        de=periodo.inicio,
        ate=periodo.fim,
    )


# --------------------------------------------------------------------- séries


@router.get("/serie", response_model=SerieOut, summary="Faturamento e vendas no tempo")
async def ver_serie(
    session: SessionDep,
    faixa: FaixaDep = "30d",
    de: DeDep = None,
    ate: AteDep = None,
) -> SerieOut:
    """Uma série com as duas medidas, e **dois gráficos** na tela.

    Faturamento e contagem vêm juntos porque saem da mesma varredura de
    pedidos; desenhá-los no mesmo par de eixos é que não acontece. Reais e
    unidades não compartilham escala, e o gráfico de dois eixos y é o erro
    que faz duas curvas se cruzarem em pontos que não significam nada.
    """
    periodo = _periodo(faixa, de, ate)
    pontos = await analytics.serie(session, periodo)
    return SerieOut(
        periodo=periodo.rotulo,
        balde=periodo.balde,
        pontos=[
            PontoSerieOut(
                instante=p.instante,
                rotulo=p.rotulo,
                faturamento=_dinheiro(p.faturamento_cents),
                vendas=p.vendas,
            )
            for p in pontos
        ],
        total=_dinheiro(sum(p.faturamento_cents for p in pontos)),
        vendas=sum(p.vendas for p in pontos),
    )


@router.get("/mais-vendidos", response_model=list[RankingOut], summary="Ranking de produto")
async def ver_mais_vendidos(
    session: SessionDep,
    faixa: FaixaDep = "30d",
    de: DeDep = None,
    ate: AteDep = None,
    limite: Annotated[int, Query(ge=1, le=30)] = 8,
) -> list[RankingOut]:
    linhas = await analytics.mais_vendidos(session, _periodo(faixa, de, ate), limite)
    return [
        RankingOut(
            rotulo=linha.rotulo,
            quantidade=linha.quantidade,
            faturamento=_dinheiro(linha.faturamento_cents),
        )
        for linha in linhas
    ]


@router.get("/categorias", response_model=list[RankingOut], summary="Vendas por modalidade")
async def ver_categorias(
    session: SessionDep,
    faixa: FaixaDep = "30d",
    de: DeDep = None,
    ate: AteDep = None,
    limite: Annotated[int, Query(ge=1, le=30)] = 8,
) -> list[RankingOut]:
    linhas = await analytics.por_categoria(session, _periodo(faixa, de, ate), limite)
    return [
        RankingOut(
            rotulo=linha.rotulo,
            quantidade=linha.quantidade,
            faturamento=_dinheiro(linha.faturamento_cents),
        )
        for linha in linhas
    ]


# -------------------------------------------------------------------- estoque


async def _estoque(
    session: AsyncSession,
    minimo_padrao: int,
    situacao: str,
    busca: str,
    limite: int,
) -> EstoqueOut:
    lista = await analytics.saldos(session, minimo_padrao)
    vendidos = await analytics.vendidos_por_sku(session)

    # As contagens são do catálogo inteiro, **antes** do filtro: os números
    # do topo não podem mudar conforme quem olha digita na busca. Contador
    # que responde ao filtro vira uma segunda pergunta ("baixo entre o quê?")
    # exatamente quando se queria uma resposta.
    normais = sum(1 for i in lista if i.situacao == "normal")
    baixos = sum(1 for i in lista if i.situacao == "baixo")
    zerados = sum(1 for i in lista if i.situacao == "zerado")

    filtrada = lista
    if situacao in {"normal", "baixo", "zerado"}:
        filtrada = [i for i in filtrada if i.situacao == situacao]
    elif situacao == "disponivel":
        filtrada = [i for i in filtrada if i.disponivel > 0]

    if busca:
        alvo = busca.strip().lower()
        filtrada = [
            i for i in filtrada if alvo in i.produto.lower() or alvo in i.sku.lower()
        ]

    # Do mais crítico para o menos: quem abre a tela de estoque quer ver o
    # que está acabando, não a ordem alfabética do catálogo.
    ordem = {"zerado": 0, "baixo": 1, "normal": 2}
    filtrada.sort(key=lambda i: (ordem[i.situacao], i.disponivel, i.produto))

    return EstoqueOut(
        itens=[
            EstoqueItemOut(
                sku=i.sku,
                produto=i.produto,
                slug=i.slug,
                medida=i.medida,
                cor=i.cor,
                categoria=i.categoria,
                preco=_dinheiro(i.preco_cents),
                disponivel=i.disponivel,
                reservado=i.saldo.reserved,
                em_maos=i.saldo.on_hand,
                minimo=i.minimo,
                minimo_proprio=None if i.minimo == minimo_padrao else i.minimo,
                vendidos=vendidos.get(i.sku, 0),
                situacao=i.situacao,
                ativa=i.ativa,
            )
            for i in filtrada[:limite]
        ],
        total=len(filtrada),
        normais=normais,
        baixos=baixos,
        zerados=zerados,
    )


@router.get("/estoque", response_model=EstoqueOut, summary="A tabela de estoque")
async def ver_estoque(
    session: SessionDep,
    settings: SettingsDep,
    situacao: Annotated[str, Query(description="todos · disponivel · baixo · zerado")] = "todos",
    busca: Annotated[str, Query(description="Nome do produto ou SKU")] = "",
    limite: Annotated[int, Query(ge=1, le=500)] = 200,
) -> EstoqueOut:
    return await _estoque(session, settings.estoque_minimo_padrao, situacao, busca, limite)


@router.get("/alertas", response_model=list[AlertaOut], summary="Estoque baixo e zerado")
async def ver_alertas(
    session: SessionDep,
    settings: SettingsDep,
    limite: Annotated[int, Query(ge=1, le=50)] = 12,
) -> list[AlertaOut]:
    """O que precisa de reposição, do mais urgente para o menos.

    Zerado antes de baixo, e dentro de cada grupo o menor saldo primeiro. É a
    ordem em que alguém agiria — e uma lista de alerta ordenada por outra
    coisa é uma lista que se para de ler.
    """
    lista = await analytics.saldos(session, settings.estoque_minimo_padrao)
    criticos = [i for i in lista if i.situacao in {"baixo", "zerado"}]
    ordem = {"zerado": 0, "baixo": 1}
    criticos.sort(key=lambda i: (ordem[i.situacao], i.disponivel, i.produto))
    return [
        AlertaOut(
            sku=i.sku,
            produto=i.produto,
            medida=i.medida,
            cor=i.cor,
            disponivel=i.disponivel,
            minimo=i.minimo,
            situacao=i.situacao,
        )
        for i in criticos[:limite]
    ]


# --------------------------------------------------------------------- vendas


def _forma_de_pagamento(pedido: Order) -> PaymentMethod | None:
    """A cobrança que vale: a aprovada; na falta dela, a última aberta.

    Um pedido pode ter várias — Pix que venceu e cartão depois é o caso
    comum. Mostrar a primeira diria "Pix" para uma venda paga no cartão.
    """
    aprovadas = [p for p in pedido.payments if p.status is PaymentStatus.APPROVED]
    if aprovadas:
        return aprovadas[-1].method
    return pedido.payments[-1].method if pedido.payments else None


def _linha_de_venda(pedido: Order) -> VendaLinhaOut:
    return VendaLinhaOut(
        numero=pedido.number,
        cliente=pedido.payer_name,
        email=pedido.payer_email,
        tem_conta=pedido.user_id is not None,
        data=pedido.created_at,
        itens=len(pedido.items),
        pecas=sum(i.quantity for i in pedido.items),
        total=_dinheiro(pedido.total_cents),
        forma_de_pagamento=_forma_de_pagamento(pedido),
        situacao=pedido.status,
    )


async def _vendas(
    session: AsyncSession,
    situacao: OrderStatus | None,
    metodo: PaymentMethod | None,
    busca: str,
    de: date | None,
    ate: date | None,
    limite: int,
) -> list[Order]:
    consulta = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.payments))
        .order_by(Order.created_at.desc())
    )
    if situacao is not None:
        consulta = consulta.where(Order.status == situacao)
    if de is not None:
        consulta = consulta.where(
            Order.created_at >= datetime.combine(de, datetime.min.time(), tzinfo=UTC)
        )
    if ate is not None:
        # O dia do "até" entra inteiro — ver `periodo_de`.
        fim = datetime.combine(ate, datetime.min.time(), tzinfo=UTC)
        consulta = consulta.where(Order.created_at < fim.replace(hour=23, minute=59, second=59))
    if busca:
        alvo = f"%{busca.strip().lower()}%"
        consulta = consulta.where(
            or_(
                func.lower(Order.payer_name).like(alvo),
                func.lower(Order.payer_email).like(alvo),
                func.lower(Order.number).like(alvo),
            )
        )

    pedidos = list((await session.scalars(consulta.limit(limite))).unique().all())
    if metodo is not None:
        # O filtro de forma de pagamento acontece em Python porque a resposta
        # depende de *qual* cobrança vale (ver `_forma_de_pagamento`), e isso
        # é regra, não coluna. Fazer no SQL exigiria repetir a regra lá.
        pedidos = [p for p in pedidos if _forma_de_pagamento(p) is metodo]
    return pedidos


@router.get("/vendas", response_model=list[VendaLinhaOut], summary="A tabela de vendas")
async def ver_vendas(
    session: SessionDep,
    situacao: Annotated[OrderStatus | None, Query()] = None,
    metodo: Annotated[PaymentMethod | None, Query()] = None,
    busca: Annotated[str, Query(description="Cliente, e-mail ou número do pedido")] = "",
    de: DeDep = None,
    ate: AteDep = None,
    limite: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[VendaLinhaOut]:
    pedidos = await _vendas(session, situacao, metodo, busca, de, ate, limite)
    return [_linha_de_venda(p) for p in pedidos]


@router.get(
    "/vendas/{numero}", response_model=VendaDetalheOut, summary="O pedido inteiro"
)
async def ver_venda(numero: str, session: SessionDep) -> VendaDetalheOut:
    pedido = await session.scalar(
        select(Order)
        .where(Order.number == numero)
        .options(
            selectinload(Order.items),
            selectinload(Order.payments),
            selectinload(Order.shipment),
        )
    )
    if pedido is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"pedido {numero} não existe")

    endereco: EnderecoOut | None = None
    if pedido.street:
        e = Endereco(
            logradouro=pedido.street,
            numero=pedido.street_number,
            complemento=pedido.complement,
            bairro=pedido.district,
            cidade=pedido.city,
            uf=pedido.state,
            cep=pedido.zip_code,
        )
        endereco = EnderecoOut(
            logradouro=e.logradouro,
            numero=e.numero,
            complemento=e.complemento,
            bairro=e.bairro,
            cidade=e.cidade,
            uf=e.uf,
            cep=e.cep,
            linha_1=e.linha_1,
            linha_2=e.linha_2,
        )

    # Desconto é calculado, não guardado: hoje dá zero em todo pedido porque
    # a loja não concede nenhum. Quando conceder, a conta já está no lugar.
    desconto = pedido.subtotal_cents + pedido.shipping_cents - pedido.total_cents

    return VendaDetalheOut(
        numero=pedido.number,
        situacao=pedido.status,
        cliente=pedido.payer_name,
        email=pedido.payer_email,
        tem_conta=pedido.user_id is not None,
        data=pedido.created_at,
        endereco=endereco,
        subtotal=_dinheiro(pedido.subtotal_cents),
        frete=_dinheiro(pedido.shipping_cents),
        desconto=_dinheiro(desconto),
        total=_dinheiro(pedido.total_cents),
        itens=[
            OrderItemOut(
                sku=i.sku,
                name=i.name,
                size=i.size,
                color=i.color,
                unit_price=_dinheiro(i.unit_price_cents),
                quantity=i.quantity,
                total=_dinheiro(i.unit_price_cents * i.quantity),
            )
            for i in pedido.items
        ],
        pagamentos=[
            PaymentOut(
                id=p.id,
                method=p.method,
                status=p.status,
                message=p.message,
                amount=_dinheiro(p.amount_cents),
                qr_payload=p.qr_payload or None,
                expires_at=p.expires_at,
            )
            for p in pedido.payments
        ],
        codigo_de_rastreio=pedido.shipment.code if pedido.shipment else None,
        comprovante_em=pedido.receipt_sent_at,
    )


# ------------------------------------------------------------------- clientes


async def _clientes(session: AsyncSession, busca: str) -> list[analytics.ClienteAgregado]:
    """Junta contas e compradores de convidado pela mesma chave: o e-mail.

    A loja vende para os dois, então o painel precisa dos dois. Mostrar só
    quem tem conta esconderia a maior parte das vendas desta loja — e mostrar
    só quem comprou esconderia quem se cadastrou e ainda não comprou.
    """
    por_email: dict[str, analytics.ClienteAgregado] = {}

    for conta in (await session.scalars(select(User).order_by(User.created_at))).all():
        por_email[conta.email] = analytics.ClienteAgregado(
            email=conta.email,
            nome=conta.name,
            tem_conta=True,
            cadastro=conta.created_at,
        )

    pedidos = (
        await session.scalars(
            select(Order).options(selectinload(Order.items)).order_by(Order.created_at)
        )
    ).all()

    for pedido in pedidos:
        email = pedido.payer_email.strip().lower()
        cliente = por_email.get(email)
        if cliente is None:
            cliente = analytics.ClienteAgregado(
                email=email,
                nome=pedido.payer_name,
                tem_conta=False,
                # Sem conta, a "data de cadastro" honesta é a da primeira
                # compra. Os pedidos vêm ordenados, então esta é a primeira.
                cadastro=pedido.created_at,
            )
            por_email[email] = cliente

        cliente.historico.append(pedido)
        if pedido.status in analytics.FATURAVEIS:
            cliente.pedidos += 1
            cliente.total_cents += pedido.total_cents
            cliente.ultima_compra = pedido.created_at

    lista = list(por_email.values())
    if busca:
        alvo = busca.strip().lower()
        lista = [c for c in lista if alvo in c.nome.lower() or alvo in c.email]

    lista.sort(key=lambda c: (-c.total_cents, c.nome.lower()))
    return lista


def _linha_de_cliente(cliente: analytics.ClienteAgregado) -> ClienteLinhaOut:
    return ClienteLinhaOut(
        nome=cliente.nome,
        email=cliente.email,
        telefone=None,
        tem_conta=cliente.tem_conta,
        pedidos=cliente.pedidos,
        total_gasto=_dinheiro(cliente.total_cents),
        ultima_compra=cliente.ultima_compra,
        cadastro=cliente.cadastro,
    )


@router.get("/clientes", response_model=list[ClienteLinhaOut], summary="Quem comprou")
async def ver_clientes(
    session: SessionDep,
    busca: Annotated[str, Query(description="Nome ou e-mail")] = "",
    limite: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ClienteLinhaOut]:
    return [_linha_de_cliente(c) for c in (await _clientes(session, busca))[:limite]]


@router.get(
    "/clientes/{email}", response_model=ClienteDetalheOut, summary="Um cliente e o histórico"
)
async def ver_cliente(email: str, session: SessionDep) -> ClienteDetalheOut:
    alvo = email.strip().lower()
    for cliente in await _clientes(session, ""):
        if cliente.email == alvo:
            base = _linha_de_cliente(cliente)
            conta = await session.scalar(select(User).where(User.email == alvo))
            placar = (await placar_da_conta(session, conta.id))[0] if conta else None
            return ClienteDetalheOut(
                **base.model_dump(),
                nivel=placar.nivel.nome if placar else None,
                pontos=placar.pontos if placar else None,
                # Do mais recente para o mais antigo: o histórico se lê de
                # trás para frente.
                historico=[_linha_de_venda(p) for p in reversed(cliente.historico)],
            )
    raise HTTPException(status.HTTP_404_NOT_FOUND, "não há cliente com este e-mail")


# ------------------------------------------------------------------- produtos


@router.get("/produtos", response_model=list[ProdutoAdminOut], summary="O catálogo para a operação")
async def ver_produtos(
    session: SessionDep,
    settings: SettingsDep,
    busca: Annotated[str, Query(description="Nome ou slug")] = "",
    situacao: Annotated[str, Query(description="todos · ativos · inativos")] = "todos",
    limite: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[ProdutoAdminOut]:
    consulta = (
        select(Product)
        .options(
            selectinload(Product.variants).selectinload(Variant.stock_entries),
            selectinload(Product.images),
        )
        # Ver a nota em `analytics.saldos`: sem isto, a lista relida depois de
        # uma edição volta com o preço anterior.
        .execution_options(populate_existing=True)
        .order_by(Product.name)
    )
    if situacao == "ativos":
        consulta = consulta.where(Product.active.is_(True))
    elif situacao == "inativos":
        consulta = consulta.where(Product.active.is_(False))
    if busca:
        alvo = f"%{busca.strip().lower()}%"
        consulta = consulta.where(
            or_(func.lower(Product.name).like(alvo), func.lower(Product.slug).like(alvo))
        )

    produtos = (await session.scalars(consulta.limit(limite))).unique().all()
    vendidos = await analytics.vendidos_por_sku(session)

    saida: list[ProdutoAdminOut] = []
    for produto in produtos:
        ativas = [v for v in produto.variants if v.active]
        disponivel = sum(
            compute_balance(v.to_domain_entries()).available for v in ativas
        )
        saida.append(
            ProdutoAdminOut(
                slug=produto.slug,
                nome=produto.name,
                descricao=produto.description,
                categoria=produto.modality.name if produto.modality else None,
                tipo=produto.kind,
                preco=_dinheiro(produto.base_price_cents),
                preco_promocional=(
                    _dinheiro(produto.promo_price_cents)
                    if produto.promo_price_cents is not None
                    else None
                ),
                preco_vigente=produto.preco_vigente.as_decimal,
                variantes=len(ativas),
                disponivel=disponivel,
                vendidos=sum(vendidos.get(v.sku, 0) for v in produto.variants),
                imagens=len(produto.images),
                ativo=produto.active,
                criado_em=produto.created_at,
                atualizado_em=produto.updated_at,
            )
        )
    return saida


@router.put(
    "/produtos/{slug}",
    response_model=ProdutoAdminOut,
    summary="Altera preço, promoção, texto ou situação",
)
async def editar_produto(
    slug: str,
    patch: ProdutoPatchIn,
    session: SessionDep,
    settings: SettingsDep,
) -> ProdutoAdminOut:
    """Grava na tabela da loja — não numa cópia.

    O efeito aparece na vitrine na requisição seguinte, pelo mesmo
    `Variant.price` que o checkout usa para cobrar. Não há sincronização
    porque não há dois lugares.

    O que **não** se altera por aqui está fora do schema, e a ausência é a
    garantia: slug (é o endereço da página), estoque (é ledger, tem endpoint
    próprio) e preço de variante (promoção de medida encalhada é outra
    decisão, e misturá-la com o preço do produto esconderia qual das duas
    está valendo).
    """
    produto = await session.scalar(
        select(Product)
        .where(Product.slug == slug)
        .options(
            selectinload(Product.variants).selectinload(Variant.stock_entries),
            selectinload(Product.images),
        )
        .execution_options(populate_existing=True)
    )
    if produto is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"produto {slug} não existe")

    if patch.nome is not None:
        produto.name = patch.nome.strip()
    if patch.descricao is not None:
        produto.description = patch.descricao.strip()
    if patch.preco is not None:
        produto.base_price_cents = Money.from_decimal(patch.preco).cents
    if patch.remover_promocao:
        produto.promo_price_cents = None
    elif patch.preco_promocional is not None:
        produto.promo_price_cents = Money.from_decimal(patch.preco_promocional).cents
    if patch.ativo is not None:
        produto.active = patch.ativo

    # Promoção maior que o preço de tabela é erro de digitação com cara de
    # oferta. Barrar aqui, depois de aplicar os dois campos, é o que pega o
    # caso em que a mesma requisição muda preço e promoção juntos.
    if (
        produto.promo_price_cents is not None
        and produto.promo_price_cents >= produto.base_price_cents
    ):
        await session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "o preço promocional precisa ser menor que o preço de tabela",
        )

    produto.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(produto)

    vendidos = await analytics.vendidos_por_sku(session)
    ativas = [v for v in produto.variants if v.active]
    return ProdutoAdminOut(
        slug=produto.slug,
        nome=produto.name,
        descricao=produto.description,
        categoria=produto.modality.name if produto.modality else None,
        tipo=produto.kind,
        preco=_dinheiro(produto.base_price_cents),
        preco_promocional=(
            _dinheiro(produto.promo_price_cents)
            if produto.promo_price_cents is not None
            else None
        ),
        preco_vigente=produto.preco_vigente.as_decimal,
        variantes=len(ativas),
        disponivel=sum(compute_balance(v.to_domain_entries()).available for v in ativas),
        vendidos=sum(vendidos.get(v.sku, 0) for v in produto.variants),
        imagens=len(produto.images),
        ativo=produto.active,
        criado_em=produto.created_at,
        atualizado_em=produto.updated_at,
    )


# -------------------------------------------------------------------- ledger


@router.post(
    "/variantes/{sku}/movimento",
    response_model=EstoqueItemOut,
    status_code=status.HTTP_201_CREATED,
    summary="Lança entrada ou ajuste de estoque",
)
async def lancar_movimento(
    sku: str,
    movimento: MovimentoIn,
    session: SessionDep,
    settings: SettingsDep,
) -> EstoqueItemOut:
    """Acrescenta um lançamento. Nunca corrige o saldo por UPDATE.

    O estoque desta loja é append-only desde a Fase 0, e o painel não é
    exceção — se fosse, a auditoria que o ledger existe para dar valeria até
    a primeira correção feita pela tela.

    Só `inbound` e `adjustment` são aceitos. `reserve`, `release` e `commit`
    pertencem ao checkout: lançá-los na mão soltaria peça reservada de um
    pedido vivo, ou baixaria estoque sem pedido nenhum do outro lado.
    """
    permitidos = {StockEntryKind.INBOUND, StockEntryKind.ADJUSTMENT}
    try:
        tipo = StockEntryKind(movimento.tipo)
    except ValueError as erro:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"tipo de lançamento desconhecido: {movimento.tipo}",
        ) from erro
    if tipo not in permitidos:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{tipo.value} é lançamento do checkout, não do painel",
        )

    variante = await session.scalar(
        select(Variant)
        .where(Variant.sku == sku)
        .options(selectinload(Variant.stock_entries), selectinload(Variant.product))
    )
    if variante is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"SKU {sku} não existe")

    if movimento.quantidade == 0:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "lançamento de quantidade zero não tem sentido"
        )
    if movimento.quantidade < 0 and tipo is not StockEntryKind.ADJUSTMENT:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "recebimento com quantidade negativa"
        )

    saldo_antes = compute_balance(variante.to_domain_entries())
    if saldo_antes.on_hand + movimento.quantidade < 0:
        # O domínio estouraria com `LedgerInconsistencyError` na próxima
        # leitura, e aí o estrago já estaria gravado. Barrar antes de gravar
        # transforma um ledger corrompido numa mensagem de erro.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"o ajuste deixaria o estoque negativo: há {saldo_antes.on_hand} em mãos",
        )

    session.add(
        StockEntryRow(
            variant_id=variante.id,
            kind=tipo,
            quantity=movimento.quantidade,
            reference=movimento.motivo.strip() or "painel",
        )
    )
    await session.commit()

    return await _item_de_estoque(session, sku, settings.estoque_minimo_padrao)


@router.put(
    "/variantes/{sku}/minimo",
    response_model=EstoqueItemOut,
    summary="Define o estoque mínimo da variante",
)
async def definir_minimo(
    sku: str,
    corpo: MinimoIn,
    session: SessionDep,
    settings: SettingsDep,
) -> EstoqueItemOut:
    """`minimo: null` devolve a variante ao padrão da loja.

    Herdar e decidir são estados diferentes, e a tela mostra os dois de
    formas diferentes. Sem o nulo, "voltar ao padrão" viraria digitar o
    número do padrão à mão — e a variante passaria a carregar uma decisão que
    ninguém tomou, que deixa de acompanhar a política quando ela mudar.
    """
    variante = await session.scalar(select(Variant).where(Variant.sku == sku))
    if variante is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"SKU {sku} não existe")

    variante.min_stock = corpo.minimo
    await session.commit()
    return await _item_de_estoque(session, sku, settings.estoque_minimo_padrao)


async def _item_de_estoque(
    session: AsyncSession, sku: str, minimo_padrao: int
) -> EstoqueItemOut:
    """Relê a variante depois de escrever, para a tela receber o saldo novo.

    Reler em vez de calcular na memória: o saldo é derivado do ledger, e o
    ledger acabou de ganhar uma linha. Devolver a conta feita antes do commit
    é como a tela passa a mostrar um número que o banco não confirma.
    """
    estoque = await _estoque(session, minimo_padrao, "todos", sku, 500)
    for item in estoque.itens:
        if item.sku == sku:
            return item
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"SKU {sku} não existe")


# ----------------------------------------------------------------- relatórios


def _csv(cabecalho: list[str], linhas: list[list[Any]], nome: str) -> StreamingResponse:
    """CSV com BOM e ponto e vírgula, porque o destino é o Excel em pt-BR.

    Sem o BOM, o Excel lê UTF-8 como Latin-1 e "Esqui All-Mountain" vira
    mojibake na primeira coluna. Com vírgula como separador, ele joga a linha
    inteira numa célula só na configuração brasileira. Nenhum dos dois é
    padrão do `csv`; os dois são o que faz o arquivo abrir certo.
    """
    buffer = io.StringIO()
    escritor = csv.writer(buffer, delimiter=";")
    escritor.writerow(cabecalho)
    escritor.writerows(linhas)
    dados = "﻿" + buffer.getvalue()

    return StreamingResponse(
        iter([dados]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nome}.csv"'},
    )


@router.get("/relatorios/{tipo}.csv", summary="Exporta um relatório")
async def exportar(
    tipo: str,
    session: SessionDep,
    settings: SettingsDep,
    faixa: FaixaDep = "30d",
    de: DeDep = None,
    ate: AteDep = None,
) -> StreamingResponse:
    """Os mesmos dados das telas, no formato que abre em planilha.

    Sai do mesmo lugar que o gráfico: um relatório que consulta por outro
    caminho é um relatório que um dia discorda da tela, e aí não se sabe qual
    dos dois acreditar.
    """
    periodo = _periodo(faixa, de, ate)

    if tipo == "faturamento":
        pontos = await analytics.serie(session, periodo)
        return _csv(
            ["periodo", "faturamento", "vendas"],
            [[p.rotulo, analytics.reais(p.faturamento_cents), p.vendas] for p in pontos],
            f"faturamento-{periodo.balde}",
        )

    if tipo == "vendas":
        pedidos = await _vendas(
            session, None, None, "", periodo.inicio.date(), periodo.fim.date(), 500
        )
        return _csv(
            [
                "numero", "data", "cliente", "email", "itens",
                "pecas", "total", "pagamento", "situacao",
            ],
            [
                [
                    p.number,
                    p.created_at.strftime("%d/%m/%Y %H:%M"),
                    p.payer_name,
                    p.payer_email,
                    len(p.items),
                    sum(i.quantity for i in p.items),
                    analytics.reais(p.total_cents),
                    (m.value if (m := _forma_de_pagamento(p)) else ""),
                    p.status.value,
                ]
                for p in pedidos
            ],
            "vendas",
        )

    if tipo == "mais-vendidos":
        linhas = await analytics.mais_vendidos(session, periodo, 100)
        return _csv(
            ["produto", "pecas", "faturamento"],
            [[x.rotulo, x.quantidade, analytics.reais(x.faturamento_cents)] for x in linhas],
            "mais-vendidos",
        )

    if tipo == "estoque":
        estoque = await _estoque(session, settings.estoque_minimo_padrao, "todos", "", 500)
        return _csv(
            [
                "sku", "produto", "categoria", "medida", "cor",
                "disponivel", "reservado", "minimo", "vendidos", "situacao",
            ],
            [
                [
                    i.sku, i.produto, i.categoria, i.medida, i.cor,
                    i.disponivel, i.reservado, i.minimo, i.vendidos, i.situacao,
                ]
                for i in estoque.itens
            ],
            "estoque",
        )

    if tipo == "clientes":
        clientes = await _clientes(session, "")
        return _csv(
            ["nome", "email", "conta", "pedidos", "total_gasto", "ultima_compra", "cadastro"],
            [
                [
                    c.nome,
                    c.email,
                    "sim" if c.tem_conta else "não",
                    c.pedidos,
                    analytics.reais(c.total_cents),
                    c.ultima_compra.strftime("%d/%m/%Y") if c.ultima_compra else "",
                    c.cadastro.strftime("%d/%m/%Y") if c.cadastro else "",
                ]
                for c in clientes
            ],
            "clientes",
        )

    if tipo == "categorias":
        linhas = await analytics.por_categoria(session, periodo, 100)
        return _csv(
            ["categoria", "pecas", "faturamento"],
            [[x.rotulo, x.quantidade, analytics.reais(x.faturamento_cents)] for x in linhas],
            "categorias",
        )

    raise HTTPException(status.HTTP_404_NOT_FOUND, f"relatório desconhecido: {tipo}")
