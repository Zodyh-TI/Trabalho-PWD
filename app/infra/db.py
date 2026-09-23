from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

#: Nomes determinísticos para índice e constraint.
#:
#: Sem isto o banco batiza sozinho, e os nomes divergem entre SQLite e
#: Postgres — a migração que precisa derrubar uma constraint não sabe como
#: chamá-la. O autogenerate já avisou disso na primeira execução, num FK que
#: tinha entrado por `ALTER TABLE` na mão.
CONVENCAO_DE_NOMES = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=CONVENCAO_DE_NOMES)


def build_engine(url: str | None = None) -> AsyncEngine:
    return create_async_engine(url or get_settings().database_url, echo=False, future=True)


engine: AsyncEngine = build_engine()
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """Dependency do FastAPI: uma sessão por request, commit explícito no caso de uso."""
    async with SessionFactory() as session:
        yield session
