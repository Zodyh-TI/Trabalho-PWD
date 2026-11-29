from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, EmailStr, Field

from app.domain.catalog import ProductKind
from app.domain.identity import SENHA_MAXIMA, SENHA_MINIMA, Role
from app.domain.media import ImageKind
from app.domain.orders import OrderStatus
from app.domain.payments import PaymentMethod, PaymentStatus
from app.domain.tracking import Etapa, Trecho


class ImageOut(BaseModel):
    url: str
    alt: str
    kind: ImageKind = Field(
        description="flat = só o equipamento · action = em uso · detail = acabamento"
    )


class VariantOut(BaseModel):
    sku: str
    size: str = Field(description="Medida: comprimento em cm, área em m², litragem ou grade")
    color: str
    price: Decimal = Field(description="Preço em reais")
    available: int = Field(description="Disponível = em estoque - reservado")
    in_stock: bool


class ModalityRef(BaseModel):
    """A modalidade vista de dentro do produto, o suficiente para voltar."""

    slug: str
    name: str
    accent: str


class ProductOut(BaseModel):
    slug: str
    name: str
    description: str
    kind: ProductKind = Field(description="equipamento ou vestuario")
    material: str = ""
    limited_edition: bool = False
    specs: list[list[str]] = Field(default_factory=list, description='[["Peso", "2,9 kg"], ...]')
    price_from: Decimal = Field(description="Menor preço entre as variantes disponíveis")
    modality: ModalityRef | None = None
    family: FamilyRef | None = None
    variants: list[VariantOut]
    images: list[ImageOut] = Field(description="Capa primeiro, depois em uso e detalhes")


class ProductListItem(BaseModel):
    slug: str
    name: str
    kind: ProductKind
    material: str = ""
    limited_edition: bool = False
    family: FamilyRef | None = None
    modality: ModalityRef | None = None
    created_at: datetime | None = None
    price_from: Decimal
    in_stock: bool
    colors: list[str] = Field(
        default_factory=list,
        description="Cores distintas em grade, na ordem de cadastro",
    )
    cover: ImageOut | None = Field(
        default=None,
        description=(
            "O equipamento sozinho. A vitrine não mostra foto de ação. "
            "Nulo quando ainda não há foto de catálogo — a loja desenha uma "
            "ficha no lugar, em vez de exibir uma imagem aproximada."
        ),
    )
    hover: ImageOut | None = Field(
        default=None, description="Foto em uso, mostrada quando o cursor passa no cartão"
    )


class FamilyRef(BaseModel):
    """A família vista de fora: o suficiente para uma aba e um filtro."""

    slug: str
    name: str
    accent: str


class ModalityListItem(BaseModel):
    """A modalidade na home: um cartão que leva para a página do esporte."""

    slug: str
    name: str
    tagline: str
    terrain: str
    accent: str = Field(description="Cor da modalidade, em hexadecimal")
    family: FamilyRef | None = None
    hero_url: str
    hero_alt: str
    total_itens: int = Field(description="Equipamento + vestuário ativos na modalidade")
    price_from: Decimal | None = Field(
        default=None, description="Menor preço vendável da modalidade; nulo se tudo esgotou"
    )


class FamilyOut(BaseModel):
    """A aba na home, com as modalidades que moram nela.

    Devolve as modalidades embutidas, e não só a contagem, porque a home
    desenha as abas e as grades numa tacada só — duas chamadas para montar
    uma seção é latência de graça.
    """

    slug: str
    name: str
    tagline: str
    summary: str
    accent: str
    image_url: str = ""
    banner_url: str = ""
    total_modalidades: int
    total_itens: int = Field(description="Equipamento + vestuário somados na família inteira")
    modalidades: list[ModalityListItem]


class ModalityOut(BaseModel):
    """A página da modalidade: as duas listas vêm separadas de propósito.

    Prancha e neoprene são decisões de compra diferentes, com grade de medida
    diferente. Misturar as duas numa grade só por preço é o que faz a loja
    parecer marketplace.
    """

    slug: str
    name: str
    tagline: str
    summary: str
    terrain: str
    accent: str
    family: FamilyRef | None = None
    hero_url: str
    hero_alt: str
    equipamentos: list[ProductListItem]
    vestuario: list[ProductListItem]


# ------------------------------------------------------------- checkout


class CheckoutItemIn(BaseModel):
    """O item como o navegador manda. Repare no que NÃO existe aqui: preço.

    O cliente escolhe o quê e quanto; o quanto custa é do servidor. Aceitar
    um campo de preço, mesmo que para ignorá-lo, convida alguém a confiar
    nele um dia."""

    sku: str = Field(min_length=1, max_length=64)
    quantidade: int = Field(ge=1, le=20)


class CheckoutIn(BaseModel):
    """O que o navegador manda para abrir um pedido.

    O endereço entrou junto com o comprovante por e-mail: um comprovante que
    não diz para onde a encomenda foi não serve de comprovante. Continua
    sendo só o que a entrega exige — sem CPF, sem telefone, sem data de
    nascimento.
    """

    nome: str = Field(min_length=2, max_length=120)
    email: EmailStr
    cep: str = Field(min_length=8, max_length=9)

    logradouro: str = Field(min_length=2, max_length=160)
    numero: str = Field(min_length=1, max_length=20)
    #: O único que pode chegar vazio: nem todo endereço tem complemento, e
    #: exigir preenchimento ensina a pessoa a escrever "-".
    complemento: str = Field(default="", max_length=80)
    bairro: str = Field(min_length=2, max_length=80)
    cidade: str = Field(min_length=2, max_length=80)
    #: Validado de verdade contra as 27 UFs em `Endereco`, não aqui: o schema
    #: barra o tamanho, o domínio barra o conteúdo.
    uf: str = Field(min_length=2, max_length=2)

    itens: list[CheckoutItemIn] = Field(min_length=1, max_length=40)


class PagamentoIn(BaseModel):
    metodo: PaymentMethod
    #: Só para cartão, e **nunca** um número de cartão: é um token de teste
    #: do sandbox (`tok_aprovado`, `tok_recusado`, `tok_sem_saldo`).
    card_token: str | None = Field(default=None, max_length=40)


class OrderItemOut(BaseModel):
    sku: str
    name: str
    size: str
    color: str
    unit_price: Decimal
    quantity: int
    total: Decimal


class PaymentOut(BaseModel):
    id: int
    method: PaymentMethod
    status: PaymentStatus
    message: str
    amount: Decimal
    #: Pix: o copia-e-cola para o cliente colar no banco.
    qr_payload: str | None = None
    expires_at: datetime | None = None


class EnderecoOut(BaseModel):
    """O endereço como a tela e o comprovante mostram.

    `linha_1` e `linha_2` vêm prontas do domínio em vez de cada tela remontar
    a partir dos campos: três remontagens independentes divergem na vírgula
    antes do número, e é o tipo de diferença que ninguém nota até um cliente
    notar.
    """

    logradouro: str
    numero: str
    complemento: str
    bairro: str
    cidade: str
    uf: str
    cep: str
    linha_1: str
    linha_2: str


class OrderOut(BaseModel):
    number: str
    status: OrderStatus
    payer_name: str
    payer_email: str
    zip_code: str
    #: Nulo nos pedidos anteriores à Fase 4.2, que foram feitos quando a loja
    #: ainda não pedia endereço. Inventar um para eles seria mentir.
    endereco: EnderecoOut | None = None
    #: Quando o comprovante saiu. A tela do pedido mostra isso.
    receipt_sent_at: datetime | None = None
    subtotal: Decimal
    shipping: Decimal
    total: Decimal
    created_at: datetime
    reserved_until: datetime | None = None
    items: list[OrderItemOut]
    payments: list[PaymentOut]
    #: Desistência (CDC art. 49): se o botão aparece e até quando vale.
    pode_desistir: bool = False
    desistir_ate: datetime | None = None


class DesistenciaOut(BaseModel):
    protocolo: str
    pedido: OrderOut


class WebhookIn(BaseModel):
    """O corpo que o PSP entrega. `event_id` é a chave de idempotência."""

    event_id: str = Field(min_length=1, max_length=120)
    provider_id: str = Field(min_length=1, max_length=80)
    status: PaymentStatus
    message: str = ""


class WebhookOut(BaseModel):
    aplicado: bool
    motivo: str
    order_number: str | None = None
    order_status: OrderStatus | None = None


# ---------------------------------------------------------- rastreamento


class PontoOut(BaseModel):
    """Um lugar do trajeto. A tela projeta lat/lon; o servidor não sabe
    nada de pixel."""

    nome: str
    uf: str
    lat: float
    lon: float


class ParadaOut(BaseModel):
    etapa: Etapa
    rotulo: str
    onde: str
    #: Duração da parada, em segundos. Vai para o cliente porque é o que
    #: permite a tela animar o avião quadro a quadro sem pedir a posição ao
    #: servidor a cada segundo — seriam duzentas requisições por entrega.
    duracao: int
    cumprida: bool
    atual: bool
    #: Hora em que a parada aconteceu. Nula enquanto não aconteceu.
    quando: datetime | None = None


class PosicaoOut(BaseModel):
    """Onde a encomenda está agora.

    Manda trecho e fração, **não** coordenada: quem desenha a curva é a
    tela, e o avião tem que ficar em cima da curva desenhada, não numa reta
    entre dois pontos que o traçado não segue.
    """

    etapa: Etapa
    trecho: Trecho | None = None
    fracao: float = Field(ge=0, le=1, description="Quanto do trecho atual já passou")
    entregue: bool


class TrackingOut(BaseModel):
    order_number: str
    code: str
    origem: PontoOut
    escala: PontoOut
    destino: PontoOut
    zip_code: str
    paradas: list[ParadaOut]
    posicao: PosicaoOut
    started_at: datetime
    #: Quando o trajeto inteiro termina, no relógio comprimido da demo.
    previsao: datetime
    #: O relógio do servidor no instante da resposta. A tela calcula o
    #: desvio contra o relógio dela e anima em cima do desvio corrigido:
    #: sem isso, um cliente com a hora errada vê o avião no lugar errado.
    agora: datetime


# --------------------------------------------------------------- identidade


class CadastroIn(BaseModel):
    """O formulário de conta nova.

    **Não há campo de papel.** Quem vira administrador é decidido por
    `scripts/criar_admin.py`, com acesso ao banco — se o papel entrasse aqui,
    virar administrador seria um campo a mais no `curl` de qualquer um. O
    schema que não tem o campo é uma garantia melhor que o `if` que o ignora.
    """

    nome: str = Field(min_length=2, max_length=120)
    email: EmailStr
    #: O mínimo é conferido de novo no domínio (`validar_senha`). A
    #: duplicação é intencional: aqui é para a mensagem chegar cedo e boa ao
    #: formulário, lá é para a regra valer mesmo quando quem chama não é a
    #: API — um script de carga, por exemplo.
    senha: str = Field(min_length=SENHA_MINIMA, max_length=SENHA_MAXIMA)


class LoginIn(BaseModel):
    """O formulário de entrada.

    Sem `min_length` na senha, e é de propósito: recusar a senha curta *antes*
    de conferir conta quantos caracteres a regra exige e, pior, responde
    diferente de uma senha errada de tamanho certo. Login responde uma coisa
    só para tudo que não é a senha exata.
    """

    email: EmailStr
    senha: str = Field(max_length=SENHA_MAXIMA)


class UsuarioOut(BaseModel):
    """A conta como o dono dela a vê.

    Sem `id`: o cliente não precisa dele para nada, e expor a chave sequencial
    conta ao mundo quantas contas a loja tem — a mesma razão de `Order.number`
    existir separado de `Order.id`.
    """

    nome: str
    email: EmailStr
    papel: Role
    criado_em: datetime


class SessaoOut(BaseModel):
    """O que o login devolve.

    O **refresh não está aqui**: ele sai em cookie `HttpOnly`, que o
    JavaScript não lê. É a diferença que importa quando a loja tiver um XSS —
    e toda loja tem um dia: o script injetado leva o access de quinze minutos,
    não a chave de trinta dias.

    O access, ao contrário, vem no corpo justamente para **não** virar cookie:
    cookie viaja sozinho em toda requisição, e é isso que dá origem a CSRF. O
    front guarda em memória e manda no `Authorization`.
    """

    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Vida do access token, em segundos")
    usuario: UsuarioOut


class PedidoResumoOut(BaseModel):
    """O pedido na lista — sem itens, sem pagamentos, sem endereço.

    "Meus pedidos" é uma tela de navegação: quem quer o detalhe clica e
    recebe o `OrderOut` inteiro. Mandar tudo na lista seria carregar o
    histórico completo de alguém para desenhar cinco linhas.
    """

    number: str
    status: OrderStatus
    total: Decimal
    created_at: datetime
    itens: int = Field(description="Quantas linhas o pedido tem")


class PedidoAdminOut(PedidoResumoOut):
    """O mesmo resumo, mais quem comprou. Só a administração vê."""

    payer_name: str
    payer_email: EmailStr
    #: Vazio no pedido de convidado — que é a maioria, e continua sendo um
    #: caminho de primeira classe.
    conta: EmailStr | None = None


# ------------------------------------------------------- API externa: CEP


class CepOut(BaseModel):
    cep: str = Field(description="CEP formatado, 00000-000")
    logradouro: str
    bairro: str
    cidade: str
    uf: str


# --------------------------------------------------------- meus endereços


class EnderecoSalvoIn(BaseModel):
    rotulo: str = Field(default="", max_length=40, description="Ex.: Casa, Trabalho")
    destinatario: str = Field(min_length=2, max_length=120)
    cep: str = Field(min_length=8, max_length=9)
    logradouro: str = Field(min_length=1, max_length=160)
    numero: str = Field(min_length=1, max_length=20)
    complemento: str = Field(default="", max_length=80)
    bairro: str = Field(min_length=1, max_length=80)
    cidade: str = Field(min_length=1, max_length=80)
    uf: str = Field(min_length=2, max_length=2)
    padrao: bool = False


class EnderecoSalvoOut(EnderecoSalvoIn):
    id: int
    criado_em: datetime


# --------------------------------------------------------------- favoritos


class ExclusaoDeContaIn(BaseModel):
    """Excluir a conta pede a senha de novo: um token roubado não basta."""

    senha: str = Field(min_length=1, max_length=SENHA_MAXIMA)


class FavoritoIn(BaseModel):
    slug: str = Field(min_length=1, max_length=120)


# ------------------------------------------------------------- DROP Clube


class NivelOut(BaseModel):
    slug: str
    nome: str
    minimo: int
    beneficio: str


class ConquistaOut(BaseModel):
    slug: str
    nome: str
    descricao: str
    bonus: int
    obtida: bool


class LancamentoOut(BaseModel):
    pedido: str
    data: datetime
    total: Decimal
    pontos: int


class ClubeOut(BaseModel):
    """Gamificação: pontos por compra, nível de cliente e conquistas."""

    pontos: int
    pontos_compras: int
    pontos_bonus: int
    nivel: NivelOut
    proximo: NivelOut | None
    progresso: float = Field(description="0 a 1, até o próximo nível")
    faltam: int
    niveis: list[NivelOut]
    conquistas: list[ConquistaOut]
    extrato: list[LancamentoOut]
