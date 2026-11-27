"""O que os blueprints compartilham: quem está logado, de quem é o pedido,
e os objetos de longa vida do processo (hasher, cofre de tokens, freio).

Cada função é chamada dentro da rota que precisa dela. O usuário da
requisição fica guardado em `flask.g`, então pedir duas vezes não consulta o
banco duas vezes.
"""

from __future__ import annotations

from datetime import timedelta
from functools import lru_cache

from flask import g, request

from app.api.http import ErroHttp
from app.config import get_settings
from app.domain.identity import (
    Cofre,
    HashDeSenha,
    PoliticaDeTentativas,
    Role,
    TokenInvalidoError,
)
from app.domain.mail import EmailSender
from app.infra.db import db
from app.infra.mail import construir_sender
from app.infra.models import Order, User
from app.infra.security import construir_cofre, construir_hasher
from app.infra.tentativas import RegistroDeTentativas
from app.services import checkout as servico_checkout
from app.services.identity import Validade, usuario_do_access

# ------------------------------------------------------- objetos do processo

#: Trocável pelos testes (ex.: um `MemoriaSender` para conferir o comprovante).
_sender_substituto: EmailSender | None = None


def get_email_sender() -> EmailSender:
    if _sender_substituto is not None:
        return _sender_substituto
    settings = get_settings()
    return construir_sender(
        api_key=settings.resend_api_key,
        remetente=settings.mail_from,
        pasta_de_saida=settings.mail_outbox,
    )


@lru_cache
def get_hasher() -> HashDeSenha:
    """Construído uma vez: o argon2 calcula na construção o hash-isca que iguala
    o tempo do login sem usuário, e esse custo não deve se repetir a cada
    requisição."""
    return construir_hasher()


@lru_cache
def get_cofre() -> Cofre:
    settings = get_settings()
    return construir_cofre(settings.jwt_secret, settings.debug)


@lru_cache
def get_freio() -> RegistroDeTentativas:
    """O freio de login. Um por processo — ver `app/infra/tentativas.py`."""
    settings = get_settings()
    return RegistroDeTentativas(
        PoliticaDeTentativas(
            limite=settings.login_limite,
            janela=timedelta(seconds=settings.login_janela_segundos),
        )
    )


def get_validade() -> Validade:
    settings = get_settings()
    return Validade(
        access_segundos=settings.access_ttl_seconds,
        refresh_dias=settings.refresh_ttl_days,
    )


# ---------------------------------------------------------------- identidade


def _nao_autenticado(detalhe: str) -> ErroHttp:
    # `WWW-Authenticate` diz ao cliente que a recusa é por falta de credencial
    # e não por falta de permissão — a diferença entre "entre" e "não adianta".
    return ErroHttp(401, detalhe, {"WWW-Authenticate": "Bearer"})


def _token_do_cabecalho() -> str | None:
    cabecalho = request.headers.get("Authorization", "")
    tipo, _, token = cabecalho.partition(" ")
    if tipo.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def usuario_opcional() -> User | None:
    """O usuário logado, ou `None` — sem recusar ninguém."""
    if "usuario" in g:
        return g.usuario
    token = _token_do_cabecalho()
    usuario: User | None = None
    if token is not None:
        try:
            usuario = usuario_do_access(db.session, get_cofre(), token)
        except TokenInvalidoError:
            usuario = None
    g.usuario = usuario
    return usuario


def usuario_atual() -> User:
    """O usuário logado, ou 401."""
    token = _token_do_cabecalho()
    if token is None:
        raise _nao_autenticado("faça login para continuar")
    if g.get("usuario") is not None:
        return g.usuario
    try:
        usuario = usuario_do_access(db.session, get_cofre(), token)
    except TokenInvalidoError as erro:
        raise _nao_autenticado("sessão expirada, entre de novo") from erro
    g.usuario = usuario
    return usuario


def admin_atual() -> User:
    """Administrador, ou 403. 403 e não 401: quem está logado já respondeu
    "quem é você"; o que falta é permissão."""
    usuario = usuario_atual()
    if usuario.role is not Role.ADMIN:
        raise ErroHttp(403, "área restrita à administração")
    return usuario


# ------------------------------------------------------------ dono do dado


def pedido_do_usuario(numero: str) -> Order:
    """O pedido da URL, **se for de quem pediu**. Senão, 404.

    É a única porta de entrada para toda rota `/orders/<numero>/...`. Antes
    dela, saber (ou adivinhar) o número bastava para ver nome, endereço e
    disparar pagamento — a falha clássica de IDOR.

    404 e não 403 de propósito: 403 diria "esse pedido existe, só não é
    seu". Para quem não é dono, o pedido simplesmente não existe. O
    administrador passa.
    """
    usuario = usuario_atual()
    pedido = servico_checkout.buscar_pedido(db.session, numero)
    if pedido is None or (usuario.role is not Role.ADMIN and pedido.user_id != usuario.id):
        raise ErroHttp(404, "Pedido não encontrado")
    return pedido
