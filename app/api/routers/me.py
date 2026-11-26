"""Dados da própria conta: endereços e favoritos.

    GET    /api/me/addresses          meus endereços
    POST   /api/me/addresses          cadastra
    PUT    /api/me/addresses/{id}     edita
    DELETE /api/me/addresses/{id}     apaga
    GET    /api/me/favorites          meus favoritos (produtos)
    POST   /api/me/favorites          favorita {slug}
    DELETE /api/me/favorites/{slug}   desfavorita
    GET    /api/me/clube              DROP Clube: pontos, nível e conquistas

O router inteiro exige login (dependência no `APIRouter`), e **toda**
consulta filtra por `user_id == usuario.id`. O id que vem da URL nunca é
usado sozinho: `_endereco_meu` busca pelo par (id, dono), então o endereço de
outra pessoa simplesmente não é encontrado — 404, e não 403, para não
confirmar que aquele id existe.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep, UsuarioDep, usuario_atual
from app.api.schemas import (
    ClubeOut,
    ConquistaOut,
    EnderecoSalvoIn,
    EnderecoSalvoOut,
    FavoritoIn,
    LancamentoOut,
    NivelOut,
    ProductListItem,
)
from app.api.serializers import list_item
from app.domain.address import UFS
from app.domain.fidelidade import NIVEIS, Nivel
from app.domain.money import Money
from app.infra.brasilapi import CepError, normalizar
from app.infra.models import AddressRow, FavoriteRow, Product, User
from app.services.fidelidade import placar_da_conta

router = APIRouter(
    prefix="/api/me",
    tags=["minha conta"],
    dependencies=[Depends(usuario_atual)],
)

MAX_ENDERECOS = 20


# ---------------------------------------------------------------- endereços


def _saida(e: AddressRow) -> EnderecoSalvoOut:
    return EnderecoSalvoOut(
        id=e.id,
        rotulo=e.label,
        destinatario=e.recipient,
        cep=e.zip_code,
        logradouro=e.street,
        numero=e.street_number,
        complemento=e.complement,
        bairro=e.district,
        cidade=e.city,
        uf=e.state,
        padrao=e.is_default,
        criado_em=e.created_at,
    )


def _validar(corpo: EnderecoSalvoIn) -> tuple[str, str]:
    try:
        digitos = normalizar(corpo.cep)
    except CepError as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=erro.mensagem) from erro
    uf = corpo.uf.strip().upper()
    if uf not in UFS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"UF desconhecida: {uf}")
    return f"{digitos[:5]}-{digitos[5:]}", uf


async def _endereco_meu(session: AsyncSession, endereco_id: int, usuario: User) -> AddressRow:
    """O endereço pelo par (id, dono). De outra pessoa = não existe = 404."""
    achado = await session.scalar(
        select(AddressRow).where(
            AddressRow.id == endereco_id,
            AddressRow.user_id == usuario.id,
        )
    )
    if achado is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Endereço não encontrado")
    return achado


async def _so_um_padrao(session: AsyncSession, usuario: User, manter: AddressRow) -> None:
    await session.execute(
        update(AddressRow)
        .where(AddressRow.user_id == usuario.id, AddressRow.id != manter.id)
        .values(is_default=False)
    )


def _aplicar(e: AddressRow, corpo: EnderecoSalvoIn, cep: str, uf: str) -> None:
    e.label = corpo.rotulo.strip()
    e.recipient = corpo.destinatario.strip()
    e.zip_code = cep
    e.street = corpo.logradouro.strip()
    e.street_number = corpo.numero.strip()
    e.complement = corpo.complemento.strip()
    e.district = corpo.bairro.strip()
    e.city = corpo.cidade.strip()
    e.state = uf
    e.is_default = corpo.padrao


@router.get("/addresses", response_model=list[EnderecoSalvoOut], summary="Meus endereços")
async def listar_enderecos(usuario: UsuarioDep, session: SessionDep) -> list[EnderecoSalvoOut]:
    linhas = await session.scalars(
        select(AddressRow)
        .where(AddressRow.user_id == usuario.id)
        .order_by(AddressRow.is_default.desc(), AddressRow.id)
    )
    return [_saida(e) for e in linhas]


@router.post(
    "/addresses",
    response_model=EnderecoSalvoOut,
    status_code=status.HTTP_201_CREATED,
    summary="Cadastra endereço",
)
async def criar_endereco(
    corpo: EnderecoSalvoIn, usuario: UsuarioDep, session: SessionDep
) -> EnderecoSalvoOut:
    cep, uf = _validar(corpo)
    quantos = await session.scalar(
        select(func.count(AddressRow.id)).where(AddressRow.user_id == usuario.id)
    ) or 0
    if quantos >= MAX_ENDERECOS:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Limite de endereços atingido")

    # O dono vem do token, nunca do corpo: não há campo `user_id` no schema
    # de entrada justamente para que ninguém cadastre endereço em nome de outro.
    endereco = AddressRow(user_id=usuario.id)
    _aplicar(endereco, corpo, cep, uf)
    if quantos == 0:
        endereco.is_default = True  # o primeiro é o padrão
    session.add(endereco)
    await session.flush()
    if endereco.is_default:
        await _so_um_padrao(session, usuario, endereco)
    await session.commit()
    await session.refresh(endereco)
    return _saida(endereco)


@router.put("/addresses/{endereco_id}", response_model=EnderecoSalvoOut, summary="Edita")
async def editar_endereco(
    endereco_id: int, corpo: EnderecoSalvoIn, usuario: UsuarioDep, session: SessionDep
) -> EnderecoSalvoOut:
    endereco = await _endereco_meu(session, endereco_id, usuario)
    cep, uf = _validar(corpo)
    _aplicar(endereco, corpo, cep, uf)
    if endereco.is_default:
        await _so_um_padrao(session, usuario, endereco)
    await session.commit()
    await session.refresh(endereco)
    return _saida(endereco)


@router.delete(
    "/addresses/{endereco_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Apaga"
)
async def apagar_endereco(endereco_id: int, usuario: UsuarioDep, session: SessionDep) -> Response:
    endereco = await _endereco_meu(session, endereco_id, usuario)
    await session.delete(endereco)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- favoritos


@router.get("/favorites", response_model=list[ProductListItem], summary="Meus favoritos")
async def listar_favoritos(usuario: UsuarioDep, session: SessionDep) -> list[ProductListItem]:
    produtos = await session.scalars(
        select(Product)
        .join(FavoriteRow, FavoriteRow.product_id == Product.id)
        .where(FavoriteRow.user_id == usuario.id, Product.active.is_(True))
        .order_by(FavoriteRow.created_at.desc())
    )
    return [list_item(p) for p in produtos.unique()]


@router.post("/favorites", status_code=status.HTTP_204_NO_CONTENT, summary="Favorita")
async def favoritar(corpo: FavoritoIn, usuario: UsuarioDep, session: SessionDep) -> Response:
    produto_id = await session.scalar(
        select(Product.id).where(Product.slug == corpo.slug, Product.active.is_(True))
    )
    if produto_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Produto não encontrado")
    ja = await session.scalar(
        select(FavoriteRow.id).where(
            FavoriteRow.user_id == usuario.id, FavoriteRow.product_id == produto_id
        )
    )
    if ja is None:  # idempotente: favoritar duas vezes não é erro
        session.add(FavoriteRow(user_id=usuario.id, product_id=produto_id))
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/favorites/{slug}", status_code=status.HTTP_204_NO_CONTENT, summary="Desfavorita")
async def desfavoritar(slug: str, usuario: UsuarioDep, session: SessionDep) -> Response:
    favorito = await session.scalar(
        select(FavoriteRow)
        .join(Product, Product.id == FavoriteRow.product_id)
        .where(FavoriteRow.user_id == usuario.id, Product.slug == slug)
    )
    if favorito is not None:
        await session.delete(favorito)
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------- DROP Clube


def _nivel(n: Nivel) -> NivelOut:
    return NivelOut(slug=n.slug, nome=n.nome, minimo=n.minimo, beneficio=n.beneficio)


@router.get("/clube", response_model=ClubeOut, summary="Pontos, nível e conquistas")
async def meu_clube(usuario: UsuarioDep, session: SessionDep) -> ClubeOut:
    """Gamificação da conta. Calculada a partir dos pedidos pagos **desta** conta."""
    placar, extrato = await placar_da_conta(session, usuario.id)
    return ClubeOut(
        pontos=placar.pontos,
        pontos_compras=placar.pontos_compras,
        pontos_bonus=placar.pontos_bonus,
        nivel=_nivel(placar.nivel),
        proximo=_nivel(placar.proximo) if placar.proximo else None,
        progresso=placar.progresso,
        faltam=placar.faltam,
        niveis=[_nivel(n) for n in NIVEIS],
        conquistas=[
            ConquistaOut(slug=c.slug, nome=c.nome, descricao=c.descricao, bonus=c.bonus, obtida=ok)
            for c, ok in placar.conquistas
        ],
        extrato=[
            LancamentoOut(
                pedido=lanc.numero, data=lanc.data,
                total=Money(lanc.total_cents).as_decimal, pontos=lanc.pontos,
            )
            for lanc in extrato
        ],
    )
