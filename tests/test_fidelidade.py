"""Regras do DROP Clube (gamificação), sem banco."""

from __future__ import annotations

from app.domain.fidelidade import Historico, calcular, nivel_para, pontos_por_pedido


def _h(**kw: object) -> Historico:
    base: dict[str, object] = dict(
        totais_pagos_cents=(), familias_compradas=frozenset(),
        comprou_edicao_limitada=False, favoritos=0, enderecos=0,
    )
    base.update(kw)
    return Historico(**base)  # type: ignore[arg-type]


def test_um_ponto_a_cada_dez_reais() -> None:
    assert pontos_por_pedido(1999) == 1
    assert pontos_por_pedido(890000) == 890
    assert pontos_por_pedido(999) == 0


def test_conta_nova_comeca_na_base() -> None:
    placar = calcular(_h())
    assert placar.pontos == 0
    assert placar.nivel.slug == "base"
    assert placar.proximo is not None and placar.faltam == placar.proximo.minimo
    assert not any(ok for _, ok in placar.conquistas)


def test_compras_e_conquistas_somam_e_sobem_de_nivel() -> None:
    placar = calcular(_h(
        totais_pagos_cents=(890000, 460000, 69000),  # 890 + 460 + 69 pontos
        familias_compradas=frozenset({"neve", "montanha", "mar"}),
        comprou_edicao_limitada=True,
    ))
    obtidas = {c.slug for c, ok in placar.conquistas if ok}
    assert obtidas == {"primeira-descida", "fiel", "explorador", "peca-rara"}
    assert placar.pontos_compras == 1419
    assert placar.pontos_bonus == 50 + 150 + 200 + 300
    assert placar.nivel.slug == "cume"  # 2119 pontos
    assert 0 < placar.progresso < 1


def test_topo_nao_tem_proximo_nivel() -> None:
    nivel, proximo = nivel_para(50_000)
    assert nivel.slug == "8848" and proximo is None
    assert calcular(_h(totais_pagos_cents=(20_000_000,))).progresso == 1.0


async def test_clube_exige_login(cliente) -> None:  # type: ignore[no-untyped-def]
    assert (await cliente.get("/api/me/clube")).status_code == 401
