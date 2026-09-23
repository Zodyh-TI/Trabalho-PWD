"""Fotos do produto.

A regra comercial aqui é uma só, e é o motivo deste módulo existir: **a vitrine
mostra o equipamento, não a montanha**. Foto de paisagem vende clima; foto do
equipamento sozinho vende o equipamento. Quem está varrendo um grid quer
comparar produtos, e nesse momento o cenário, a neve e a luz da locação
atrapalham a leitura.

A foto em ação não some — ela vive na galeria da página do produto, onde o
cliente já escolheu o equipamento e agora quer saber como ele se comporta na
descida.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum


class ImageKind(StrEnum):
    FLAT = "flat"      # o equipamento sozinho: no chão, na parede, em fundo liso
    ACTION = "action"  # o equipamento em uso, na montanha ou no rio
    DETAIL = "detail"  # zoom em fixação, costura, trava, acabamento


# Ordem de leitura da galeria. Depois da capa vem o resto das fotos de produto,
# depois o equipamento em uso, e por último o acabamento — que só interessa a
# quem já se convenceu e foi procurar defeito.
_ORDEM_GALERIA = {ImageKind.FLAT: 0, ImageKind.ACTION: 1, ImageKind.DETAIL: 2}


@dataclass(frozen=True, slots=True)
class ProductPhoto:
    url: str
    alt: str
    kind: ImageKind
    position: int = 0


def pick_cover(photos: Iterable[ProductPhoto]) -> ProductPhoto | None:
    """A foto que representa o produto na vitrine.

    Primeira `FLAT` por posição. Se o produto só tiver foto em ação, usa a
    primeira que houver — mostrar algo é melhor que mostrar um buraco, e a
    ausência de `FLAT` é problema de cadastro, não de exibição.
    """
    fotos = sorted(photos, key=lambda p: p.position)
    if not fotos:
        return None
    return next((p for p in fotos if p.kind is ImageKind.FLAT), fotos[0])


def gallery_order(photos: Iterable[ProductPhoto]) -> list[ProductPhoto]:
    """Galeria da página do produto: a capa primeiro, o resto na ordem de leitura."""
    fotos = list(photos)
    capa = pick_cover(fotos)
    if capa is None:
        return []

    resto = sorted(
        (p for p in fotos if p is not capa),
        key=lambda p: (_ORDEM_GALERIA[p.kind], p.position),
    )
    return [capa, *resto]
