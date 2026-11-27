"""Banco de dados: Flask-SQLAlchemy sobre o SQLAlchemy 2.

`db` é a extensão do Flask. Ela dá uma sessão por requisição (`db.session`),
abre e devolve a conexão sozinha e faz o rollback quando a requisição
termina com erro. Os modelos herdam de `db.Model`, que aqui é a nossa
`Base` declarativa: o mapeamento continua tipado (`Mapped[...]`) e o
Alembic continua lendo `Base.metadata`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase, Session

#: Nomes determinísticos para índice e constraint.
#:
#: Sem isto o banco batiza sozinho, e os nomes divergem entre SQLite e
#: Postgres — a migração que precisa derrubar uma constraint não sabe como
#: chamá-la.
CONVENCAO_DE_NOMES = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=CONVENCAO_DE_NOMES)


#: `expire_on_commit=False`: depois do commit a rota ainda monta a resposta com
#: os objetos que acabou de gravar, sem uma consulta nova para cada atributo.
db = SQLAlchemy(model_class=Base, session_options={"expire_on_commit": False})


@contextmanager
def sessao_avulsa() -> Iterator[Session]:
    """Uma sessão fora de requisição: para scripts (seed, criar_admin) e testes.

    O Flask-SQLAlchemy só entrega `db.session` dentro de um contexto de
    aplicação. Aqui se monta um Flask mínimo, só com o banco, sem as rotas
    nem a conferência de schema — o seed roda logo depois da migração.
    """
    from flask import Flask

    from app.config import get_settings

    app = Flask("drop-avulso")
    app.config["SQLALCHEMY_DATABASE_URI"] = get_settings().database_url
    db.init_app(app)
    with app.app_context():
        try:
            yield db.session
        finally:
            db.session.remove()
            db.engine.dispose()
