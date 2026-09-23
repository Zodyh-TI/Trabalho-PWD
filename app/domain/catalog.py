"""Classificação do catálogo.

Duas ideias, e as duas existem porque a loja passou a vender modalidade, não
uma vitrine única:

**Modalidade** é o esporte. Ela não é um rótulo de exibição — é o que separa
quem entra procurando prancha de quem entra procurando capacete de motocross.
Sem ela o catálogo vira uma lista de quarenta itens sem hierarquia.

**Tipo de produto** separa o que se veste do que se usa. Quem abre a página do
surf quer ver a prancha e o neoprene em listas distintas: são decisões de
compra diferentes, com grade de medida diferente (litragem contra P/M/G) e
ciclo de reposição diferente. Misturar os dois numa grade só por preço é o
erro que faz a loja parecer um marketplace.
"""

from __future__ import annotations

from enum import StrEnum


class ProductKind(StrEnum):
    EQUIPAMENTO = "equipamento"  # a prancha, o esqui, a corda, o capacete
    VESTUARIO = "vestuario"      # o neoprene, o jersey, a hardshell, a luva
