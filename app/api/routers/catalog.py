from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import SessionDep
from app.api.schemas import ImageOut, ModalityRef, ProductListItem, ProductOut
from app.api.serializers import list_item, serialize_variants
from app.domain.media import gallery_order
from app.infra.models import Product

router = APIRouter(prefix="/api/products", tags=["catálogo"])


#: Teto de slugs numa consulta só.
#:
#: A lista de favoritos mora no navegador e chega pela URL: sem teto, um
#: `localStorage` adulterado vira um `IN (...)` de mil itens e uma URL que o
#: servidor recusa por tamanho. Cem favoritos é muito mais do que qualquer
#: pessoa tem, e o front corta antes de pedir.
MAX_SLUGS = 100


@router.get("", response_model=list[ProductListItem], summary="Lista a vitrine")
async def list_products(
    session: SessionDep,
    slug: Annotated[
        list[str] | None,
        Query(description="Filtra por slug. Repetível: ?slug=a&slug=b"),
    ] = None,
) -> list[ProductListItem]:
    """A vitrine inteira, ou só os slugs pedidos.

    O filtro existe para a página de favoritos: ela guarda slugs no navegador
    e precisa dos produtos correspondentes. Sem ele, mostrar três favoritos
    custaria baixar o catálogo inteiro — hoje 214 produtos — para descartar
    211.

    **A ordem da resposta é a do catálogo, não a dos slugs pedidos.** Quem
    sabe em que ordem os favoritos foram marcados é o navegador, e ele
    reordena. Fingir aqui uma ordem que o servidor não conhece seria inventar.

    Slug que não volta é produto que saiu do catálogo ou foi desativado. Isso
    não é erro: é informação, e a tela de favoritos a usa para dizer que o
    item saiu em vez de simplesmente sumir com ele.
    """
    consulta = select(Product).where(Product.active.is_(True))

    if slug is not None:
        # Lista vazia é diferente de ausente: `?slug=` sem valor nenhum quer
        # dizer "nenhum favorito", e a resposta certa é vazia — não o
        # catálogo inteiro.
        consulta = consulta.where(Product.slug.in_(slug[:MAX_SLUGS]))

    result = await session.execute(consulta.order_by(Product.position, Product.id))
    products = result.scalars().unique().all()
    return [list_item(product) for product in products]


@router.get("/{slug}", response_model=ProductOut, summary="Detalhe do produto")
async def get_product(slug: str, session: SessionDep) -> ProductOut:
    result = await session.execute(
        select(Product).where(Product.slug == slug, Product.active.is_(True))
    )
    product = result.scalars().unique().one_or_none()
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Produto não encontrado")

    variants = serialize_variants(product)
    vendaveis = [v for v in variants if v.in_stock]
    modalidade = product.modality
    return ProductOut(
        slug=product.slug,
        name=product.name,
        description=product.description,
        kind=product.kind,
        price_from=min((v.price for v in vendaveis), default=product.base_price.as_decimal),
        modality=(
            None
            if modalidade is None
            else ModalityRef(
                slug=modalidade.slug, name=modalidade.name, accent=modalidade.accent
            )
        ),
        # A PDP lista tudo, inclusive esgotado: "Grafite / 172" riscado converte
        # mais que simplesmente sumir com a opção.
        variants=variants,
        images=[
            ImageOut(url=f.url, alt=f.alt, kind=f.kind)
            for f in gallery_order(product.to_domain_photos())
        ],
    )
