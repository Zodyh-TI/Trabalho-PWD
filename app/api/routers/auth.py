"""Cadastro, login, renovação e logout.

    POST /api/auth/register    cria a conta e já entra
    POST /api/auth/login       entra
    POST /api/auth/refresh     troca o refresh por um par novo
    POST /api/auth/logout      sai deste aparelho
    GET  /api/auth/me          quem sou eu
    GET  /api/auth/me/orders   meus pedidos

**Onde cada token viaja.** O access sai no corpo da resposta e o front o
guarda em memória; o refresh sai em cookie `HttpOnly` e o JavaScript nunca o
vê.

- *access em cookie* pegaria carona automática em toda requisição para a
  origem — a definição de CSRF;
- *refresh no `localStorage`* seria legível por qualquer script injetado.
  Num XSS, o que vaza é o token de quinze minutos, não a chave de trinta dias.

O cookie ainda leva `Path=/api/auth`: ele não tem o que fazer no resto da
API, e o que não viaja não vaza em log de proxy.
"""

from __future__ import annotations

from datetime import UTC, datetime

from flask import Blueprint, Response, request
from sqlalchemy import func, select

from app.api.deps import get_cofre, get_freio, get_hasher, get_validade, usuario_atual
from app.api.http import ErroHttp, corpo, json
from app.api.schemas import CadastroIn, LoginIn, PedidoResumoOut, SessaoOut, UsuarioOut
from app.config import Settings, get_settings
from app.domain.identity import (
    EmailInvalidoError,
    SenhaFracaError,
    TokenInvalidoError,
    normalizar_email,
)
from app.domain.money import Money
from app.infra.db import db
from app.infra.models import Order, OrderItem, User
from app.infra.tentativas import RegistroDeTentativas
from app.services import identity as servico

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

#: O nome do cookie do refresh.
COOKIE_REFRESH = "drop_refresh"

#: Escopo do cookie. Todo endpoint que usa o refresh está aqui dentro.
COOKIE_PATH = "/api/auth"


def _gravar_cookie(resposta: Response, refresh: str, settings: Settings) -> None:
    resposta.set_cookie(
        COOKIE_REFRESH,
        refresh,
        max_age=settings.refresh_ttl_days * 24 * 3600,
        path=COOKIE_PATH,
        httponly=True,
        # `Strict`: o refresh só é usado por `fetch` da própria origem. `Lax`
        # deixaria a credencial de trinta dias viajar em navegação vinda de fora.
        samesite="Strict",
        # Desligado no padrão porque desenvolvimento é `http://127.0.0.1`, e um
        # cookie `Secure` ali não é gravado. Ligar junto com o HTTPS.
        secure=settings.cookie_secure,
    )


def _apagar_cookie(resposta: Response, settings: Settings) -> None:
    # Os atributos precisam bater com os da gravação — `path` e `samesite`
    # inclusive —, senão o navegador entende que é outro cookie e mantém o antigo.
    resposta.delete_cookie(
        COOKIE_REFRESH,
        path=COOKIE_PATH,
        httponly=True,
        samesite="Strict",
        secure=settings.cookie_secure,
    )


def _usuario_out(usuario: User) -> UsuarioOut:
    return UsuarioOut(
        nome=usuario.name,
        email=usuario.email,
        papel=usuario.role,
        criado_em=usuario.created_at,
    )


def _sessao(par: servico.ParDeTokens, status: int = 200) -> Response:
    resposta = json(
        SessaoOut(
            access_token=par.access,
            expires_in=par.expira_em_segundos,
            usuario=_usuario_out(par.usuario),
        ),
        status=status,
    )
    _gravar_cookie(resposta, par.refresh, get_settings())
    return resposta


def _origem() -> str:
    """O IP de quem chama, para o freio.

    `request.remote_addr`, e não o `X-Forwarded-For` lido na mão: cabeçalho é
    escrito pelo cliente, e um freio que confia nele o atacante desliga
    trocando uma string. Atrás de proxy quem preenche o IP real é o
    `ProxyFix` (ver `create_app`), configurado para confiar só no proxy.
    """
    return request.remote_addr or "desconhecido"


def _travar_se_bloqueado(freio: RegistroDeTentativas, chaves: list[str], agora: datetime) -> None:
    bloqueio = freio.bloqueio(chaves, agora)
    if bloqueio is None:
        return
    raise ErroHttp(
        429,
        f"muitas tentativas — tente de novo em {bloqueio.faltam}s",
        # Cliente educado obedece o Retry-After; quem insiste continua tomando 429.
        {"Retry-After": str(bloqueio.faltam)},
    )


@bp.post("/register")
def cadastrar() -> Response:
    """Cria a conta e já devolve a sessão.

    O freio aqui é **só por IP**: o e-mail do cadastro é escolhido por quem
    chama, então contar por ele não freia nada. O que se limita é varrer a
    base perguntando quais e-mails já têm conta, que o 409 responde.
    """
    dados = corpo(CadastroIn)
    agora = datetime.now(UTC)
    freio = get_freio()
    chave = [f"cadastro:{_origem()}"]
    _travar_se_bloqueado(freio, chave, agora)

    try:
        par = servico.registrar(
            db.session,
            get_hasher(),
            get_cofre(),
            nome=dados.nome,
            email=str(dados.email),
            senha=dados.senha,
            validade=get_validade(),
            agora=agora,
        )
    except servico.EmailEmUsoError as erro:
        freio.registrar_falha(chave, agora)
        raise ErroHttp(409, str(erro)) from erro
    except (SenhaFracaError, EmailInvalidoError) as erro:
        raise ErroHttp(422, str(erro)) from erro

    return _sessao(par, status=201)


@bp.post("/login")
def entrar() -> Response:
    """Entra, ou recusa sem contar por quê.

    Duas chaves no freio, e as duas precisam liberar: o e-mail impede mil
    senhas contra uma conta, o IP impede uma senha contra mil contas.
    """
    dados = corpo(LoginIn)
    agora = datetime.now(UTC)
    try:
        email = normalizar_email(str(dados.email))
    except EmailInvalidoError as erro:
        raise ErroHttp(422, str(erro)) from erro

    freio = get_freio()
    chaves = [f"login:{email}", f"ip:{_origem()}"]
    _travar_se_bloqueado(freio, chaves, agora)

    try:
        par = servico.autenticar(
            db.session,
            get_hasher(),
            get_cofre(),
            email=email,
            senha=dados.senha,
            validade=get_validade(),
            agora=agora,
        )
    except servico.CredenciaisInvalidasError as erro:
        freio.registrar_falha(chaves, agora)
        raise ErroHttp(401, str(erro), {"WWW-Authenticate": "Bearer"}) from erro

    # Só a chave da conta: limpar também a do IP deixava quem tem uma conta
    # própria intercalar logins certos e testar uma senha em mil contas alheias
    # sem nunca chegar ao limite por IP.
    freio.limpar([f"login:{email}"])
    return _sessao(par)


@bp.post("/refresh")
def renovar() -> Response:
    """Troca o refresh por um par novo. É também o bootstrap da sessão.

    A página recarrega e o access, que morava em memória, some. O front
    chama este endpoint na abertura: o cookie viaja sozinho e a sessão volta.
    Reúso de token derruba a família e responde 401, igual a token inválido.
    """
    settings = get_settings()
    refresh = request.cookies.get(COOKIE_REFRESH)
    if not refresh:
        raise ErroHttp(401, "não há sessão para renovar", {"WWW-Authenticate": "Bearer"})

    try:
        par = servico.renovar(
            db.session, get_cofre(), refresh_token=refresh, validade=get_validade()
        )
    except (TokenInvalidoError, servico.ReusoDeTokenError):
        # O cookie morto sai junto com a recusa; senão o navegador tentaria
        # renovar com ele a cada abertura de página, para sempre.
        resposta = json({"detail": "sessão expirada, entre de novo"}, status=401)
        resposta.headers["WWW-Authenticate"] = "Bearer"
        _apagar_cookie(resposta, settings)
        return resposta

    return _sessao(par)


@bp.post("/logout")
def sair() -> Response:
    """Sai deste aparelho. Sempre 204, mesmo sem cookie: quem clicou em sair
    precisa ter saído, e sem cookie já não havia sessão."""
    refresh = request.cookies.get(COOKIE_REFRESH)
    if refresh:
        servico.encerrar(db.session, get_cofre(), refresh_token=refresh)
    resposta = Response(status=204)
    _apagar_cookie(resposta, get_settings())
    return resposta


@bp.get("/me")
def eu() -> Response:
    return json(_usuario_out(usuario_atual()))


@bp.get("/me/orders")
def meus_pedidos() -> Response:
    """Os pedidos desta conta, do mais novo para o mais velho.

    A contagem de itens sai de um `GROUP BY` na mesma consulta, e não de
    carregar as linhas de cada pedido só para medir a lista.
    """
    usuario = usuario_atual()
    itens = func.count(OrderItem.id)
    linhas = db.session.execute(
        select(Order, itens)
        .outerjoin(OrderItem, OrderItem.order_id == Order.id)
        .where(Order.user_id == usuario.id)
        .group_by(Order.id)
        .order_by(Order.created_at.desc())
        .limit(50)
    )
    return json(
        [
            PedidoResumoOut(
                number=pedido.number,
                status=pedido.status,
                total=Money(pedido.total_cents).as_decimal,
                created_at=pedido.created_at,
                itens=quantos,
            )
            for pedido, quantos in linhas.all()
        ]
    )
