"""Conversão de ORM para schema, compartilhada entre os routers.

Nasceu quando o catálogo ganhou o router de modalidades: a vitrine e a página
da modalidade mostram o mesmo cartão de produto, com a mesma regra de capa e o
mesmo "a partir de". Duplicar isso nos dois lugares é garantir que um dia eles
divirjam — e o jeito que divergem é o pior possível, com a mesma peça
aparecendo por preços diferentes em duas telas.
"""

from __future__ import annotations

import json
import logging

from app.api.schemas import FamilyRef, ImageOut, ModalityRef, ProductListItem, VariantOut
from app.domain.media import ImageKind, pick_cover
from app.domain.stock import LedgerInconsistencyError, StockBalance, compute_balance
from app.infra.models import Product

logger = logging.getLogger(__name__)


def serialize_variants(product: Product) -> list[VariantOut]:
    out: list[VariantOut] = []
    for variant in product.variants:
        if not variant.active:
            continue
        try:
            balance = compute_balance(variant.to_domain_entries())
        except LedgerInconsistencyError:
            # O domínio é rígido de propósito; a política de degradação é daqui.
            # Uma variante com ledger corrompido vira "esgotada" em vez de
            # derrubar o catálogo inteiro — e o log dispara o alarme para o time.
            logger.exception("ledger inconsistente no SKU %s", variant.sku)
            balance = StockBalance(on_hand=0, reserved=0)
        out.append(
            VariantOut(
                sku=variant.sku,
                size=variant.size,
                color=variant.color,
                price=variant.price.as_decimal,
                available=balance.available,
                in_stock=balance.in_stock,
            )
        )
    return out


def cover(product: Product) -> ImageOut | None:
    foto = pick_cover(product.to_domain_photos())
    return None if foto is None else ImageOut(url=foto.url, alt=foto.alt, kind=foto.kind)


def hover(product: Product) -> ImageOut | None:
    """A primeira foto em uso — a que aparece quando o cursor passa no cartão."""
    for foto in sorted(product.to_domain_photos(), key=lambda f: f.position):
        if foto.kind is ImageKind.ACTION:
            return ImageOut(url=foto.url, alt=foto.alt, kind=foto.kind)
    return None


def modality_ref(product: Product) -> ModalityRef | None:
    m = product.modality
    return None if m is None else ModalityRef(slug=m.slug, name=m.name, accent=m.accent)


def family_ref(product: Product) -> FamilyRef | None:
    f = product.modality.family if product.modality else None
    return None if f is None else FamilyRef(slug=f.slug, name=f.name, accent=f.accent)


def specs(product: Product) -> list[list[str]]:
    try:
        dados = json.loads(product.specs_json or "[]")
    except ValueError:
        return []
    return [[str(a), str(b)] for a, b in dados]


def list_item(product: Product) -> ProductListItem:
    """O cartão de produto como a vitrine e a página da modalidade mostram."""
    variants = serialize_variants(product)
    vendaveis = [v for v in variants if v.in_stock]
    # "A partir de" só considera o que dá para comprar de verdade.
    # `preco_vigente` e não `base_price`: com promoção posta e nada em
    # estoque, o "a partir de" mostraria o preço cheio de um produto que
    # está em promoção.
    price_from = min((v.price for v in vendaveis), default=product.preco_vigente.as_decimal)
    # dict.fromkeys preserva a ordem de cadastro e remove repetição — a cor
    # aparece uma vez só, na ordem em que o catálogo a declarou.
    cores = list(dict.fromkeys(v.color for v in product.variants if v.active))
    return ProductListItem(
        slug=product.slug,
        name=product.name,
        kind=product.kind,
        material=product.material,
        limited_edition=product.limited_edition,
        family=family_ref(product),
        modality=modality_ref(product),
        created_at=product.created_at,
        price_from=price_from,
        in_stock=bool(vendaveis),
        colors=cores,
        cover=cover(product),
        hover=hover(product),
    )
