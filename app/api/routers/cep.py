"""Consulta de CEP — o consumo da API externa (BrasilAPI).

    GET /api/cep/{cep}   logradouro, bairro, cidade e UF

Protegida por login: quem precisa de CEP aqui é quem está cadastrando
endereço ou finalizando compra, e as duas coisas já exigem conta. Sem login,
a rota viraria um proxy gratuito de CEP para qualquer robô da internet.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import UsuarioDep
from app.api.schemas import CepOut
from app.config import get_settings
from app.infra.brasilapi import BrasilApiCep, CepError

router = APIRouter(prefix="/api/cep", tags=["API externa"])


@lru_cache
def get_cep_api() -> BrasilApiCep:
    """Um adaptador por processo — é ele que guarda o cache em memória."""
    settings = get_settings()
    return BrasilApiCep(settings.cep_api_url, settings.cep_timeout_segundos)


CepApiDep = Annotated[BrasilApiCep, Depends(get_cep_api)]


@router.get("/{cep}", response_model=CepOut, summary="Endereço a partir do CEP")
async def consultar_cep(cep: str, _usuario: UsuarioDep, api: CepApiDep) -> CepOut:
    try:
        info = await api.consultar(cep)
    except CepError as erro:
        raise HTTPException(erro.status, detail=erro.mensagem) from erro
    return CepOut(
        cep=info.cep,
        logradouro=info.logradouro,
        bairro=info.bairro,
        cidade=info.cidade,
        uf=info.uf,
    )
