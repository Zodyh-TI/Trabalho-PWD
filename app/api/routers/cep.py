"""Consulta de CEP — o consumo da API externa (BrasilAPI).

    GET /api/cep/<cep>   logradouro, bairro, cidade e UF

Protegida por login: quem precisa de CEP aqui é quem está cadastrando
endereço ou finalizando compra, e as duas coisas já exigem conta. Sem login,
a rota viraria um proxy gratuito de CEP para qualquer robô da internet.
"""

from __future__ import annotations

from functools import lru_cache

from flask import Blueprint, Response

from app.api.deps import usuario_atual
from app.api.http import ErroHttp, json
from app.api.schemas import CepOut
from app.config import get_settings
from app.infra.brasilapi import BrasilApiCep, CepError

bp = Blueprint("cep", __name__, url_prefix="/api/cep")


@lru_cache
def get_cep_api() -> BrasilApiCep:
    """Um adaptador por processo — é ele que guarda o cache em memória."""
    settings = get_settings()
    return BrasilApiCep(settings.cep_api_url, settings.cep_timeout_segundos)


@bp.get("/<cep>")
def consultar_cep(cep: str) -> Response:
    """Endereço a partir do CEP."""
    usuario_atual()
    try:
        info = get_cep_api().consultar(cep)
    except CepError as erro:
        raise ErroHttp(erro.status, erro.mensagem) from erro
    return json(CepOut(
        cep=info.cep,
        logradouro=info.logradouro,
        bairro=info.bairro,
        cidade=info.cidade,
        uf=info.uf,
    ))
