"""A cola entre o Flask e os schemas Pydantic da API.

O Flask não valida corpo nem serializa resposta sozinho. Estas funções fazem
isso de um jeito só, para todo blueprint:

- `corpo(Schema)` lê o JSON da requisição e valida com Pydantic. Se falhar,
  responde 422 com a lista de erros no mesmo formato que o front já sabe
  mostrar (`{"detail": [{"loc": [...], "msg": "..."}]}`);
- `consulta("limite", int, 50, ge=1, le=200)` faz o mesmo com a query string;
- `json(valor, status)` transforma schema (ou lista de schemas) em resposta
  JSON, com `Decimal` e `datetime` no formato certo;
- `ErroHttp` é a exceção que vira `{"detail": "..."}` com o status pedido.
"""

from __future__ import annotations

import json as _json
from typing import Any, TypeVar

from flask import Response, request
from pydantic import BaseModel, TypeAdapter, ValidationError

M = TypeVar("M", bound=BaseModel)
T = TypeVar("T")


class ErroHttp(Exception):
    """Interrompe a requisição com `status` e `{"detail": detalhe}`."""

    def __init__(
        self, status: int, detalhe: Any, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(detalhe)
        self.status = status
        self.detalhe = detalhe
        self.headers = headers or {}


class ErroDeValidacao(Exception):
    """422 com a lista de erros do Pydantic, já com o local do campo."""

    def __init__(self, erros: list[dict[str, Any]]) -> None:
        super().__init__("erro de validação")
        self.erros = erros


def _erros(erro: ValidationError, prefixo: tuple[str | int, ...]) -> list[dict[str, Any]]:
    # `e.json()` e não `e.errors()`: o `ctx` dos erros pode carregar a própria
    # exceção, que não é serializável. O JSON do Pydantic já resolve isso.
    lista: list[dict[str, Any]] = _json.loads(erro.json(include_url=False))
    for item in lista:
        item["loc"] = [*prefixo, *item.get("loc", [])]
    return lista


def corpo(modelo: type[M]) -> M:
    """O corpo JSON da requisição, validado. Sem corpo conta como `{}`."""
    dados = request.get_json(silent=True)
    if dados is None:
        dados = {}
    try:
        return modelo.model_validate(dados)
    except ValidationError as erro:
        raise ErroDeValidacao(_erros(erro, ("body",))) from erro


def consulta(
    nome: str,
    tipo: Any = str,
    padrao: Any = None,
    *,
    ge: float | None = None,
    le: float | None = None,
) -> Any:
    """Um parâmetro da query string, convertido para `tipo` e conferido."""
    bruto = request.args.get(nome)
    if bruto is None or bruto == "":
        return padrao
    try:
        valor = TypeAdapter(tipo).validate_python(bruto)
    except ValidationError as erro:
        raise ErroDeValidacao(_erros(erro, ("query", nome))) from erro
    if ge is not None and valor < ge:
        raise ErroDeValidacao([_limite(nome, f"Input should be greater than or equal to {ge}")])
    if le is not None and valor > le:
        raise ErroDeValidacao([_limite(nome, f"Input should be less than or equal to {le}")])
    return valor


def _limite(nome: str, msg: str) -> dict[str, Any]:
    return {"type": "limite", "loc": ["query", nome], "msg": msg}


def _jsonavel(valor: Any) -> Any:
    if isinstance(valor, BaseModel):
        return valor.model_dump(mode="json")
    if isinstance(valor, (list, tuple)):
        return [_jsonavel(v) for v in valor]
    if isinstance(valor, dict):
        return {k: _jsonavel(v) for k, v in valor.items()}
    return valor


def json(valor: Any, status: int = 200, headers: dict[str, str] | None = None) -> Response:
    """Resposta JSON a partir de schema, lista de schemas ou dicionário."""
    texto = _json.dumps(_jsonavel(valor), ensure_ascii=False, separators=(",", ":"))
    return Response(texto, status=status, mimetype="application/json", headers=headers)


def sem_conteudo() -> Response:
    return Response(status=204)


def resposta_de_erro(status: int, detalhe: Any, headers: dict[str, str] | None = None) -> Response:
    return json({"detail": detalhe}, status=status, headers=headers)
