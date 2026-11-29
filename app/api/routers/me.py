"""Dados da própria conta: endereços e favoritos.

    GET    /api/me/addresses          meus endereços
    POST   /api/me/addresses          cadastra
    PUT    /api/me/addresses/{id}     edita
    DELETE /api/me/addresses/{id}     apaga
    GET    /api/me/favorites          meus favoritos (produtos)
    POST   /api/me/favorites          favorita {slug}
    DELETE /api/me/favorites/{slug}   desfavorita
    GET    /api/me/clube              DROP Clube: pontos, nível e conquistas
    GET    /api/me/dados              baixa todos os meus dados (LGPD)
    DELETE /api/me/conta              exclui a conta, com a senha (LGPD)

O blueprint inteiro exige login (`before_request`), e **toda**
consulta filtra por `user_id == usuario.id`. O id que vem da URL nunca é
usado sozinho: `_endereco_meu` busca pelo par (id, dono), então o endereço de
outra pessoa simplesmente não é encontrado — 404, e não 403, para não
confirmar que aquele id existe.
"""

from __future__ import annotations

import json as jsonlib
import secrets
from datetime import UTC, datetime

from flask import Blueprint, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_hasher, usuario_atual
from app.api.http import ErroHttp, corpo, json, sem_conteudo
from app.api.schemas import (
    ClubeOut,
    ConquistaOut,
    EnderecoSalvoIn,
    EnderecoSalvoOut,
    ExclusaoDeContaIn,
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
from app.domain.identity import Role
from app.domain.orders import OrderStatus
from app.infra.models import AddressRow, FavoriteRow, Order, Product, RefreshTokenRow, User
from app.services import checkout as servico_checkout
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
        try:
            session.commit()
        except IntegrityError:
            # Dois toques rápidos no coração: o outro request gravou primeiro.
            session.rollback()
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


# -------------------------------------------------------------- LGPD (art. 18)


def _data(valor: datetime | None) -> str | None:
    return valor.isoformat() if valor else None


@bp.get("/dados")
def exportar_dados() -> Response:
    """Tudo o que a loja guarda sobre a pessoa, num arquivo (LGPD art. 18, II e V).

    Acesso e portabilidade: JSON legível, baixado direto da conta, sem precisar
    escrever para ninguém.
    """
    usuario, session = usuario_atual(), db.session
    enderecos = session.scalars(select(AddressRow).where(AddressRow.user_id == usuario.id)).all()
    favoritos = session.execute(
        select(Product.slug, Product.name, FavoriteRow.created_at)
        .join(Product, Product.id == FavoriteRow.product_id)
        .where(FavoriteRow.user_id == usuario.id)
    ).all()
    pedidos = session.scalars(
        select(Order).where(Order.user_id == usuario.id).order_by(Order.created_at)
    ).all()
    placar, _ = placar_da_conta(session, usuario.id)
    dados = {
        "gerado_em": datetime.now(UTC).isoformat(),
        "conta": {
            "nome": usuario.name,
            "email": usuario.email,
            "papel": usuario.role.value,
            "criada_em": _data(usuario.created_at),
            "ultimo_login": _data(usuario.last_login_at),
        },
        "enderecos": [_saida(e).model_dump(mode="json") for e in enderecos],
        "favoritos": [
            {"slug": slug, "produto": nome, "desde": _data(desde)}
            for slug, nome, desde in favoritos
        ],
        "pedidos": [
            {
                "numero": p.number,
                "status": p.status.value,
                "feito_em": _data(p.created_at),
                "pagador": p.payer_name,
                "email_do_comprovante": p.payer_email,
                "entrega": ", ".join(
                    x
                    for x in (
                        p.street,
                        p.street_number,
                        p.complement,
                        p.district,
                        p.city,
                        p.state,
                        p.zip_code,
                    )
                    if x
                ),
                "total": str(Money(p.total_cents).as_decimal),
                "itens": [
                    {
                        "sku": i.sku,
                        "produto": i.name,
                        "medida": i.size,
                        "cor": i.color,
                        "quantidade": i.quantity,
                        "preco_unitario": str(Money(i.unit_price_cents).as_decimal),
                    }
                    for i in p.items
                ],
                "pagamentos": [
                    {"forma": c.method.value, "status": c.status.value, "em": _data(c.created_at)}
                    for c in p.payments
                ],
            }
            for p in pedidos
        ],
        "drop_clube": {"pontos": placar.pontos, "nivel": placar.nivel.nome},
    }
    resposta = Response(
        jsonlib.dumps(dados, ensure_ascii=False, indent=2),
        content_type="application/json; charset=utf-8",
    )
    resposta.headers["Content-Disposition"] = 'attachment; filename="meus-dados-drop.json"'
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


@bp.delete("/conta")
def excluir_conta() -> Response:
    """Exclui a conta (LGPD art. 18, VI), pedindo a senha de novo.

    - pedidos aguardando pagamento são cancelados e o estoque volta;
    - endereços e favoritos são apagados; todas as sessões caem;
    - nome, e-mail e senha da conta são substituídos (anonimização): o e-mail
      fica livre para um cadastro novo;
    - **pedidos pagos ficam**, com os dados de entrega e cobrança, porque a
      loja é obrigada a guardá-los (obrigação legal e fiscal, LGPD art. 16, I).
    """
    usuario, session = usuario_atual(), db.session
    dados = corpo(ExclusaoDeContaIn)
    if usuario.role is Role.ADMIN:
        raise ErroHttp(403, "a conta de administração não é excluída por aqui")
    if not get_hasher().verificar(dados.senha, usuario.password_hash):
        raise ErroHttp(401, "senha incorreta")

    pendentes = session.scalars(
        select(Order).where(Order.user_id == usuario.id, Order.status == OrderStatus.PENDING)
    ).all()
    for pedido in pendentes:
        servico_checkout.desistir(session, pedido)

    usuario_id = usuario.id
    session.execute(delete(AddressRow).where(AddressRow.user_id == usuario_id))
    session.execute(delete(FavoriteRow).where(FavoriteRow.user_id == usuario_id))
    session.execute(
        update(RefreshTokenRow)
        .where(RefreshTokenRow.user_id == usuario_id, RefreshTokenRow.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    conta = session.get(User, usuario_id, populate_existing=True)
    assert conta is not None
    conta.email = f"excluida-{usuario_id}-{secrets.token_hex(4)}@conta-excluida.invalid"
    conta.name = "Conta excluída"
    conta.password_hash = get_hasher().hash(secrets.token_urlsafe(32))
    conta.active = False
    session.commit()

    resposta = sem_conteudo()
    resposta.delete_cookie("drop_refresh", path="/api/auth", httponly=True, samesite="Strict")
    return resposta
