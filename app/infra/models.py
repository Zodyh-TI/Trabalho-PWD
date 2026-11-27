"""Mapeamento ORM.

O domínio (app/domain) não importa nada daqui — a dependência é sempre
infra -> domain, nunca o contrário. É o que permite testar regra de negócio
sem subir banco.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from app.domain.catalog import ProductKind
from app.domain.identity import Role
from app.domain.media import ImageKind, ProductPhoto
from app.domain.money import Money
from app.domain.orders import LinhaDoPedido, OrderStatus
from app.domain.payments import PaymentMethod, PaymentStatus
from app.domain.stock import StockEntry, StockEntryKind
from app.domain.tracking import Ponto
from app.infra.db import db


def _utcnow() -> datetime:
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator[datetime]):
    """`DateTime` que devolve sempre um datetime com fuso.

    O SQLite não guarda offset: grava-se um datetime em UTC e lê-se um
    ingênuo. Isso não é detalhe de driver — o JSON sai sem `Z`, o navegador
    interpreta como hora **local**, e uma reserva de 30 minutos aparece como
    209 na contagem regressiva de quem está em UTC-3. Foi exatamente o que
    aconteceu na primeira tela de pagamento.

    Então o tipo normaliza nas duas pontas: converte para UTC ao gravar e
    reanexa UTC ao ler. No Postgres, onde a coluna já é `timestamptz`, as
    duas operações são no-ops.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        # Ingênuo na entrada é bug de quem chamou; assumir UTC em silêncio
        # esconderia o erro. Mas estourar aqui derrubaria a gravação inteira
        # por uma questão de apresentação — então normaliza e segue.
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _enum(tipo: type[StrEnum], tamanho: int) -> Enum:
    """Coluna de enum que volta do banco como enum, não como `str`.

    As tabelas antigas guardam enum em `String` e reconstroem na mão
    (`ProductKind(...)`, `ImageKind(...)`), com um comentário em cada ponto
    avisando que esquecer disso faz `is` falhar em silêncio. O aviso já não
    bastou duas vezes. Nas tabelas de pedido o tipo resolve na origem: ainda
    é VARCHAR no banco (`native_enum=False`, nada de tipo ENUM do Postgres
    para migrar depois), e `values_callable` grava o valor minúsculo em vez
    do nome — "pending", não "PENDING".
    """
    return Enum(
        tipo,
        native_enum=False,
        length=tamanho,
        values_callable=lambda e: [membro.value for membro in e],
    )


class Family(db.Model):
    """A família de esportes: o que a loja chama de aba.

    Existe porque "Esportes Radicais" e "Esportes Luxuosos" não vendem para a
    mesma pessoa, e a navegação tem que dizer isso antes da primeira foto. É a
    camada acima da modalidade — nunca do produto: o produto pertence ao
    esporte, e o esporte é que escolhe a companhia.

    Mesma razão da `Modality` para os campos de apresentação morarem aqui:
    abrir uma aba nova é decisão de merchandising, e merchandising não pode
    depender de deploy.
    """

    __tablename__ = "families"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    tagline: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    accent: Mapped[str] = mapped_column(String(9), default="#c9a961")
    #: Foto quadrada do tile da home e banner 21:9 da página da coleção.
    image_url: Mapped[str] = mapped_column(String(500), default="")
    banner_url: Mapped[str] = mapped_column(String(500), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    modalities: Mapped[list[Modality]] = relationship(
        back_populates="family",
        lazy="selectin",
        order_by="Modality.position",
    )


class Modality(db.Model):
    """O esporte: surf, motocross, alpinismo, skate, paraquedismo.

    É a unidade de navegação da loja — cada modalidade tem página própria. Os
    campos de apresentação (`tagline`, `accent`, `hero_url`) vivem aqui, e não
    no front, porque cadastrar uma modalidade nova não pode exigir deploy: é
    trabalho de merchandising, não de engenharia.

    `accent` é a cor da modalidade em hexadecimal. Cor em banco costuma ser
    cheiro de apresentação vazando para o dado, mas aqui ela É dado comercial:
    é a identidade da vitrine daquele esporte, definida por quem monta a
    coleção.
    """

    __tablename__ = "modalities"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    tagline: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    # Anulável pela mesma razão que `Product.modality_id`: cadastrar o esporte
    # antes de decidir em que aba ele entra é fluxo real, e um FK obrigatório
    # forçaria uma família "outros" que ninguém quer ver na navegação.
    family_id: Mapped[int | None] = mapped_column(
        ForeignKey("families.id", ondelete="SET NULL"), nullable=True
    )
    # Onde o esporte acontece: neve, mar, ar, rocha, asfalto, terra.
    terrain: Mapped[str] = mapped_column(String(40), default="")
    hero_url: Mapped[str] = mapped_column(String(500), default="")
    hero_alt: Mapped[str] = mapped_column(String(200), default="")
    accent: Mapped[str] = mapped_column(String(9), default="#c9a961")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    family: Mapped[Family | None] = relationship(back_populates="modalities", lazy="joined")

    products: Mapped[list[Product]] = relationship(
        back_populates="modality",
        lazy="selectin",
        order_by="Product.position",
    )


class Product(db.Model):
    """O item como o cliente pensa nele: 'Esqui All-Mountain'."""

    __tablename__ = "products"
    __table_args__ = (Index("ix_product_modality_kind", "modality_id", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    base_price_cents: Mapped[int] = mapped_column(Integer)
    #: Preço promocional. Nulo = sem promoção, que é o estado normal.
    #:
    #: Entrou com o painel administrativo, e é o **único** campo de preço que
    #: o painel escreve. A regra de qual preço vale mora em `preco_vigente`,
    #: num lugar só: duas telas calculando desconto por conta própria é como
    #: a mesma peça passa a aparecer por preços diferentes em duas páginas.
    promo_price_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Nulo = produto ainda sem modalidade. A coluna é anulável de propósito:
    # cadastrar item antes de decidir a vitrine dele é fluxo real de estoque,
    # e um FK obrigatório forçaria uma modalidade "diversos" que ninguém quer.
    modality_id: Mapped[int | None] = mapped_column(
        ForeignKey("modalities.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[ProductKind] = mapped_column(String(16), default=ProductKind.EQUIPAMENTO)
    #: A linha curta sob o nome no cartão ("snowboard em fibra de carbono").
    material: Mapped[str] = mapped_column(String(160), default="")
    #: Selo "Edição limitada" — usado com parcimônia, de propósito.
    limited_edition: Mapped[bool] = mapped_column(Boolean, default=False)
    #: Especificações como JSON: `[["Peso", "2,9 kg"], ...]`. Lista de pares
    #: e não colunas porque cada modalidade tem as suas.
    specs_json: Mapped[str] = mapped_column(Text, default="[]")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)
    #: Última edição vinda do painel. **Nulo enquanto ninguém editou** — e
    #: nulo é informação: significa "como foi cadastrado". Preencher com a
    #: data de criação faria todo produto parecer recém-mexido, e a coluna
    #: perderia justamente a pergunta que ela responde.
    updated_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)

    modality: Mapped[Modality | None] = relationship(back_populates="products", lazy="joined")

    variants: Mapped[list[Variant]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    images: Mapped[list[ProductImageRow]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="ProductImageRow.position",
    )

    @property
    def base_price(self) -> Money:
        """O preço de tabela. **Não** é necessariamente o que se cobra."""
        return Money(self.base_price_cents)

    @property
    def preco_vigente(self) -> Money:
        """O preço que vale hoje: a promoção, se houver; a tabela, se não.

        É o único lugar que decide isso. `Variant.price` cai aqui, a vitrine
        cai em `Variant.price`, e o checkout também — então promoção posta no
        painel aparece na loja e é cobrada no pedido pelo mesmo caminho, sem
        nenhuma tela recalculando por conta própria.
        """
        if self.promo_price_cents is not None:
            return Money(self.promo_price_cents)
        return Money(self.base_price_cents)

    def to_domain_photos(self) -> list[ProductPhoto]:
        """Converte linhas do ORM nos objetos puros que o domínio sabe ordenar.

        O `ImageKind(...)` não é decorativo: a coluna é `String`, então o driver
        devolve `str` puro na leitura. Sem reconstruir o enum aqui, qualquer
        comparação por identidade (`is ImageKind.FLAT`) falha silenciosamente e
        a vitrine passa a mostrar a primeira foto qualquer.
        """
        return [
            ProductPhoto(
                url=row.url,
                alt=row.alt,
                kind=ImageKind(row.kind),
                position=row.position,
            )
            for row in self.images
        ]


class Variant(db.Model):
    """O item como o estoque pensa nele: 'Esqui All-Mountain / Grafite / 172'.

    É aqui que mora o SKU e é aqui que se conta estoque — nunca no Product.
    Modelar estoque no produto é o erro que obriga a reescrever a loja depois.
    """

    __tablename__ = "variants"
    __table_args__ = (
        UniqueConstraint("product_id", "size", "color", name="uq_variant_combo"),
        Index("ix_variant_active", "product_id", "active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    sku: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    size: Mapped[str] = mapped_column(String(16))
    color: Mapped[str] = mapped_column(String(40))
    # Nulo = herda o preço do produto. Permite promoção só na medida encalhada.
    price_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: A partir de quantas peças o painel chama de "estoque baixo".
    #:
    #: Nulo = usa o padrão da loja (`estoque_minimo_padrao` nas settings), e
    #: é assim que as 966 variantes existentes entraram: sem ninguém ter
    #: decidido nada sobre cada uma. Gravar um número em todas na migração
    #: seria inventar uma política de reposição produto a produto que não
    #: existiu — e depois não haveria como distinguir o que foi decidido do
    #: que foi preenchido em massa.
    min_stock: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    product: Mapped[Product] = relationship(back_populates="variants")
    stock_entries: Mapped[list[StockEntryRow]] = relationship(
        back_populates="variant",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    @property
    def price(self) -> Money:
        if self.price_cents is not None:
            return Money(self.price_cents)
        return self.product.preco_vigente

    def to_domain_entries(self) -> list[StockEntry]:
        """Converte linhas do ORM nos objetos puros que o domínio sabe somar."""
        return [
            StockEntry(kind=StockEntryKind(row.kind), quantity=row.quantity)
            for row in self.stock_entries
        ]


class StockEntryRow(db.Model):
    """Lançamento de estoque. Append-only: nunca sofre UPDATE nem DELETE."""

    __tablename__ = "stock_entries"
    __table_args__ = (Index("ix_stock_variant_created", "variant_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    variant_id: Mapped[int] = mapped_column(ForeignKey("variants.id", ondelete="CASCADE"))
    kind: Mapped[StockEntryKind] = mapped_column(String(16))
    quantity: Mapped[int] = mapped_column(Integer)
    # Rastro: id do pedido, nota de recebimento, laudo de inventário.
    reference: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)

    variant: Mapped[Variant] = relationship(back_populates="stock_entries")


class Order(db.Model):
    """O pedido.

    `number` é o que o cliente vê e o que vai no suporte; `id` é chave
    interna. Separar os dois evita expor a cardinalidade da loja — pedido
    número 7 conta para o mundo quantos pedidos existiram.

    `idempotency_key` tem UNIQUE: é o que faz duplo clique em "finalizar" não
    virar dois pedidos. A garantia é do banco, não de um `if` no router —
    entre a checagem e o INSERT cabe outra requisição.
    """

    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_order_status_created", "status", "created_at"),
        # "Meus pedidos" é sempre do mais novo para o mais velho: o índice
        # composto responde filtro e ordem na mesma passada.
        Index("ix_order_user_created", "user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    status: Mapped[OrderStatus] = mapped_column(_enum(OrderStatus, 16), default=OrderStatus.PENDING)

    #: A conta que comprou. **Anulável, e vai continuar sendo**: comprar sem
    #: cadastro é o caminho mais usado de qualquer loja, e exigir conta para
    #: fechar pedido troca conversão por um campo de banco. O pedido de
    #: convidado guarda nome e e-mail nas colunas abaixo e não tem dono.
    #:
    #: `SET NULL` e não `CASCADE`: conta apagada não pode levar junto o
    #: histórico de venda, que é documento contábil e não é da conta.
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    payer_name: Mapped[str] = mapped_column(String(120))
    payer_email: Mapped[str] = mapped_column(String(160))
    zip_code: Mapped[str] = mapped_column(String(9), default="")

    #: Endereço de entrega.
    #:
    #: Até aqui a loja guardava só o CEP, com um comentário dizendo que
    #: endereço completo seria coleta gratuita. Deixou de ser: o comprovante
    #: informa onde a encomenda foi entregue, e um comprovante que não diz
    #: para onde a coisa foi não é comprovante.
    #:
    #: Continua sendo o mínimo. Não há CPF, telefone nem data de nascimento —
    #: nada que a entrega não exija de fato.
    street: Mapped[str] = mapped_column(String(160), default="")
    street_number: Mapped[str] = mapped_column(String(20), default="")
    complement: Mapped[str] = mapped_column(String(80), default="")
    district: Mapped[str] = mapped_column(String(80), default="")
    city: Mapped[str] = mapped_column(String(80), default="")
    state: Mapped[str] = mapped_column(String(2), default="")

    #: Quando o comprovante saiu. Nulo enquanto não saiu.
    #:
    #: É um carimbo e não um booleano porque "quando" responde perguntas que
    #: "se" não responde — e porque é ele que impede o segundo envio se o
    #: mesmo pagamento for aprovado de novo por reentrega.
    receipt_sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)

    subtotal_cents: Mapped[int] = mapped_column(Integer, default=0)
    shipping_cents: Mapped[int] = mapped_column(Integer, default=0)
    total_cents: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)
    #: Quando a reserva de estoque vence. Nulo depois que o pedido sai de
    #: PENDING: reserva morta não tem prazo.
    reserved_until: Mapped[datetime | None] = mapped_column(
        UtcDateTime(), nullable=True
    )

    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    payments: Mapped[list[PaymentRow]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="PaymentRow.id",
    )
    shipment: Mapped[Shipment | None] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        lazy="selectin",
        uselist=False,
    )

    @property
    def total(self) -> Money:
        return Money(self.total_cents)

    def to_domain_lines(self) -> list[LinhaDoPedido]:
        return [
            LinhaDoPedido(
                sku=row.sku,
                nome=row.name,
                medida=row.size,
                cor=row.color,
                preco_unitario_cents=row.unit_price_cents,
                quantidade=row.quantity,
            )
            for row in self.items
        ]


class Shipment(db.Model):
    """A remessa: o trajeto de Zurique até a porta.

    Nasce quando o pedido é pago — não antes. Encomenda de pedido que nunca
    foi pago é rastreio de nada, e criar a linha no checkout só encheria a
    tabela de remessas natimortas.

    `order_id` é UNIQUE: um pedido, uma remessa. Entrega parcial em duas
    remessas é problema real de operação, e o dia em que existir vai exigir
    tirar este UNIQUE conscientemente — que é melhor do que descobrir que
    ele nunca esteve lá.

    O destino é **copiado** da cidade resolvida pelo CEP, não referenciado:
    a tabela de faixas muda com o tempo, e a remessa de ontem foi para onde
    foi.
    """

    __tablename__ = "shipments"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), unique=True, index=True
    )
    #: O código que o cliente informa no suporte. Não é o número do pedido.
    code: Mapped[str] = mapped_column(String(24), unique=True, index=True)

    zip_code: Mapped[str] = mapped_column(String(9))
    dest_name: Mapped[str] = mapped_column(String(80))
    dest_uf: Mapped[str] = mapped_column(String(2))
    dest_lat: Mapped[float] = mapped_column(Float)
    dest_lon: Mapped[float] = mapped_column(Float)

    #: Marco zero do trajeto: o instante do pagamento. Toda a posição da
    #: encomenda é derivada daqui — ver `app/domain/tracking.py`.
    started_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)

    order: Mapped[Order] = relationship(back_populates="shipment")

    @property
    def destino(self) -> Ponto:
        return Ponto(
            nome=self.dest_name, uf=self.dest_uf, lat=self.dest_lat, lon=self.dest_lon
        )


class OrderItem(db.Model):
    """A linha do pedido, com nome e preço **copiados** da variante.

    Não é desnormalização por preguiça: é congelamento. O catálogo muda de
    preço e de nome; o que foi comprado, não. Apontar para a variante faria a
    compra de ontem mudar junto com a promoção de amanhã.
    """

    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    #: Mantido para ligar o estoque. Anulável: variante descontinuada não
    #: pode apagar o histórico do pedido.
    variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("variants.id", ondelete="SET NULL"), nullable=True
    )

    sku: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(160))
    size: Mapped[str] = mapped_column(String(16), default="")
    color: Mapped[str] = mapped_column(String(40), default="")
    unit_price_cents: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)

    order: Mapped[Order] = relationship(back_populates="items")


class PaymentRow(db.Model):
    """A cobrança aberta no gateway.

    Um pedido pode ter várias: Pix que venceu e cartão depois é o caso comum.
    A que vale é a última aprovada; as outras ficam como histórico.
    """

    __tablename__ = "payments"
    __table_args__ = (Index("ix_payment_provider", "provider", "provider_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))

    provider: Mapped[str] = mapped_column(String(32))
    provider_id: Mapped[str] = mapped_column(String(80), index=True)
    method: Mapped[PaymentMethod] = mapped_column(_enum(PaymentMethod, 10))
    status: Mapped[PaymentStatus] = mapped_column(
        _enum(PaymentStatus, 12), default=PaymentStatus.PENDING
    )
    amount_cents: Mapped[int] = mapped_column(Integer)
    message: Mapped[str] = mapped_column(String(160), default="")
    #: Pix: o copia-e-cola. Não é segredo — é o que o cliente cola no banco.
    qr_payload: Mapped[str] = mapped_column(Text, default="")
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)

    order: Mapped[Order] = relationship(back_populates="payments")


class ProcessedEvent(db.Model):
    """Evento de webhook já processado.

    A tabela inteira existe por causa de uma linha: o UNIQUE em `event_id`.
    Todo PSP reentrega evento quando não recebe 2xx a tempo, e sem esta trava
    a reentrega aplicaria o pagamento duas vezes. Um `if já_processei` em
    Python não resolve: entre o SELECT e o INSERT cabe a segunda entrega.
    """

    __tablename__ = "processed_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    provider: Mapped[str] = mapped_column(String(32))
    provider_id: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(12))
    processed_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)


class ProductImageRow(db.Model):
    """Foto do produto.

    `kind` é o que separa a capa da galeria: a vitrine só quer FLAT, a página do
    produto quer tudo. Ver `app/domain/media.py` para a regra.
    """

    __tablename__ = "product_images"
    __table_args__ = (Index("ix_image_product_pos", "product_id", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    # URL completa, não id de provedor: o catálogo já mistura dois bancos de
    # imagem CC0, e trocar por CDN próprio não pode exigir migração de dados
    # nem mudança de código.
    url: Mapped[str] = mapped_column(String(500))
    alt: Mapped[str] = mapped_column(String(200), default="")
    kind: Mapped[ImageKind] = mapped_column(String(10), default=ImageKind.FLAT)
    position: Mapped[int] = mapped_column(Integer, default=0)

    product: Mapped[Product] = relationship(back_populates="images")


class User(db.Model):
    """A conta.

    Guarda o mínimo que a loja precisa para saber com quem fala: nome,
    e-mail e hash de senha. Não há CPF, telefone nem data de nascimento pelo
    mesmo motivo do endereço do pedido — dado que não é usado é dado que
    vaza.

    **A senha em claro não aparece em lugar nenhum**: nem em coluna, nem em
    log, nem em schema de saída. O que existe é `password_hash`, e o nome da
    coluna diz o que ela é para que ninguém a trate como outra coisa.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: Já chega normalizado (minúsculo, sem espaço) — ver
    #: `normalizar_email`. O UNIQUE só vale como identidade porque a
    #: normalização acontece antes; deixar a caixa para o banco resolver
    #: depende de collation, que difere entre SQLite e Postgres.
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(_enum(Role, 16), default=Role.CLIENTE)
    #: Conta desligada continua existindo. Apagar levaria junto o vínculo com
    #: pedidos que precisam continuar explicáveis; e reativar é um UPDATE,
    #: enquanto ressuscitar é impossível.
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)
    #: Último login bem-sucedido. Nulo em conta que nunca entrou.
    last_login_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)

    refresh_tokens: Mapped[list[RefreshTokenRow]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class RefreshTokenRow(db.Model):
    """Um refresh token emitido, e o que aconteceu com ele.

    O token em si **não** é guardado — só o `jti`. Guardar o token seria
    guardar uma credencial válida em texto no banco sem ganho nenhum: a
    assinatura já prova que o conteúdo é nosso, e o que a tabela precisa
    responder é "este identificador ainda vale?".

    `family` amarra a corrente de renovações de um mesmo login. Cada refresh
    aposenta o token usado e emite outro na mesma família; se um token já
    aposentado voltar a aparecer, a família inteira cai. Ver
    `app/services/identity.py`, que é onde a regra mora.
    """

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        # A revogação em cascata varre por família, e o login por usuário.
        Index("ix_refresh_family", "family"),
        Index("ix_refresh_user_revoked", "user_id", "revoked_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    jti: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    family: Mapped[str] = mapped_column(String(32))

    issued_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime())
    #: Quando o token saiu de circulação. Nulo enquanto vale.
    #:
    #: Carimbo e não booleano pela mesma razão do `receipt_sent_at`: "quando"
    #: responde pergunta de investigação que "se" não responde — e aqui a
    #: pergunta é literalmente sobre um roubo de token.
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    #: O `jti` que tomou o lugar deste. Vazio quando a saída foi logout ou
    #: revogação em cascata, e não rotação.
    replaced_by: Mapped[str] = mapped_column(String(32), default="")

    user: Mapped[User] = relationship(back_populates="refresh_tokens")


class AddressRow(db.Model):
    """Endereço salvo na conta ("Meus endereços").

    Não substitui o endereço gravado no pedido: o pedido copia os campos no
    momento da compra, porque editar o endereço da conta amanhã não pode
    mudar para onde foi uma entrega de ontem.

    Toda consulta a esta tabela filtra por `user_id` — é o exemplo do
    trabalho de "cada usuário só mexe nos próprios dados".
    """

    __tablename__ = "addresses"
    __table_args__ = (Index("ix_address_user", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    #: Rótulo livre ("Casa", "Trabalho") para a pessoa reconhecer na lista.
    label: Mapped[str] = mapped_column(String(40), default="")
    recipient: Mapped[str] = mapped_column(String(120))
    zip_code: Mapped[str] = mapped_column(String(9))
    street: Mapped[str] = mapped_column(String(160))
    street_number: Mapped[str] = mapped_column(String(20))
    complement: Mapped[str] = mapped_column(String(80), default="")
    district: Mapped[str] = mapped_column(String(80))
    city: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(2))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)


class FavoriteRow(db.Model):
    """Produto favoritado por uma conta. Um par (conta, produto) só."""

    __tablename__ = "favorites"
    __table_args__ = (UniqueConstraint("user_id", "product_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), default=_utcnow)

    product: Mapped[Product] = relationship(lazy="joined")
