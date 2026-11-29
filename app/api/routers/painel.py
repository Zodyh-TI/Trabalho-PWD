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

O blueprint inteiro exige administrador. A checagem está no `before_request`,
não em cada função — endpoint novo entra protegido por padrão.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from flask import Blueprint, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import admin_atual
from app.api.http import ErroHttp, corpo, json
from app.api.http import consulta as param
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
from app.config import get_settings
from app.domain.address import Endereco
from app.domain.money import Money
from app.domain.orders import OrderStatus
from app.domain.payments import PaymentMethod, PaymentStatus
from app.domain.stock import StockEntryKind, compute_balance
from app.infra.db import db, travar
from app.infra.models import Order, Product, StockEntryRow, User, Variant
from app.services import analytics
from app.services.fidelidade import placar_da_conta

bp = Blueprint("painel", __name__, url_prefix="/api/painel")


@bp.before_request
def _so_admin() -> None:
    admin_atual()


def _datas() -> tuple[date | None, date | None]:
    """`de` (início do período personalizado) e `ate` (fim, incluído inteiro)."""
    return param("de", date | None, None), param("ate", date | None, None)


def _periodo() -> analytics.Periodo:
    """O período da query string: `faixa` (hoje · 7d · 30d · 3m · 6m · 1a), `de`, `ate`."""
    faixa = param("faixa", str, "30d")
    de, ate = _datas()
    try:
        return analytics.periodo_de(faixa, de, ate)
    except ValueError as erro:
        # 422 e não 400: o pedido está bem formado, o valor é que não serve.
        raise ErroHttp(422, str(erro)) from erro


def _dinheiro(cents: int) -> Decimal:
    return Money(cents).as_decimal


# -------------------------------------------------------------------- cartões


@bp.get("/resumo")
def ver_resumo() -> Response:
    """Os oito cartões."""
    periodo = _periodo()
    dados = analytics.resumo(db.session, periodo, get_settings().estoque_minimo_padrao)

    # Variação contra o período anterior. `None` quando o anterior foi zero:
    # de zero para qualquer coisa não é "+100%", é "não havia base" — e
    # inventar um número aqui viraria um "+∞%" no cartão.
    variacao: float | None = None
    if dados.faturamento_anterior_cents:
        delta = dados.faturamento_cents - dados.faturamento_anterior_cents
        variacao = round(delta * 100 / dados.faturamento_anterior_cents, 1)

    return json(ResumoOut(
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
    ))


# --------------------------------------------------------------------- séries


@bp.get("/serie")
def ver_serie() -> Response:
    """Uma série com as duas medidas, e **dois gráficos** na tela.

    Faturamento e contagem vêm juntos porque saem da mesma varredura de
    pedidos; desenhá-los no mesmo par de eixos é que não acontece. Reais e
    unidades não compartilham escala, e o gráfico de dois eixos y é o erro
    que faz duas curvas se cruzarem em pontos que não significam nada.
    """
    periodo = _periodo()
    pontos = analytics.serie(db.session, periodo)
    return json(SerieOut(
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
    ))


@bp.get("/mais-vendidos")
def ver_mais_vendidos() -> Response:
    """Ranking de produto."""
    periodo = _periodo()
    limite = param("limite", int, 8, ge=1, le=30)
    return _ranking(analytics.mais_vendidos(db.session, periodo, limite))


def _ranking(linhas: list[Any]) -> Response:
    return json([
        RankingOut(
            rotulo=linha.rotulo,
            quantidade=linha.quantidade,
            faturamento=_dinheiro(linha.faturamento_cents),
        )
        for linha in linhas
    ])


@bp.get("/categorias")
def ver_categorias() -> Response:
    """Vendas por modalidade."""
    periodo = _periodo()
    limite = param("limite", int, 8, ge=1, le=30)
    return _ranking(analytics.por_categoria(db.session, periodo, limite))


# -------------------------------------------------------------------- estoque


def _estoque(
    session: Session,
    minimo_padrao: int,
    situacao: str,
    busca: str,
    limite: int,
) -> EstoqueOut:
    lista = analytics.saldos(session, minimo_padrao)
    vendidos = analytics.vendidos_por_sku(session)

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


@bp.get("/estoque")
def ver_estoque() -> Response:
    """A tabela de estoque. `situacao`: todos · disponivel · baixo · zerado;
    `busca`: nome do produto ou SKU."""
    situacao = param("situacao", str, "todos")
    busca = param("busca", str, "")
    limite = param("limite", int, 200, ge=1, le=500)
    return json(
        _estoque(db.session, get_settings().estoque_minimo_padrao, situacao, busca, limite)
    )


@bp.get("/alertas")
def ver_alertas() -> Response:
    """O que precisa de reposição, do mais urgente para o menos.

    Zerado antes de baixo, e dentro de cada grupo o menor saldo primeiro. É a
    ordem em que alguém agiria — e uma lista de alerta ordenada por outra
    coisa é uma lista que se para de ler.
    """
    limite = param("limite", int, 12, ge=1, le=50)
    lista = analytics.saldos(db.session, get_settings().estoque_minimo_padrao)
    criticos = [i for i in lista if i.situacao in {"baixo", "zerado"}]
    ordem = {"zerado": 0, "baixo": 1}
    criticos.sort(key=lambda i: (ordem[i.situacao], i.disponivel, i.produto))
    return json([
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
    ])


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


def _vendas(
    session: Session,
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

    pedidos = list((session.scalars(consulta.limit(limite))).unique().all())
    if metodo is not None:
        # O filtro de forma de pagamento acontece em Python porque a resposta
        # depende de *qual* cobrança vale (ver `_forma_de_pagamento`), e isso
        # é regra, não coluna. Fazer no SQL exigiria repetir a regra lá.
        pedidos = [p for p in pedidos if _forma_de_pagamento(p) is metodo]
    return pedidos


@bp.get("/vendas")
def ver_vendas() -> Response:
    """A tabela de vendas. `busca`: cliente, e-mail ou número do pedido."""
    situacao = param("situacao", OrderStatus | None, None)
    metodo = param("metodo", PaymentMethod | None, None)
    busca = param("busca", str, "")
    de, ate = _datas()
    limite = param("limite", int, 100, ge=1, le=500)
    pedidos = _vendas(db.session, situacao, metodo, busca, de, ate, limite)
    return json([_linha_de_venda(p) for p in pedidos])


@bp.get("/vendas/<numero>")
def ver_venda(numero: str) -> Response:
    """O pedido inteiro."""
    pedido = db.session.scalar(
        select(Order)
        .where(Order.number == numero)
        .options(
            selectinload(Order.items),
            selectinload(Order.payments),
            selectinload(Order.shipment),
        )
    )
    if pedido is None:
        raise ErroHttp(404, f"pedido {numero} não existe")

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

    return json(VendaDetalheOut(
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
    ))


# ------------------------------------------------------------------- clientes


def _clientes(session: Session, busca: str) -> list[analytics.ClienteAgregado]:
    """Junta contas e compradores de convidado pela mesma chave: o e-mail.

    A loja vende para os dois, então o painel precisa dos dois. Mostrar só
    quem tem conta esconderia a maior parte das vendas desta loja — e mostrar
    só quem comprou esconderia quem se cadastrou e ainda não comprou.
    """
    por_email: dict[str, analytics.ClienteAgregado] = {}

    for conta in (session.scalars(select(User).order_by(User.created_at))).all():
        por_email[conta.email] = analytics.ClienteAgregado(
            email=conta.email,
            nome=conta.name,
            tem_conta=True,
            cadastro=conta.created_at,
        )

    pedidos = (
        session.scalars(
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


@bp.get("/clientes")
def ver_clientes() -> Response:
    """Quem comprou. `busca`: nome ou e-mail."""
    busca = param("busca", str, "")
    limite = param("limite", int, 100, ge=1, le=500)
    return json([_linha_de_cliente(c) for c in _clientes(db.session, busca)[:limite]])


@bp.get("/clientes/<email>")
def ver_cliente(email: str) -> Response:
    """Um cliente e o histórico."""
    session = db.session
    alvo = email.strip().lower()
    for cliente in _clientes(session, ""):
        if cliente.email == alvo:
            base = _linha_de_cliente(cliente)
            conta = session.scalar(select(User).where(User.email == alvo))
            placar = (placar_da_conta(session, conta.id))[0] if conta else None
            return json(ClienteDetalheOut(
                **base.model_dump(),
                nivel=placar.nivel.nome if placar else None,
                pontos=placar.pontos if placar else None,
                # Do mais recente para o mais antigo: o histórico se lê de
                # trás para frente.
                historico=[_linha_de_venda(p) for p in reversed(cliente.historico)],
            ))
    raise ErroHttp(404, "não há cliente com este e-mail")


# ------------------------------------------------------------------- produtos


@bp.get("/produtos")
def ver_produtos() -> Response:
    """O catálogo para a operação. `busca`: nome ou slug;
    `situacao`: todos · ativos · inativos."""
    busca = param("busca", str, "")
    situacao = param("situacao", str, "todos")
    limite = param("limite", int, 200, ge=1, le=500)
    session = db.session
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

    produtos = (session.scalars(consulta.limit(limite))).unique().all()
    vendidos = analytics.vendidos_por_sku(session)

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
    return json(saida)


@bp.put("/produtos/<slug>")
def editar_produto(slug: str) -> Response:
    """Altera preço, promoção, texto ou situação. Grava na tabela da loja — não numa cópia.

    O efeito aparece na vitrine na requisição seguinte, pelo mesmo
    `Variant.price` que o checkout usa para cobrar. Não há sincronização
    porque não há dois lugares.

    O que **não** se altera por aqui está fora do schema, e a ausência é a
    garantia: slug (é o endereço da página), estoque (é ledger, tem endpoint
    próprio) e preço de variante (promoção de medida encalhada é outra
    decisão, e misturá-la com o preço do produto esconderia qual das duas
    está valendo).
    """
    patch = corpo(ProdutoPatchIn)
    session = db.session
    produto = session.scalar(
        select(Product)
        .where(Product.slug == slug)
        .options(
            selectinload(Product.variants).selectinload(Variant.stock_entries),
            selectinload(Product.images),
        )
        .execution_options(populate_existing=True)
    )
    if produto is None:
        raise ErroHttp(404, f"produto {slug} não existe")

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
        session.rollback()
        raise ErroHttp(422, "o preço promocional precisa ser menor que o preço de tabela")

    produto.updated_at = datetime.now(UTC)
    session.commit()
    session.refresh(produto)

    vendidos = analytics.vendidos_por_sku(session)
    ativas = [v for v in produto.variants if v.active]
    return json(ProdutoAdminOut(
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
    ))


# -------------------------------------------------------------------- ledger


@bp.post("/variantes/<sku>/movimento")
def lancar_movimento(sku: str) -> Response:
    """Lança entrada ou ajuste de estoque (201). Nunca corrige o saldo por UPDATE.

    O estoque desta loja é append-only desde a Fase 0, e o painel não é
    exceção — se fosse, a auditoria que o ledger existe para dar valeria até
    a primeira correção feita pela tela.

    Só `inbound` e `adjustment` são aceitos. `reserve`, `release` e `commit`
    pertencem ao checkout: lançá-los na mão soltaria peça reservada de um
    pedido vivo, ou baixaria estoque sem pedido nenhum do outro lado.
    """
    movimento = corpo(MovimentoIn)
    session = db.session
    permitidos = {StockEntryKind.INBOUND, StockEntryKind.ADJUSTMENT}
    try:
        tipo = StockEntryKind(movimento.tipo)
    except ValueError as erro:
        raise ErroHttp(422, f"tipo de lançamento desconhecido: {movimento.tipo}") from erro
    if tipo not in permitidos:
        raise ErroHttp(422, f"{tipo.value} é lançamento do checkout, não do painel")

    variante_id = session.scalar(select(Variant.id).where(Variant.sku == sku))
    if variante_id is None:
        raise ErroHttp(404, f"SKU {sku} não existe")
    # Trava antes de ler o saldo: dois ajustes simultâneos conferiam o mesmo saldo.
    travar(session, Variant, [variante_id])
    variante = session.scalar(
        select(Variant)
        .where(Variant.id == variante_id)
        .options(selectinload(Variant.stock_entries), selectinload(Variant.product))
        .execution_options(populate_existing=True)
    )
    assert variante is not None

    if movimento.quantidade == 0:
        raise ErroHttp(422, "lançamento de quantidade zero não tem sentido")
    if movimento.quantidade < 0 and tipo is not StockEntryKind.ADJUSTMENT:
        raise ErroHttp(422, "recebimento com quantidade negativa")

    saldo_antes = compute_balance(variante.to_domain_entries())
    if saldo_antes.on_hand + movimento.quantidade < 0:
        # O domínio estouraria com `LedgerInconsistencyError` na próxima
        # leitura, e aí o estrago já estaria gravado. Barrar antes de gravar
        # transforma um ledger corrompido numa mensagem de erro.
        raise ErroHttp(
            409, f"o ajuste deixaria o estoque negativo: há {saldo_antes.on_hand} em mãos"
        )

    session.add(
        StockEntryRow(
            variant_id=variante.id,
            kind=tipo,
            quantity=movimento.quantidade,
            reference=movimento.motivo.strip() or "painel",
        )
    )
    session.commit()

    item = _item_de_estoque(session, sku, get_settings().estoque_minimo_padrao)
    return json(item, status=201)


@bp.put("/variantes/<sku>/minimo")
def definir_minimo(sku: str) -> Response:
    """Define o estoque mínimo da variante. `minimo: null` devolve a variante ao padrão da loja.

    Herdar e decidir são estados diferentes, e a tela mostra os dois de
    formas diferentes. Sem o nulo, "voltar ao padrão" viraria digitar o
    número do padrão à mão — e a variante passaria a carregar uma decisão que
    ninguém tomou, que deixa de acompanhar a política quando ela mudar.
    """
    dados = corpo(MinimoIn)
    session = db.session
    variante = session.scalar(select(Variant).where(Variant.sku == sku))
    if variante is None:
        raise ErroHttp(404, f"SKU {sku} não existe")

    variante.min_stock = dados.minimo
    session.commit()
    return json(_item_de_estoque(session, sku, get_settings().estoque_minimo_padrao))


def _item_de_estoque(
    session: Session, sku: str, minimo_padrao: int
) -> EstoqueItemOut:
    """Relê a variante depois de escrever, para a tela receber o saldo novo.

    Reler em vez de calcular na memória: o saldo é derivado do ledger, e o
    ledger acabou de ganhar uma linha. Devolver a conta feita antes do commit
    é como a tela passa a mostrar um número que o banco não confirma.
    """
    estoque = _estoque(session, minimo_padrao, "todos", sku, 500)
    for item in estoque.itens:
        if item.sku == sku:
            return item
    raise ErroHttp(404, f"SKU {sku} não existe")


# ----------------------------------------------------------------- relatórios


#: Começos que o Excel/LibreOffice interpretam como fórmula (chr(9) = TAB, chr(13) = CR).
_INICIO_DE_FORMULA = ("=", "+", "-", "@", chr(9), chr(13))


def _celula_segura(valor: Any) -> Any:
    """Neutraliza fórmula em texto digitado por cliente (injeção de CSV, OWASP).

    Um cliente que se cadastra como `=HYPERLINK("https://...")` virava um link
    clicável (ou pior) na planilha do admin. O apóstrofo na frente faz a
    planilha mostrar o texto como texto. Números ficam intactos: só `str` muda.
    """
    if isinstance(valor, str) and valor.startswith(_INICIO_DE_FORMULA):
        return "'" + valor
    return valor


def _csv(cabecalho: list[str], linhas: list[list[Any]], nome: str) -> Response:
    """CSV com BOM e ponto e vírgula, porque o destino é o Excel em pt-BR.

    Sem o BOM, o Excel lê UTF-8 como Latin-1 e "Esqui All-Mountain" vira
    mojibake na primeira coluna. Com vírgula como separador, ele joga a linha
    inteira numa célula só na configuração brasileira. Nenhum dos dois é
    padrão do `csv`; os dois são o que faz o arquivo abrir certo.
    """
    buffer = io.StringIO()
    escritor = csv.writer(buffer, delimiter=";")
    escritor.writerow(cabecalho)
    escritor.writerows([[_celula_segura(c) for c in linha] for linha in linhas])
    dados = "﻿" + buffer.getvalue()

    return Response(
        dados,
        content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nome}.csv"'},
    )


@bp.get("/relatorios/<tipo>.csv")
def exportar(tipo: str) -> Response:
    """Exporta um relatório. Os mesmos dados das telas, no formato que abre em planilha.

    Sai do mesmo lugar que o gráfico: um relatório que consulta por outro
    caminho é um relatório que um dia discorda da tela, e aí não se sabe qual
    dos dois acreditar.
    """
    periodo = _periodo()
    session = db.session
    settings = get_settings()

    if tipo == "faturamento":
        pontos = analytics.serie(session, periodo)
        return _csv(
            ["periodo", "faturamento", "vendas"],
            [[p.rotulo, analytics.reais(p.faturamento_cents), p.vendas] for p in pontos],
            f"faturamento-{periodo.balde}",
        )

    if tipo == "vendas":
        pedidos = _vendas(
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
        linhas = analytics.mais_vendidos(session, periodo, 100)
        return _csv(
            ["produto", "pecas", "faturamento"],
            [[x.rotulo, x.quantidade, analytics.reais(x.faturamento_cents)] for x in linhas],
            "mais-vendidos",
        )

    if tipo == "estoque":
        estoque = _estoque(session, settings.estoque_minimo_padrao, "todos", "", 500)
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
        clientes = _clientes(session, "")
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
        linhas = analytics.por_categoria(session, periodo, 100)
        return _csv(
            ["categoria", "pecas", "faturamento"],
            [[x.rotulo, x.quantidade, analytics.reais(x.faturamento_cents)] for x in linhas],
            "categorias",
        )

    raise ErroHttp(404, f"relatório desconhecido: {tipo}")
