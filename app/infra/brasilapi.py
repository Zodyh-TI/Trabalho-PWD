"""Adaptador da API externa de CEP (BrasilAPI).

    GET https://brasilapi.com.br/api/cep/v2/{cep}

Por que BrasilAPI: é gratuita, sem chave, devolve JSON limpo com 404 de
verdade para CEP inexistente (o ViaCEP responde 200 com `{"erro": true}`), e
`brasilapi.com.br` está na lista de sites liberados da conta gratuita do
PythonAnywhere — domínio fora da lista daria timeout em produção.

O resto da aplicação não sabe que a BrasilAPI existe: recebe um `CepInfo` ou
uma `CepError` com mensagem pronta para a tela. Trocar de provedor é trocar
este arquivo.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import httpx

#: Quanto tempo uma resposta fica no cache. CEP muda raramente; um dia é
#: folgado e evita bater na API toda vez que alguém abre o checkout.
CACHE_TTL_SEGUNDOS = 24 * 60 * 60
CACHE_MAXIMO = 2000

_SO_DIGITOS = re.compile(r"\D")


class CepError(Exception):
    """Falha ao consultar o CEP. `status` é o HTTP que o router devolve."""

    def __init__(self, mensagem: str, status: int) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status = status


@dataclass(frozen=True, slots=True)
class CepInfo:
    cep: str
    logradouro: str
    bairro: str
    cidade: str
    uf: str


def normalizar(cep: str) -> str:
    """Só os dígitos, e exatamente 8 deles — senão 422 sem gastar rede."""
    digitos = _SO_DIGITOS.sub("", cep or "")
    if len(digitos) != 8:
        raise CepError("CEP deve ter 8 dígitos", 422)
    return digitos


class BrasilApiCep:
    def __init__(self, url_base: str, timeout: float = 6.0) -> None:
        self.url_base = url_base.rstrip("/")
        self.timeout = timeout
        # Cache em memória do processo: {cep: (expira_em, CepInfo)}. Simples
        # de propósito — o PythonAnywhere gratuito roda um processo só.
        self._cache: dict[str, tuple[float, CepInfo]] = {}

    async def consultar(self, cep: str) -> CepInfo:
        digitos = normalizar(cep)

        guardado = self._cache.get(digitos)
        if guardado and guardado[0] > time.monotonic():
            return guardado[1]

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as cliente:
                resposta = await cliente.get(f"{self.url_base}/{digitos}")
        except httpx.TimeoutException as erro:
            raise CepError("O serviço de CEP demorou a responder. Tente de novo.", 504) from erro
        except httpx.HTTPError as erro:
            raise CepError(
                "Não foi possível consultar o CEP agora. Preencha o endereço à mão.", 502
            ) from erro

        if resposta.status_code == 404:
            raise CepError("CEP não encontrado.", 404)
        if resposta.status_code >= 400:
            raise CepError("O serviço de CEP está indisponível. Preencha o endereço à mão.", 502)

        try:
            dados = resposta.json()
            info = CepInfo(
                cep=f"{digitos[:5]}-{digitos[5:]}",
                logradouro=dados.get("street") or "",
                bairro=dados.get("neighborhood") or "",
                cidade=dados["city"],
                uf=dados["state"],
            )
        except (ValueError, KeyError, TypeError) as erro:
            raise CepError("Resposta inesperada do serviço de CEP.", 502) from erro

        if len(self._cache) >= CACHE_MAXIMO:
            self._cache.clear()
        self._cache[digitos] = (time.monotonic() + CACHE_TTL_SEGUNDOS, info)
        return info
