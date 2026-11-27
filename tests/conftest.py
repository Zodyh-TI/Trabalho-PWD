"""Ambiente dos testes: banco SQLite temporário, migrado pelo Alembic.

As variáveis de ambiente são definidas **antes** de importar a aplicação,
porque `get_settings()` é lido uma vez (lru_cache). A migração roda antes de
importar `app.main`, porque a fábrica confere se o banco está na última
revisão e recusa subir se não estiver.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from flask.testing import FlaskClient

_PASTA = Path(tempfile.mkdtemp(prefix="drop-testes-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_PASTA / 'teste.db').as_posix()}"
os.environ["MAIL_OUTBOX"] = str(_PASTA / "outbox")
os.environ["JWT_SECRET"] = "segredo-de-teste-" + "x" * 40
os.environ["DEMO_PAGAMENTOS"] = "true"
os.environ["WEBHOOK_SECRET"] = "segredo-do-webhook"
os.environ["DEBUG"] = "true"
os.environ["LOGIN_LIMITE"] = "1000"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
command.upgrade(Config(str(RAIZ / "alembic.ini")), "head")

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def cliente() -> FlaskClient:
    return app.test_client()


_contador = iter(range(1, 10_000))


def nova_conta() -> dict[str, str]:
    """Cadastra uma conta nova e devolve o cabeçalho de autorização.

    Usa um cliente próprio, descartado em seguida, para o cookie do refresh
    desta conta não ficar no cliente compartilhado dos testes.
    """
    n = next(_contador)
    r = app.test_client().post(
        "/api/auth/register",
        json={"email": f"pessoa{n}@teste.com", "nome": f"Pessoa {n}", "senha": "senha-forte-123"},
    )
    assert r.status_code == 201, r.get_data(as_text=True)
    return {"Authorization": f"Bearer {r.get_json()['access_token']}"}
