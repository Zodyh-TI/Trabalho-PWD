"""Carga de demonstração: catálogo, estoque, contas e histórico de vendas.

    python -m scripts.seed            # idempotente: rodar 2x não duplica nada
    python -m scripts.seed --reset    # apaga catálogo, pedidos e contas e recarrega

Roda depois de `alembic upgrade head`.

**Idempotente de verdade**: famílias, modalidades e produtos são localizados
pelo slug, variantes pelo SKU e contas pelo e-mail. O que já existe é
atualizado; o que falta é criado; produto que saiu do catálogo é desativado
(não apagado — pedidos antigos apontam para ele). O histórico de vendas só é
gerado uma vez, marcado pela chave `seed-*`.

As fotos seguem o padrão `web/static/img/produtos/{slug}/{slug}-packshot.webp`.
Enquanto o `.webp` não existe, o seed desenha um placeholder `.svg` no mesmo
lugar e aponta para ele. Quando as fotos chegarem (ver
`scripts/otimizar_imagens.py`), basta rodar o seed de novo.
"""

from __future__ import annotations

import json
import random
import sys
import unicodedata
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.domain.catalog import ProductKind
from app.domain.identity import Role
from app.domain.media import ImageKind
from app.domain.orders import OrderStatus
from app.domain.payments import PaymentMethod, PaymentStatus
from app.domain.stock import StockEntryKind
from app.domain.tracking import DURACAO_TOTAL, destino_por_cep
from app.infra.db import sessao_avulsa
from app.infra.models import (
    AddressRow,
    Family,
    FavoriteRow,
    Modality,
    Order,
    OrderItem,
    PaymentRow,
    ProcessedEvent,
    Product,
    ProductImageRow,
    RefreshTokenRow,
    Shipment,
    StockEntryRow,
    User,
    Variant,
)
from app.infra.security import construir_hasher
from scripts import placeholders as ph
from scripts.catalogo import EXPEDICOES, FAMILIAS, MODALIDADES, PRODUTOS, ProdutoSeed

IMG = ph.IMG

TESTE_EMAIL, TESTE_SENHA = "teste@drop.com", "Teste@2025"
OUTRO_EMAIL, OUTRO_SENHA = "outro@drop.com", "Outro@2025"

NOMES = [
    "Ana Ribeiro", "Bruno Carvalho", "Camila Duarte", "Diego Nogueira", "Elisa Martins",
    "Felipe Andrade", "Gabriela Rocha", "Henrique Lima", "Isabela Farias", "João Pedro Alves",
    "Karina Souza", "Lucas Mendes", "Marina Teixeira", "Nicolas Barros", "Olivia Campos",
]

ENDERECOS = [
    ("01310-100", "Avenida Paulista", "Bela Vista", "São Paulo", "SP"),
    ("22041-001", "Avenida Atlântica", "Copacabana", "Rio de Janeiro", "RJ"),
    ("30130-010", "Avenida Afonso Pena", "Centro", "Belo Horizonte", "MG"),
    ("80020-310", "Rua XV de Novembro", "Centro", "Curitiba", "PR"),
    ("88015-200", "Rua Felipe Schmidt", "Centro", "Florianópolis", "SC"),
    ("90010-150", "Rua dos Andradas", "Centro Histórico", "Porto Alegre", "RS"),
    ("70040-010", "Setor Comercial Sul", "Asa Sul", "Brasília", "DF"),
    ("40020-000", "Rua Chile", "Centro", "Salvador", "BA"),
]

TERRENO_DA_FAMILIA = {
    "neve": "neve", "montanha": "rocha", "mar": "mar", "ar": "ar",
    "expedicao": "neve", "clube": "gramado",
}


def _ascii(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return "".join(c if c.isalnum() else "-" for c in base.lower()).strip("-")


def _sku(slug: str, medida: str, cor: str) -> str:
    partes = [p[:3] for p in slug.split("-") if p][:3]
    return f"{'-'.join(partes).upper()}-{_ascii(medida).upper()}-{_ascii(cor)[:3].upper()}"


# ------------------------------------------------------------------ imagens


def _url(caminho_sem_ext: str, placeholder: str) -> str:
    """O `.webp` real se existe; senão grava o `.svg` provisório e usa ele."""
    webp = IMG / f"{caminho_sem_ext}.webp"
    if webp.exists():
        return f"/static/img/{caminho_sem_ext}.webp"
    ph.gravar(IMG / f"{caminho_sem_ext}.svg", placeholder)
    return f"/static/img/{caminho_sem_ext}.svg"


def _imagens_do_produto(
    p: ProdutoSeed, familia_nome: str, terreno: str
) -> list[ProductImageRow]:
    base = f"produtos/{p.slug}/{p.slug}"
    return [
        ProductImageRow(
            url=_url(f"{base}-packshot", ph.packshot(p.nome, familia_nome)),
            alt=f"{p.nome}, {p.linha.lower()}, em fundo marfim",
            kind=ImageKind.FLAT, position=0,
        ),
        ProductImageRow(
            url=_url(f"{base}-lifestyle", ph.lifestyle(p.nome, terreno, familia_nome)),
            alt=f"{p.nome} em uso, em paisagem de {familia_nome.lower()}",
            kind=ImageKind.ACTION, position=1,
        ),
        ProductImageRow(
            url=_url(f"{base}-detalhe", ph.detalhe(p.nome, p.acabamento or p.linha)),
            alt=f"Detalhe do acabamento: {p.acabamento or p.linha}",
            kind=ImageKind.DETAIL, position=2,
        ),
    ]


def imagens_de_marca() -> dict[str, str]:
    urls: dict[str, str] = {}
    for f in FAMILIAS:
        terreno = TERRENO_DA_FAMILIA[f["slug"]]
        urls[f"familia-{f['slug']}"] = _url(
            f"marca/familia-{f['slug']}", ph.tile_familia(f["name"], terreno)
        )
        urls[f"banner-{f['slug']}"] = _url(
            f"marca/banner-{f['slug']}", ph.banner(f["name"], terreno, f["tagline"])
        )
    terrenos = {"alpes": "neve", "patagonia": "rocha", "havai": "mar"}
    for slug, nome, sub, _cena in EXPEDICOES:
        _url(f"marca/expedicao-{slug}", ph.cartao_expedicao(nome, terrenos[slug], sub))
    _url("marca/acesso", ph.acesso())
    return urls


# ------------------------------------------------------------------ upserts


def _por(session: Session, modelo, **filtro):  # type: ignore[no-untyped-def]
    return session.scalar(select(modelo).filter_by(**filtro))


def carregar_catalogo(session: Session, agora: datetime) -> list[Variant]:
    """Cria ou atualiza o catálogo. Devolve as variantes **criadas agora**."""
    marca = imagens_de_marca()
    familias: dict[str, Family] = {}
    for pos, f in enumerate(FAMILIAS):
        fam = _por(session, Family, slug=f["slug"]) or Family(slug=f["slug"])
        fam.name, fam.tagline, fam.summary = f["name"], f["tagline"], f["summary"]
        fam.accent, fam.position, fam.active = f["accent"], pos, True
        fam.image_url = marca[f"familia-{f['slug']}"]
        fam.banner_url = marca[f"banner-{f['slug']}"]
        session.add(fam)
        familias[f["slug"]] = fam
    slugs_familia = [f["slug"] for f in FAMILIAS]
    for velha in session.scalars(select(Family).where(Family.slug.not_in(slugs_familia))):
        velha.active = False
    session.flush()

    modalidades: dict[str, Modality] = {}
    for pos, (slug, nome, fam_slug, terreno, tagline) in enumerate(MODALIDADES):
        m = _por(session, Modality, slug=slug) or Modality(slug=slug)
        fam = familias[fam_slug]
        m.name, m.tagline, m.terrain, m.family_id = nome, tagline, terreno, fam.id
        m.summary = fam.summary
        m.accent, m.position, m.active = fam.accent, pos, True
        m.hero_url, m.hero_alt = fam.banner_url, f"{nome}: {tagline}"
        session.add(m)
        modalidades[slug] = m
    slugs_mod = [m[0] for m in MODALIDADES]
    for velha in session.scalars(select(Modality).where(Modality.slug.not_in(slugs_mod))):
        velha.active = False
    session.flush()

    familia_da_mod = {m[0]: m[2] for m in MODALIDADES}
    novas: list[Variant] = []
    for pos, p in enumerate(PRODUTOS):
        fam_slug = familia_da_mod[p.modalidade]
        fam_nome = familias[fam_slug].name
        produto = _por(session, Product, slug=p.slug)
        if produto is None:
            # Os mais recentes do catálogo aparecem em NOVIDADES na home.
            produto = Product(slug=p.slug, created_at=agora - timedelta(days=120 - pos * 4))
            session.add(produto)
        produto.name, produto.description = p.nome, p.descricao
        produto.base_price_cents = p.preco * 100
        produto.modality_id = modalidades[p.modalidade].id
        produto.kind = ProductKind(p.tipo)
        produto.material, produto.limited_edition = p.linha, p.limitada
        produto.specs_json = json.dumps(p.specs, ensure_ascii=False)
        produto.position, produto.active = pos, True
        session.flush()

        # Imagens: substituídas a cada rodada (o estado final é sempre o mesmo).
        session.execute(
            delete(ProductImageRow).where(ProductImageRow.product_id == produto.id)
        )
        for img in _imagens_do_produto(p, fam_nome, TERRENO_DA_FAMILIA[fam_slug]):
            img.product_id = produto.id
            session.add(img)

        skus_validos = set()
        for medida in p.medidas:
            for cor in p.cores:
                sku = _sku(p.slug, medida, cor)
                skus_validos.add(sku)
                v = _por(session, Variant, sku=sku)
                if v is None:
                    v = Variant(sku=sku, product_id=produto.id, size=medida, color=cor)
                    session.add(v)
                    novas.append(v)
                v.active = True
        for v in session.scalars(select(Variant).where(Variant.product_id == produto.id)):
            if v.sku not in skus_validos:
                v.active = False

    slugs = [p.slug for p in PRODUTOS]
    for velho in session.scalars(select(Product).where(Product.slug.not_in(slugs))):
        velho.active = False
    session.flush()
    return novas


#: A senha de exemplo do admin, publicada no README e no .env.example.
SENHA_ADMIN_DE_EXEMPLO = "drop-admin-2026"


def conferir_senha_do_admin(senha: str, debug: bool) -> None:
    """Fora do desenvolvimento, recusa a senha de exemplo (ou curta) para o admin.

    A senha de exemplo está no repositório: um servidor publicado com ela tem
    o painel aberto para qualquer pessoa que leia o README.
    """
    if debug:
        return
    if senha == SENHA_ADMIN_DE_EXEMPLO or len(senha) < 10:
        raise SystemExit(
            "ADMIN_SENHA é a senha de exemplo (ou tem menos de 10 caracteres) com DEBUG=false. "
            "Defina uma senha forte no .env antes de rodar o seed em produção."
        )


def carregar_contas(session: Session, agora: datetime) -> dict[str, User]:
    settings = get_settings()
    conferir_senha_do_admin(settings.admin_senha, settings.debug)
    hasher = construir_hasher()
    contas = [
        (settings.admin_email.lower(), "Administração DROP", settings.admin_senha, Role.ADMIN),
        (TESTE_EMAIL, "Teste DROP", TESTE_SENHA, Role.CLIENTE),
        (OUTRO_EMAIL, "Outra Pessoa", OUTRO_SENHA, Role.CLIENTE),
    ]
    contas += [
        (f"{_ascii(nome).replace('-', '.')}@exemplo.com", nome, "cliente-drop-2026", Role.CLIENTE)
        for nome in NOMES[:8]
    ]
    saida: dict[str, User] = {}
    for i, (email, nome, senha, papel) in enumerate(contas):
        u = _por(session, User, email=email)
        if u is None:
            u = User(email=email, name=nome, password_hash=hasher.hash(senha), role=papel,
                     created_at=agora - timedelta(days=200 - i * 7))
            session.add(u)
        elif papel is Role.ADMIN:
            # A senha do admin acompanha o .env: trocar lá e rodar o seed basta.
            if not hasher.verificar(settings.admin_senha, u.password_hash):
                u.password_hash = hasher.hash(settings.admin_senha)
            u.role = Role.ADMIN
        saida[email] = u
    session.flush()

    # Um endereço salvo para cada conta de demonstração do README.
    for email, (cep, rua, bairro, cidade, uf), numero in [
        (TESTE_EMAIL, ENDERECOS[0], "1000"), (OUTRO_EMAIL, ENDERECOS[1], "500"),
    ]:
        u = saida[email]
        tem = session.scalar(
            select(func.count(AddressRow.id)).where(AddressRow.user_id == u.id)
        )
        if not tem:
            session.add(AddressRow(
                user_id=u.id, label="Casa", recipient=u.name, zip_code=cep, street=rua,
                street_number=numero, district=bairro, city=cidade, state=uf, is_default=True,
            ))
    return saida


def _pedido(rng: random.Random, n: int, conta: User | None, nome: str, variantes: list[Variant],
            criado: datetime, status: OrderStatus, agora: datetime,
            endereco: tuple[str, str, str, str, str] | None = None) -> Order:
    cep, rua, bairro, cidade, uf = endereco or rng.choice(ENDERECOS)
    itens, subtotal = [], 0
    for v in variantes:
        qtd = 1
        preco = v.price.cents
        subtotal += preco * qtd
        itens.append(OrderItem(variant_id=v.id, sku=v.sku, name=v.product.name, size=v.size,
                               color=v.color, unit_price_cents=preco, quantity=qtd))
    frete = 0 if subtotal >= 89900 else 2490
    pago = status in (OrderStatus.PAID, OrderStatus.SHIPPED, OrderStatus.DELIVERED)
    email = conta.email if conta else f"{_ascii(nome).replace('-', '.')}@exemplo.com"
    numero = f"DRP-{criado:%y%m}-{n:03X}{rng.randint(0, 0xFFF):03X}"
    pedido = Order(
        number=numero, idempotency_key=f"seed-{n}", status=status,
        user_id=conta.id if conta else None, payer_name=nome, payer_email=email,
        zip_code=cep, street=rua, street_number=str(rng.randint(10, 2500)),
        district=bairro, city=cidade, state=uf,
        subtotal_cents=subtotal, shipping_cents=frete, total_cents=subtotal + frete,
        created_at=criado, items=itens, receipt_sent_at=criado if pago else None,
    )
    metodo = rng.choice([PaymentMethod.PIX, PaymentMethod.PIX, PaymentMethod.CARD])
    pedido.payments.append(PaymentRow(
        provider="fake", provider_id=f"seed_{n:05d}_{metodo}", method=metodo,
        status=PaymentStatus.APPROVED if pago else PaymentStatus.EXPIRED,
        amount_cents=subtotal + frete, message="Aprovada" if pago else "Cobrança encerrada",
        created_at=criado,
    ))
    if pago:
        destino = destino_por_cep(cep)
        recente = agora - criado < timedelta(days=1)
        pedido.shipment = Shipment(
            code=f"DR{rng.randint(0, 10**9 - 1):09d}CH", zip_code=cep,
            dest_name=destino.nome, dest_uf=destino.uf, dest_lat=destino.lat, dest_lon=destino.lon,
            started_at=agora - timedelta(seconds=DURACAO_TOTAL // 3) if recente else criado,
        )
    return pedido


def carregar_historico(session: Session, contas: dict[str, User],
                       novas: list[Variant], agora: datetime) -> int:
    """Pedidos de demonstração para o painel e para "Meus pedidos". Uma vez só."""
    ja = session.scalar(
        select(func.count(Order.id)).where(Order.idempotency_key.like("seed-%"))
    )
    if ja:
        return 0

    rng = random.Random(2026)
    variantes = list(session.scalars(
        select(Variant).join(Product)
        .where(Variant.active.is_(True), Product.active.is_(True))
        .options(selectinload(Variant.product))
    ))
    # As contas do README ficam só com os pedidos abaixo: assim o DROP Clube
    # do teste mostra um nível intermediário, com barra de progresso.
    clientes = [u for u in contas.values()
                if u.role is Role.CLIENTE and u.email not in (TESTE_EMAIL, OUTRO_EMAIL)]
    pedidos: list[Order] = []

    # Os pedidos das contas do README: um a caminho e um entregue para o teste,
    # um para a outra conta (é ele que o teste NÃO pode ver).
    teste, outro = contas[TESTE_EMAIL], contas[OUTRO_EMAIL]
    pedidos.append(_pedido(rng, 0, teste, teste.name, rng.sample(variantes, 1),
                           agora - timedelta(hours=2), OrderStatus.PAID, agora, ENDERECOS[0]))
    pedidos.append(_pedido(rng, 1, teste, teste.name, rng.sample(variantes, 2),
                           agora - timedelta(days=24), OrderStatus.DELIVERED, agora, ENDERECOS[0]))
    pedidos.append(_pedido(rng, 2, outro, outro.name, rng.sample(variantes, 1),
                           agora - timedelta(days=9), OrderStatus.DELIVERED, agora, ENDERECOS[1]))

    for n in range(3, 130):
        dias = int(rng.triangular(0, 170, 10))
        criado = agora - timedelta(days=dias, hours=rng.randint(0, 23), minutes=rng.randint(0, 59))
        criado = min(criado, agora - timedelta(hours=3))
        conta = rng.choice(clientes) if rng.random() < 0.45 else None
        nome = conta.name if conta else rng.choice(NOMES)
        sorteio = rng.random()
        if sorteio < 0.07:
            status = OrderStatus.EXPIRED
        elif dias < 3:
            status = OrderStatus.PAID
        elif dias < 8:
            status = OrderStatus.SHIPPED
        else:
            status = OrderStatus.DELIVERED
        escolhidas = rng.sample(variantes, k=rng.choice([1, 1, 1, 2]))
        pedidos.append(_pedido(rng, n, conta, nome, escolhidas, criado, status, agora))

    vendidos: dict[int, int] = {}
    for pedido in pedidos:
        session.add(pedido)
        pago = pedido.status is not OrderStatus.EXPIRED
        for item in pedido.items:
            session.add(StockEntryRow(variant_id=item.variant_id, kind=StockEntryKind.RESERVE,
                                      quantity=item.quantity, reference=pedido.number,
                                      created_at=pedido.created_at))
            session.add(StockEntryRow(
                variant_id=item.variant_id,
                kind=StockEntryKind.COMMIT if pago else StockEntryKind.RELEASE,
                quantity=item.quantity, reference=pedido.number,
                created_at=pedido.created_at + timedelta(minutes=5),
            ))
            if pago:
                vendidos[item.variant_id] = vendidos.get(item.variant_id, 0) + item.quantity

    # Variantes que já existiam (catálogo carregado antes do histórico) recebem
    # uma reposição do que "venderam", para o ledger nunca ficar negativo.
    ids_novas = {v.id for v in novas}
    for vid, qtd in vendidos.items():
        if vid not in ids_novas:
            session.add(StockEntryRow(variant_id=vid, kind=StockEntryKind.INBOUND, quantity=qtd,
                                      reference="NF-REPOSICAO",
                                      created_at=agora - timedelta(days=171)))
    # Reserva das variantes novas também precisa cobrir o vendido.
    for v in novas:
        v_vendido = vendidos.get(v.id, 0)
        if v_vendido:
            session.add(StockEntryRow(variant_id=v.id, kind=StockEntryKind.INBOUND,
                                      quantity=v_vendido, reference="NF-ABERTURA",
                                      created_at=agora - timedelta(days=172)))
    return len(pedidos)


def estoque_inicial(session: Session, novas: list[Variant], agora: datetime) -> None:
    """Saldo de abertura das variantes novas. Algumas baixas de propósito (alertas)."""
    rng = random.Random(7)
    for v in novas:
        sorteio = rng.random()
        sobra = 0 if sorteio < 0.05 else rng.randint(1, 2) if sorteio < 0.2 else rng.randint(4, 14)
        if sobra:
            session.add(StockEntryRow(variant_id=v.id, kind=StockEntryKind.INBOUND, quantity=sobra,
                                      reference="NF-ABERTURA",
                                      created_at=agora - timedelta(days=175)))


def limpar(session: Session) -> None:
    for modelo in (
        ProcessedEvent, PaymentRow, Shipment, OrderItem, Order, StockEntryRow, FavoriteRow,
        AddressRow, ProductImageRow, Variant, Product, Modality, Family, RefreshTokenRow, User,
    ):
        session.execute(delete(modelo))
    session.commit()


def carregar() -> None:
    agora = datetime.now(UTC)
    with sessao_avulsa() as session:
        if "--reset" in sys.argv:
            limpar(session)
        novas = carregar_catalogo(session, agora)
        contas = carregar_contas(session, agora)
        session.flush()
        estoque_inicial(session, novas, agora)
        session.flush()
        n_pedidos = carregar_historico(session, contas, novas, agora)
        session.commit()

        total_produtos = session.scalar(
            select(func.count(Product.id)).where(Product.active.is_(True))
        )
        total_variantes = session.scalar(
            select(func.count(Variant.id)).where(Variant.active.is_(True))
        )

    settings = get_settings()
    print(f"Catálogo: {len(FAMILIAS)} famílias, {len(MODALIDADES)} modalidades, "
          f"{total_produtos} produtos ativos, {total_variantes} variantes "
          f"({len(novas)} criadas agora).")
    print(f"Histórico: {n_pedidos} pedidos criados agora" if n_pedidos else
          "Histórico: já existia, nada a criar.")
    print(f"Admin:  {settings.admin_email} / (senha do .env: ADMIN_SENHA)")
    print(f"Teste:  {TESTE_EMAIL} / {TESTE_SENHA}")
    print(f"Outro:  {OUTRO_EMAIL} / {OUTRO_SENHA}")


if __name__ == "__main__":
    carregar()
