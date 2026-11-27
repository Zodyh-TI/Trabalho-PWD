"""A aplicação Flask da DROP.

`create_app()` é a fábrica: liga o Flask-SQLAlchemy, registra os blueprints
da API (`/api/...`), os tratadores de erro e, por último, o site estático
(`web/`) servido na raiz — loja em `/` e painel administrativo em `/painel/`,
na mesma origem.

Rodar localmente: `python rodar.py`. Em produção (PythonAnywhere) o servidor
WSGI importa `app` deste módulo — ver `wsgi_pythonanywhere.py`.
"""

from __future__ import annotations

import logging
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from flask import Flask, Response, redirect, request, send_from_directory
from pydantic import ValidationError
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from app.api.deps import get_cofre
from app.api.http import ErroDeValidacao, ErroHttp, resposta_de_erro
from app.api.routers import admin, auth, catalog, cep, checkout, me, modalities, painel
from app.config import get_settings
from app.infra.db import db

log = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parent.parent
ALEMBIC_INI = RAIZ / "alembic.ini"
WEB = RAIZ / "web"


class SchemaDesatualizadoError(RuntimeError):
    """O banco não está na revisão que este código espera."""


def verificar_schema() -> None:
    """Quem cria o schema é o Alembic; aqui só se confere.

    Subir sobre um banco velho faria o defeito aparecer longe, numa consulta
    qualquer, como "coluna inexistente". Melhor recusar já, com o comando
    que resolve na mensagem.
    """
    esperada = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
    with db.engine.connect() as conn:
        atual = MigrationContext.configure(conn).get_current_revision()
    if atual == esperada:
        return
    onde = "banco vazio ou nunca migrado" if atual is None else f"revisão {atual}"
    raise SchemaDesatualizadoError(
        f"O banco está em {onde} e o código espera {esperada}. "
        f"Rode `alembic upgrade head` antes de subir."
    )


def _registrar_erros(app: Flask) -> None:
    @app.errorhandler(ErroHttp)
    def _erro_http(erro: ErroHttp) -> Response:
        return resposta_de_erro(erro.status, erro.detalhe, erro.headers)

    @app.errorhandler(ErroDeValidacao)
    def _validacao(erro: ErroDeValidacao) -> Response:
        return resposta_de_erro(422, erro.erros)

    @app.errorhandler(ValidationError)
    def _validacao_pydantic(erro: ValidationError) -> Response:
        import json

        return resposta_de_erro(422, json.loads(erro.json(include_url=False)))

    @app.errorhandler(HTTPException)
    def _http(erro: HTTPException) -> Response:
        # 404/405 do roteamento: JSON na API, página bonita no site.
        status = erro.code or 500
        if status == 404 and not request.path.startswith("/api/"):
            return _pagina_404()
        return resposta_de_erro(status, erro.description or erro.name)

    @app.errorhandler(Exception)
    def _inesperado(erro: Exception) -> Response:
        log.exception("erro não tratado em %s %s", request.method, request.path)
        return resposta_de_erro(500, "Internal Server Error")


def _pagina_404() -> Response:
    resposta = send_from_directory(WEB, "404.html", max_age=0)
    resposta.status_code = 404
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


def _registrar_site(app: Flask) -> None:
    """Serve `web/` na raiz, com `index.html` para pastas.

    `Cache-Control: no-cache` não proíbe guardar; obriga a revalidar. Sem
    ele o navegador aplicaria cache heurístico e juntaria HTML novo com CSS
    e JS velhos depois de uma atualização.
    """

    @app.get("/", defaults={"caminho": ""})
    @app.get("/<path:caminho>")
    def site(caminho: str) -> Response:
        if caminho.startswith("api/"):
            return resposta_de_erro(404, "Not Found")
        alvo = (WEB / caminho).resolve()
        if WEB.resolve() not in (alvo, *alvo.parents):
            return _pagina_404()
        if alvo.is_dir():
            if caminho and not caminho.endswith("/"):
                return redirect(f"/{caminho}/", code=307)  # type: ignore[return-value]
            caminho = f"{caminho}index.html"
            alvo = alvo / "index.html"
        if not alvo.is_file():
            return _pagina_404()
        resposta = send_from_directory(WEB, caminho, max_age=0)
        resposta.headers["Cache-Control"] = "no-cache"
        return resposta


def _registrar_cors(app: Flask, origens: list[str]) -> None:
    """Só para chamar a API de outra origem durante o desenvolvimento.

    A lista é fechada: com credenciais (o cookie do refresh) o navegador
    recusa curinga, e é bom que recuse. Vazia, nada é instalado.
    """
    if not origens:
        return

    @app.before_request
    def _preflight() -> Response | None:
        if request.method == "OPTIONS" and request.headers.get("Origin") in origens:
            return Response(status=204)
        return None

    @app.after_request
    def _cabecalhos(resposta: Response) -> Response:
        origem = request.headers.get("Origin")
        if origem in origens:
            resposta.headers["Access-Control-Allow-Origin"] = origem
            resposta.headers["Access-Control-Allow-Credentials"] = "true"
            resposta.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
            resposta.headers["Access-Control-Allow-Headers"] = (
                "Authorization, Content-Type, Idempotency-Key"
            )
            resposta.headers["Vary"] = "Origin"
        return resposta


def create_app(*, conferir_schema: bool = True) -> Flask:
    settings = get_settings()
    app = Flask(__name__, static_folder=None)
    app.config["SQLALCHEMY_DATABASE_URI"] = settings.database_url
    app.config["JSON_SORT_KEYS"] = False
    app.json.sort_keys = False  # type: ignore[attr-defined]

    db.init_app(app)

    for modulo in (auth, admin, painel, catalog, modalities, checkout, me, cep):
        app.register_blueprint(modulo.bp)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config")
    def config_publica() -> dict[str, bool]:
        """O que o front precisa saber do servidor. Nada secreto aqui."""
        return {"demo_pagamentos": settings.demo_pagamentos}

    _registrar_erros(app)
    _registrar_cors(app, settings.origens_permitidas)
    _registrar_site(app)  # por último: é o pega-tudo

    if settings.atras_de_proxy:
        # Atrás do proxy da hospedagem, `remote_addr` seria o IP do proxy e o
        # freio de login trataria todo mundo como uma pessoa só. O ProxyFix
        # lê o `X-Forwarded-For` **só do último salto** (x_for=1), que é o
        # proxy em que confiamos — um cabeçalho forjado pelo cliente fica
        # mais à esquerda e é ignorado.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)  # type: ignore[method-assign]

    # Constrói o cofre de tokens já na subida: sem JWT_SECRET em produção o
    # servidor recusa nascer, em vez de responder 500 no primeiro login.
    get_cofre()

    if conferir_schema:
        with app.app_context():
            verificar_schema()
    return app


app = create_app()
