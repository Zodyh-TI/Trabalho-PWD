"""Servir arquivo estático sem deixar o navegador guardar versão velha.

Mora em `infra` e não em `main` desde o painel administrativo: são dois
processos servindo estáticos — a loja e o painel — e a regra de cache é a
mesma nos dois. Duplicar as vinte linhas seria garantir que um dia só um dos
dois ganhe a correção.
"""

from __future__ import annotations

import os

from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, Response
from starlette.staticfiles import PathLike, StaticFiles
from starlette.types import Scope


class SemCacheEstatico(StaticFiles):
    """StaticFiles com revalidação obrigatória.

    Sem `Cache-Control`, o navegador aplica freshness heurística: guarda o
    arquivo por uma fração da idade dele e nem pergunta ao servidor. Numa
    página de estática pura isso significa HTML novo com CSS e JS velhos —
    um `<video>` que chega sem a regra de tamanho e sem o script que manda
    tocar, ou seja, um vídeo parado em miniatura.

    `no-cache` não proíbe guardar; obriga a revalidar. O ETag continua
    fazendo o trabalho e a resposta normal vira um 304 vazio.

    O 404 precisa de tratamento à parte, e é mais perigoso que o 200: ele não
    passa por `file_response` (não há arquivo para responder), então saía sem
    `Cache-Control` algum. Um arquivo pedido no intervalo em que ainda não
    existia — salvo pela metade, renomeado, sincronizando — devolvia 404, e o
    navegador guardava esse 404 por heurística e parava de perguntar. O modo
    de falhar é péssimo: a página some e nenhum reload traz de volta, porque
    reload revalida o que está no cache e o cache diz "não existe".
    """

    def file_response(
        self,
        full_path: PathLike,
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        resposta = super().file_response(full_path, stat_result, scope, status_code)
        resposta.headers.setdefault("cache-control", "no-cache")
        return resposta

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as erro:
            if erro.status_code != 404:
                raise
            # `no-store`, não `no-cache`: ausência não é conteúdo, e não há
            # ETag para revalidar. Guardar isso não tem ganho nenhum.
            resposta = JSONResponse({"detail": "Not Found"}, status_code=404)
            resposta.headers["cache-control"] = "no-store"
            return resposta
