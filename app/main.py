from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import admin, auth, catalog, cep, checkout, me, modalities, painel
from app.config import get_settings
from app.infra.db import engine
from app.infra.estaticos import SemCacheEstatico


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Quem cria schema agora é o Alembic. Aqui só se confere.

    O `create_all` saiu daqui na Fase 1. Ele não versiona migração e, pior
    para o dia a dia, não acrescenta coluna em tabela que já existe: subia
    calado sobre um banco velho e o defeito aparecia longe, numa consulta
    qualquer, como coluna inexistente.

    A conferência é barata e o modo de falhar que ela evita é caro. A Fase
    4.1 já perdeu uma tarde com servidor velho servindo código novo, e
    aquilo também foi mudo.
    """
    await verificar_schema()
    yield
    await engine.dispose()


class SchemaDesatualizadoError(RuntimeError):
    """O banco não está na revisão que este código espera."""


#: Resolvidos no import, não a cada chamada: tocar em disco dentro de função
#: async bloqueia o laço de eventos, e o caminho não muda em tempo de execução.
RAIZ = Path(__file__).resolve().parent.parent
ALEMBIC_INI = RAIZ / "alembic.ini"


async def verificar_schema() -> None:
    esperada = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()

    async with engine.connect() as conn:
        atual = await conn.run_sync(
            lambda sync_conn: MigrationContext.configure(sync_conn).get_current_revision()
        )

    if atual == esperada:
        return

    # Mensagem com o comando dentro: quem lê isto às 23h não deveria ter que
    # procurar a sintaxe.
    onde = "banco vazio ou nunca migrado" if atual is None else f"revisão {atual}"
    raise SchemaDesatualizadoError(
        f"O banco está em {onde} e o código espera {esperada}. "
        f"Rode `alembic upgrade head` antes de subir."
    )


def create_app() -> FastAPI:
    settings = get_settings()
    # Em produção (DEBUG=false) a documentação interativa sai do ar: ela
    # entrega o mapa completo da API para quem estiver procurando por onde entrar.
    docs = settings.debug
    app = FastAPI(
        title=f"{settings.app_name} — API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(painel.router)
    app.include_router(catalog.router)
    app.include_router(modalities.router)
    app.include_router(checkout.router)
    app.include_router(me.router)
    app.include_router(cep.router)

    # O painel administrativo agora é servido pela própria app (/painel/), na
    # mesma origem — o CORS só existe para quem quiser chamar a API de outro
    # endereço durante o desenvolvimento. A lista é fechada e vem das settings:
    # com `allow_credentials` ligado — o cookie do refresh precisa viajar — o
    # navegador recusa curinga, e é bom que recuse.
    #
    # Vazio não instala o middleware. Quem sobe só a loja continua com a
    # mesma resposta de antes, sem cabeçalho de CORS em lugar nenhum.
    if settings.origens_permitidas:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.origens_permitidas,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        )

    @app.get("/api/health", tags=["infra"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config", tags=["infra"])
    async def config_publica() -> dict[str, bool]:
        """O que o front precisa saber do servidor. Nada secreto aqui."""
        return {"demo_pagamentos": settings.demo_pagamentos}

    # Montado por último: a raiz é catch-all e engoliria /api/* se viesse antes.
    # html=True resolve diretório para index.html (a vitrine responde em "/").
    web_dir = RAIZ / "web"
    app.mount("/", SemCacheEstatico(directory=web_dir, html=True), name="site")

    return app


app = create_app()
