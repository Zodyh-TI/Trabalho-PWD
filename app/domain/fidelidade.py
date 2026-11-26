"""DROP Clube: pontos por compra, níveis de cliente e conquistas.

A gamificação é **derivada** dos pedidos pagos, não guardada à parte. Pontos
em tabela própria são um segundo livro-caixa que diverge do primeiro no dia em
que um pedido é estornado e ninguém lembra de debitar os pontos. Calculando a
partir dos pedidos, a pontuação está sempre certa por construção.

Regras:

- **1 ponto a cada R$ 10** do total de pedidos pagos (pago, enviado, entregue).
  Pedido expirado ou cancelado não pontua.
- **Níveis** por pontos acumulados: Base → Trilha → Cume → Altitude → 8848.
- **Conquistas**: marcos de comportamento (primeira compra, três coleções,
  edição limitada...), cada uma com um bônus de pontos.

Módulo puro: não importa banco nem FastAPI, então a regra é testada sem subir
nada.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Centavos por ponto: R$ 10,00.
CENTAVOS_POR_PONTO = 1000


@dataclass(frozen=True, slots=True)
class Nivel:
    slug: str
    nome: str
    minimo: int
    beneficio: str


NIVEIS: tuple[Nivel, ...] = (
    Nivel("base", "Base", 0, "Acesso ao DROP Clube e histórico de pontos."),
    Nivel("trilha", "Trilha", 500, "Aviso antecipado de novidades da temporada."),
    Nivel("cume", "Cume", 2000, "Prioridade no ajuste sob medida do ateliê."),
    Nivel("altitude", "Altitude", 5000, "Pré-venda das edições limitadas."),
    Nivel("8848", "8848", 12000, "Concierge de expedição e convite para o evento anual."),
)


@dataclass(frozen=True, slots=True)
class Conquista:
    slug: str
    nome: str
    descricao: str
    bonus: int


CONQUISTAS: tuple[Conquista, ...] = (
    Conquista("primeira-descida", "Primeira descida", "Fez o primeiro pedido pago.", 50),
    Conquista("fiel", "Fiel à montanha", "Três pedidos pagos.", 150),
    Conquista("explorador", "Explorador", "Comprou em três coleções diferentes.", 200),
    Conquista("peca-rara", "Peça rara", "Levou uma peça de edição limitada.", 300),
    Conquista("curador", "Curador", "Guardou cinco produtos nos favoritos.", 50),
    Conquista("endereco", "Base montada", "Cadastrou um endereço de entrega.", 20),
)


@dataclass(frozen=True, slots=True)
class Historico:
    """O que a regra precisa saber sobre a conta. Montado pela camada de serviço."""

    totais_pagos_cents: tuple[int, ...]  # um por pedido pago
    familias_compradas: frozenset[str]
    comprou_edicao_limitada: bool
    favoritos: int
    enderecos: int


@dataclass(frozen=True, slots=True)
class Placar:
    pontos_compras: int
    pontos_bonus: int
    nivel: Nivel
    proximo: Nivel | None
    progresso: float  # 0..1 até o próximo nível
    faltam: int
    conquistas: tuple[tuple[Conquista, bool], ...]  # (conquista, obtida)

    @property
    def pontos(self) -> int:
        return self.pontos_compras + self.pontos_bonus


def pontos_por_pedido(total_cents: int) -> int:
    """Pontos que um pedido pago rende. Arredonda para baixo: R$ 19,90 = 1 ponto."""
    return max(0, total_cents) // CENTAVOS_POR_PONTO


def nivel_para(pontos: int) -> tuple[Nivel, Nivel | None]:
    """O nível atual e o próximo (None quando já está no topo)."""
    atual = NIVEIS[0]
    for nivel in NIVEIS:
        if pontos >= nivel.minimo:
            atual = nivel
    indice = NIVEIS.index(atual)
    proximo = NIVEIS[indice + 1] if indice + 1 < len(NIVEIS) else None
    return atual, proximo


def _obtidas(h: Historico) -> set[str]:
    pedidos = len(h.totais_pagos_cents)
    regras = {
        "primeira-descida": pedidos >= 1,
        "fiel": pedidos >= 3,
        "explorador": len(h.familias_compradas) >= 3,
        "peca-rara": h.comprou_edicao_limitada,
        "curador": h.favoritos >= 5,
        "endereco": h.enderecos >= 1,
    }
    return {slug for slug, ok in regras.items() if ok}


def calcular(h: Historico) -> Placar:
    obtidas = _obtidas(h)
    compras = sum(pontos_por_pedido(t) for t in h.totais_pagos_cents)
    bonus = sum(c.bonus for c in CONQUISTAS if c.slug in obtidas)
    total = compras + bonus
    nivel, proximo = nivel_para(total)
    if proximo is None:
        progresso, faltam = 1.0, 0
    else:
        faixa = proximo.minimo - nivel.minimo
        progresso = (total - nivel.minimo) / faixa
        faltam = proximo.minimo - total
    return Placar(
        pontos_compras=compras,
        pontos_bonus=bonus,
        nivel=nivel,
        proximo=proximo,
        progresso=round(progresso, 4),
        faltam=faltam,
        conquistas=tuple((c, c.slug in obtidas) for c in CONQUISTAS),
    )
