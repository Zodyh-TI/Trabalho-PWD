"""Banco de dados: Flask-SQLAlchemy sobre o SQLAlchemy 2.

`db` é a extensão do Flask. Ela dá uma sessão por requisição (`db.session`),
abre e devolve a conexão sozinha e faz o rollback quando a requisição
termina com erro. Os modelos herdam de `db.Model`, que aqui é a nossa
`Base` declarativa: o mapeamento continua tipado (`Mapped[...]`) e o
Alembic continua lendo `Base.metadata`.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData, update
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


#: Quanto uma escrita espera pela trava do SQLite antes de desistir. O padrão do
#: driver é 5 s; com várias compras ao mesmo tempo a fila passa disso e a
#: requisição viraria 500 ("database is locked") em vez de simplesmente esperar.
ESPERA_TRAVA_SQLITE_S = 20


def opcoes_do_engine(url: str) -> dict:
    """Opções do engine conforme o banco (hoje só o tempo de espera do SQLite)."""
    if url.startswith("sqlite"):
        return {"connect_args": {"timeout": ESPERA_TRAVA_SQLITE_S}}
    return {}


def travar(session: Session, modelo: type, ids: Iterable[int]) -> None:
    """Trava as linhas para escrita **antes** de ler o estado que vai ser conferido.

    Toda regra "confere e depois grava" (há estoque? o pedido ainda está
    pendente? o refresh ainda vale?) precisa ler com a linha já travada, senão
    duas requisições simultâneas conferem o mesmo estado velho e as duas gravam:
    venda da última peça para sete pessoas, cartão cobrado seis vezes.

    Um UPDATE que não muda nada (`id = id`) é a trava portátil:

    - no SQLite, o primeiro comando de escrita da transação pega a trava de
      escrita do banco; quem chega depois espera (até `ESPERA_TRAVA_SQLITE_S`)
      e, quando passa, lê o que o primeiro gravou. O `FOR UPDATE`, que o
      dialeto do SQLite ignora, não fazia isso;
    - no PostgreSQL, trava as linhas até o fim da transação, como o
      `SELECT ... FOR UPDATE`.

    Depois de travar, releia com `populate_existing=True` (ou `session.refresh`)
    qualquer objeto que já estava carregado na sessão: o que está na memória é
    de antes da trava.
    """
    lista = sorted(set(ids))  # mesma ordem sempre: duas travas cruzadas não se esperam
    if lista:
        session.execute(update(modelo).where(modelo.id.in_(lista)).values(id=modelo.id))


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
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = opcoes_do_engine(get_settings().database_url)
    db.init_app(app)
    with app.app_context():
        try:
            yield db.session
        finally:
            db.session.remove()
            db.engine.dispose()
