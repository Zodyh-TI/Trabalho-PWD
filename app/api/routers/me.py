"""Dados da própria conta: endereços e favoritos.

    GET    /api/me/addresses          meus endereços
    POST   /api/me/addresses          cadastra
    PUT    /api/me/addresses/{id}     edita
    DELETE /api/me/addresses/{id}     apaga
    GET    /api/me/favorites          meus favoritos (produtos)
    POST   /api/me/favorites          favorita {slug}
    DELETE /api/me/favorites/{slug}   desfavorita
    GET    /api/me/clube              DROP Clube: pontos, nível e conquistas

O blueprint inteiro exige login (`before_request`), e **toda**
consulta filtra por `user_id == usuario.id`. O id que vem da URL nunca é
usado sozinho: `_endereco_meu` busca pelo par (id, dono), então o endereço de
outra pessoa simplesmente não é encontrado — 404, e não 403, para não
confirmar que aquele id existe.
"""

from __future__ import annotations

from flask import Blueprint, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import usuario_atual
from app.api.http import ErroHttp, corpo, json, sem_conteudo
from app.api.schemas import (
    ClubeOut,
    ConquistaOut,
    EnderecoSalvoIn,
    EnderecoSalvoOut,
    FavoritoIn,
    LancamentoOut,
    NivelOut,
)
from app.api.serializers import list_item
from app.domain.address import UFS
from app.domain.fidelidade import NIVEIS, Nivel
from app.domain.money import Money
from app.infra.brasilapi import CepError, normalizar
from app.infra.db import db
from app.infra.models import AddressRow, FavoriteRow, Product, User
from app.services.fidelidade import placar_da_conta

bp = Blueprint("me", __name__, url_prefix="/api/me")


@bp.before_request
def _exige_login() -> None:
    """O blueprint inteiro exige login: sem token válido, 401 antes da rota."""
    usuario_atual()


MAX_ENDERECOS = 20


# ---------------------------------------------------------------- endereços


def _saida(e: AddressRow) -> EnderecoSalvoOut:
    return EnderecoSalvoOut(
        id=e.id,
        rotulo=e.label,
        destinatario=e.recipient,
        cep=e.zip_code,
        logradouro=e.street,
        numero=e.street_number,
        complemento=e.complement,
        bairro=e.district,
        cidade=e.city,
        uf=e.state,
        padrao=e.is_default,
        criado_em=e.created_at,
    )


def _validar(dados: EnderecoSalvoIn) -> tuple[str, str]:
    try:
        digitos = normalizar(dados.cep)
    except CepError as erro:
        raise ErroHttp(422, erro.mensagem) from erro
    uf = dados.uf.strip().upper()
    if uf not in UFS:
        raise ErroHttp(422, f"UF desconhecida: {uf}")
    return f"{digitos[:5]}-{digitos[5:]}", uf


def _endereco_meu(session: Session, endereco_id: int, usuario: User) -> AddressRow:
    """O endereço pelo par (id, dono). De outra pessoa = não existe = 404."""
    achado = session.scalar(
        select(AddressRow).where(
            AddressRow.id == endereco_id,
            AddressRow.user_id == usuario.id,
        )
    )
    if achado is None:
        raise ErroHttp(404, "Endereço não encontrado")
    return achado


def _so_um_padrao(session: Session, usuario: User, manter: AddressRow) -> None:
    session.execute(
        update(AddressRow)
        .where(AddressRow.user_id == usuario.id, AddressRow.id != manter.id)
        .values(is_default=False)
    )


def _aplicar(e: AddressRow, dados: EnderecoSalvoIn, cep: str, uf: str) -> None:
    e.label = dados.rotulo.strip()
    e.recipient = dados.destinatario.strip()
    e.zip_code = cep
    e.street = dados.logradouro.strip()
    e.street_number = dados.numero.strip()
    e.complement = dados.complemento.strip()
    e.district = dados.bairro.strip()
    e.city = dados.cidade.strip()
    e.state = uf
    e.is_default = dados.padrao


@bp.get("/addresses")
def listar_enderecos() -> Response:
    """Meus endereços."""
    usuario, session = usuario_atual(), db.session
    linhas = session.scalars(
        select(AddressRow)
        .where(AddressRow.user_id == usuario.id)
        .order_by(AddressRow.is_default.desc(), AddressRow.id)
    )
    return json([_saida(e) for e in linhas])


@bp.post("/addresses")
def criar_endereco() -> Response:
    """Cadastra endereço."""
    usuario, session = usuario_atual(), db.session
    dados = corpo(EnderecoSalvoIn)
    cep, uf = _validar(dados)
    quantos = session.scalar(
        select(func.count(AddressRow.id)).where(AddressRow.user_id == usuario.id)
    ) or 0
    if quantos >= MAX_ENDERECOS:
        raise ErroHttp(409, "Limite de endereços atingido")

    # O dono vem do token, nunca do corpo: não há campo `user_id` no schema
    # de entrada justamente para que ninguém cadastre endereço em nome de outro.
    endereco = AddressRow(user_id=usuario.id)
    _aplicar(endereco, dados, cep, uf)
    if quantos == 0:
        endereco.is_default = True  # o primeiro é o padrão
    session.add(endereco)
    session.flush()
    if endereco.is_default:
        _so_um_padrao(session, usuario, endereco)
    session.commit()
    session.refresh(endereco)
    return json(_saida(endereco), status=201)


@bp.put("/addresses/<int:endereco_id>")
def editar_endereco(endereco_id: int) -> Response:
    """Edita."""
    usuario, session = usuario_atual(), db.session
    endereco = _endereco_meu(session, endereco_id, usuario)
    dados = corpo(EnderecoSalvoIn)
    cep, uf = _validar(dados)
    _aplicar(endereco, dados, cep, uf)
    if endereco.is_default:
        _so_um_padrao(session, usuario, endereco)
    session.commit()
    session.refresh(endereco)
    return json(_saida(endereco))


@bp.delete("/addresses/<int:endereco_id>")
def apagar_endereco(endereco_id: int) -> Response:
    """Apaga."""
    usuario, session = usuario_atual(), db.session
    endereco = _endereco_meu(session, endereco_id, usuario)
    session.delete(endereco)
    session.commit()
    return sem_conteudo()


# ---------------------------------------------------------------- favoritos


@bp.get("/favorites")
def listar_favoritos() -> Response:
    """Meus favoritos."""
    usuario, session = usuario_atual(), db.session
    produtos = session.scalars(
        select(Product)
        .join(FavoriteRow, FavoriteRow.product_id == Product.id)
        .where(FavoriteRow.user_id == usuario.id, Product.active.is_(True))
        .order_by(FavoriteRow.created_at.desc())
    )
    return json([list_item(p) for p in produtos.unique()])


@bp.post("/favorites")
def favoritar() -> Response:
    """Favorita."""
    usuario, session = usuario_atual(), db.session
    dados = corpo(FavoritoIn)
    produto_id = session.scalar(
        select(Product.id).where(Product.slug == dados.slug, Product.active.is_(True))
    )
    if produto_id is None:
        raise ErroHttp(404, "Produto não encontrado")
    ja = session.scalar(
        select(FavoriteRow.id).where(
            FavoriteRow.user_id == usuario.id, FavoriteRow.product_id == produto_id
        )
    )
    if ja is None:  # idempotente: favoritar duas vezes não é erro
        session.add(FavoriteRow(user_id=usuario.id, product_id=produto_id))
        session.commit()
    return sem_conteudo()


@bp.delete("/favorites/<slug>")
def desfavoritar(slug: str) -> Response:
    """Desfavorita."""
    usuario, session = usuario_atual(), db.session
    favorito = session.scalar(
        select(FavoriteRow)
        .join(Product, Product.id == FavoriteRow.product_id)
        .where(FavoriteRow.user_id == usuario.id, Product.slug == slug)
    )
    if favorito is not None:
        session.delete(favorito)
        session.commit()
    return sem_conteudo()


# --------------------------------------------------------------- DROP Clube


def _nivel(n: Nivel) -> NivelOut:
    return NivelOut(slug=n.slug, nome=n.nome, minimo=n.minimo, beneficio=n.beneficio)


@bp.get("/clube")
def meu_clube() -> Response:
    """Gamificação da conta. Calculada a partir dos pedidos pagos **desta** conta."""
    usuario, session = usuario_atual(), db.session
    placar, extrato = placar_da_conta(session, usuario.id)
    return json(ClubeOut(
        pontos=placar.pontos,
        pontos_compras=placar.pontos_compras,
        pontos_bonus=placar.pontos_bonus,
        nivel=_nivel(placar.nivel),
        proximo=_nivel(placar.proximo) if placar.proximo else None,
        progresso=placar.progresso,
        faltam=placar.faltam,
        niveis=[_nivel(n) for n in NIVEIS],
        conquistas=[
            ConquistaOut(slug=c.slug, nome=c.nome, descricao=c.descricao, bonus=c.bonus, obtida=ok)
            for c, ok in placar.conquistas
        ],
        extrato=[
            LancamentoOut(
                pedido=lanc.numero, data=lanc.data,
                total=Money(lanc.total_cents).as_decimal, pontos=lanc.pontos,
            )
            for lanc in extrato
        ],
    ))
