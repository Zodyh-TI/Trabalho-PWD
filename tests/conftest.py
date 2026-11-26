"""Ambiente dos testes: banco SQLite temporário, migrado pelo Alembic.

As variáveis de ambiente são definidas **antes** de importar a aplicação,
porque `get_settings()` é lido uma vez (lru_cache) e o engine nasce no
import de `app.infra.db`.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

_PASTA = Path(tempfile.mkdtemp(prefix="drop-testes-"))
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{(_PASTA / 'teste.db').as_posix()}"
os.environ["MAIL_OUTBOX"] = str(_PASTA / "outbox")
os.environ["JWT_SECRET"] = "segredo-de-teste-" + "x" * 40
os.environ["DEMO_PAGAMENTOS"] = "true"
os.environ["WEBHOOK_SECRET"] = "segredo-do-webhook"
os.environ["DEBUG"] = "true"
os.environ["LOGIN_LIMITE"] = "1000"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.main import ALEMBIC_INI, app  # noqa: E402

command.upgrade(Config(str(ALEMBIC_INI)), "head")


@pytest.fixture(scope="session")
async def cliente() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://teste") as c:
        yield c


_contador = iter(range(1, 10_000))


async def nova_conta(cliente: AsyncClient) -> dict[str, str]:
    """Cadastra uma conta nova e devolve o cabeçalho de autorização."""
    n = next(_contador)
    r = await cliente.post(
        "/api/auth/register",
        json={"email": f"pessoa{n}@teste.com", "nome": f"Pessoa {n}", "senha": "senha-forte-123"},
    )
    assert r.status_code == 201, r.text
    cliente.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
