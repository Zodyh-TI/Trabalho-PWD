"""Adaptador da BrasilAPI, sem rede: o transporte do httpx é simulado."""

from __future__ import annotations

import httpx
import pytest

from app.infra import brasilapi
from app.infra.brasilapi import BrasilApiCep, CepError


def _api(handler: httpx.MockTransport) -> BrasilApiCep:
    api = BrasilApiCep("https://brasilapi.com.br/api/cep/v2")
    original = httpx.AsyncClient

    class ClienteFalso(original):  # type: ignore[misc, valid-type]
        def __init__(self, **kw: object) -> None:
            super().__init__(transport=handler, **kw)  # type: ignore[arg-type]

    brasilapi.httpx.AsyncClient = ClienteFalso  # type: ignore[misc]
    return api


@pytest.fixture(autouse=True)
def _restaura() -> object:
    original = httpx.AsyncClient
    yield
    brasilapi.httpx.AsyncClient = original  # type: ignore[misc]


async def test_cep_valido_e_cacheado() -> None:
    chamadas = []

    def responder(req: httpx.Request) -> httpx.Response:
        chamadas.append(req.url.path)
        return httpx.Response(200, json={
            "cep": "01001000", "state": "SP", "city": "São Paulo",
            "neighborhood": "Sé", "street": "Praça da Sé",
        })

    api = _api(httpx.MockTransport(responder))
    info = await api.consultar("01001-000")
    assert (info.cep, info.uf, info.cidade, info.logradouro) == (
        "01001-000", "SP", "São Paulo", "Praça da Sé"
    )
    await api.consultar("01001000")
    assert len(chamadas) == 1  # a segunda veio do cache


@pytest.mark.parametrize("entrada", ["123", "abcdefgh", "", "123456789"])
async def test_cep_invalido_nao_gasta_rede(entrada: str) -> None:
    api = _api(httpx.MockTransport(lambda r: pytest.fail("não devia chamar a rede")))
    with pytest.raises(CepError) as erro:
        await api.consultar(entrada)
    assert erro.value.status == 422


@pytest.mark.parametrize(("status", "esperado"), [(404, 404), (500, 502), (503, 502)])
async def test_erros_da_api_viram_mensagem(status: int, esperado: int) -> None:
    api = _api(httpx.MockTransport(lambda r: httpx.Response(status, json={})))
    with pytest.raises(CepError) as erro:
        await api.consultar("99999999")
    assert erro.value.status == esperado


async def test_falha_de_rede() -> None:
    def cair(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem rede")

    api = _api(httpx.MockTransport(cair))
    with pytest.raises(CepError) as erro:
        await api.consultar("01001000")
    assert erro.value.status == 502
