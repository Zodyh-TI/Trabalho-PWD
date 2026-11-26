from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import SessionDep
from app.api.schemas import FamilyOut, FamilyRef, ModalityListItem, ModalityOut
from app.api.serializers import list_item
from app.domain.catalog import ProductKind
from app.infra.models import Family, Modality, Product

router = APIRouter(prefix="/api", tags=["modalidades"])


def _ref(familia: Family | None) -> FamilyRef | None:
    if familia is None:
        return None
    return FamilyRef(slug=familia.slug, name=familia.name, accent=familia.accent)


def _cartao(m: Modality) -> ModalityListItem:
    """Monta o cartão da modalidade. Serve a lista e a família — a contagem de
    itens e o preço mínimo são a mesma conta nos dois lugares."""
    cartoes = [list_item(p) for p in m.products if p.active]
    vendaveis = [c.price_from for c in cartoes if c.in_stock]
    return ModalityListItem(
        slug=m.slug,
        name=m.name,
        tagline=m.tagline,
        terrain=m.terrain,
        accent=m.accent,
        family=_ref(m.family),
        hero_url=m.hero_url,
        hero_alt=m.hero_alt,
        total_itens=len(cartoes),
        # Nulo, e não zero, quando a modalidade inteira esgotou: zero seria
        # lido como "de graça" na primeira formatação de moeda.
        price_from=min(vendaveis) if vendaveis else None,
    )


@router.get("/families", response_model=list[FamilyOut], summary="Lista as famílias (abas)")
async def list_families(session: SessionDep) -> list[FamilyOut]:
    result = await session.execute(
        select(Family).where(Family.active.is_(True)).order_by(Family.position, Family.id)
    )
    familias = result.scalars().unique().all()

    saida: list[FamilyOut] = []
    for f in familias:
        cartoes = [_cartao(m) for m in f.modalities if m.active]
        saida.append(
            FamilyOut(
                slug=f.slug,
                name=f.name,
                tagline=f.tagline,
                summary=f.summary,
                accent=f.accent,
                image_url=f.image_url,
                banner_url=f.banner_url,
                total_modalidades=len(cartoes),
                total_itens=sum(c.total_itens for c in cartoes),
                modalidades=cartoes,
            )
        )
    return saida


@router.get("/modalities", response_model=list[ModalityListItem], summary="Lista as modalidades")
async def list_modalities(
    session: SessionDep,
    family: str | None = Query(default=None, description="Filtra pelo slug da família"),
) -> list[ModalityListItem]:
    consulta = select(Modality).where(Modality.active.is_(True))
    if family is not None:
        # Join explícito em vez de filtrar em Python: a aba de luxo não pode
        # custar carregar o catálogo inteiro para descartar oitenta por cento.
        consulta = consulta.join(Modality.family).where(Family.slug == family)
    consulta = consulta.order_by(Modality.position, Modality.id)

    result = await session.execute(consulta)
    return [_cartao(m) for m in result.scalars().unique().all()]


@router.get("/modalities/{slug}", response_model=ModalityOut, summary="Detalhe da modalidade")
async def get_modality(slug: str, session: SessionDep) -> ModalityOut:
    result = await session.execute(
        select(Modality).where(Modality.slug == slug, Modality.active.is_(True))
    )
    modalidade = result.scalars().unique().one_or_none()
    if modalidade is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Modalidade não encontrada")

    ativos = [p for p in modalidade.products if p.active]
    # `ProductKind(...)` não é decorativo: a coluna é `String`, então o driver
    # devolve `str` puro na leitura. Sem reconstruir o enum aqui, qualquer
    # comparação por identidade falha em silêncio e as duas listas saem vazias
    # — a mesma armadilha documentada em `Product.to_domain_photos`.

    def e_equipamento(produto: Product) -> bool:
        return ProductKind(produto.kind) is ProductKind.EQUIPAMENTO

    return ModalityOut(
        slug=modalidade.slug,
        name=modalidade.name,
        tagline=modalidade.tagline,
        summary=modalidade.summary,
        terrain=modalidade.terrain,
        accent=modalidade.accent,
        family=_ref(modalidade.family),
        hero_url=modalidade.hero_url,
        hero_alt=modalidade.hero_alt,
        equipamentos=[list_item(p) for p in ativos if e_equipamento(p)],
        vestuario=[list_item(p) for p in ativos if not e_equipamento(p)],
    )
