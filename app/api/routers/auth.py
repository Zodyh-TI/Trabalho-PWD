"""Cadastro, login, renovação e logout.

    POST /api/auth/register    cria a conta e já entra
    POST /api/auth/login       entra
    POST /api/auth/refresh     troca o refresh por um par novo
    POST /api/auth/logout      sai deste aparelho
    GET  /api/auth/me          quem sou eu
    GET  /api/auth/me/orders   meus pedidos

**Onde cada token viaja, que é a decisão de desenho desta fase.** O access
sai no corpo da resposta e o front o guarda em memória; o refresh sai em
cookie `HttpOnly` e o JavaScript nunca o vê.

A escolha é sobre quais ataques cada um aceita:

- *access em cookie* pegaria carona automática em toda requisição para a
  origem — que é a definição de CSRF, e obrigaria a inventar token
  anti-CSRF para resolver um problema que não precisava existir;
- *refresh no `localStorage`* seria legível por qualquer script injetado.
  Toda loja tem um XSS um dia; quando tiver, o que vaza é o token de quinze
  minutos e não a chave de trinta dias.

O cookie ainda leva `Path=/api/auth`: ele não tem o que fazer no resto da
API, e o que não viaja não vaza em log de proxy.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from sqlalchemy import func, select

from app.api.deps import (
    CofreDep,
    FreioDep,
    HasherDep,
    SessionDep,
    SettingsDep,
    UsuarioDep,
    ValidadeDep,
)
from app.api.schemas import (
    CadastroIn,
    LoginIn,
    PedidoResumoOut,
    SessaoOut,
    UsuarioOut,
)
from app.config import Settings
from app.domain.identity import (
    EmailInvalidoError,
    SenhaFracaError,
    TokenInvalidoError,
    normalizar_email,
)
from app.domain.money import Money
from app.infra.models import Order, OrderItem, User
from app.services import identity as servico

router = APIRouter(prefix="/api/auth", tags=["identidade"])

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
        # `Strict` e não `Lax`: o refresh só é usado por `fetch` da própria
        # origem, e `fetch` mesmo-site manda o cookie nos dois modos. `Lax`
        # existe para sobreviver a navegação vinda de fora — clicar num link
        # de outro site e chegar logado — e essa é justamente a carona que
        # não queremos dar a uma credencial de trinta dias.
        samesite="strict",
        # Desligado no padrão porque desenvolvimento é `http://127.0.0.1`, e
        # um cookie `Secure` ali não é gravado: o login pareceria quebrado
        # sem erro nenhum na tela. Ligar junto com o HTTPS.
        secure=settings.cookie_secure,
    )


def _cabecalho_que_apaga_o_cookie(settings: Settings) -> dict[str, str]:
    """O `Set-Cookie` de remoção, pronto para ir junto de um 401.

    Existe porque `HTTPException` **descarta** o `Response` injetado no
    endpoint: quem lança a exceção produz outra resposta, e o cookie apagado
    ali não chega ao navegador. O defeito é mudo — o cliente continua com um
    refresh morto no bolso e tenta renovar a cada abertura de página, para
    sempre. Então o cabeçalho é montado num molde e viaja dentro da própria
    exceção.
    """
    molde = Response()
    _apagar_cookie(molde, settings)
    return {
        "WWW-Authenticate": "Bearer",
        "set-cookie": molde.headers["set-cookie"],
    }


def _apagar_cookie(resposta: Response, settings: Settings) -> None:
    # Os atributos precisam bater com os da gravação — `path` e `samesite`
    # inclusive. Cookie apagado com `path` diferente não é o mesmo cookie, e
    # o navegador simplesmente mantém o antigo.
    resposta.delete_cookie(
        COOKIE_REFRESH,
        path=COOKIE_PATH,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
    )


def _saida(par: servico.ParDeTokens) -> SessaoOut:
    return SessaoOut(
        access_token=par.access,
        expires_in=par.expira_em_segundos,
        usuario=_usuario_out(par.usuario),
    )


def _usuario_out(usuario: User) -> UsuarioOut:
    return UsuarioOut(
        nome=usuario.name,
        email=usuario.email,
        papel=usuario.role,
        criado_em=usuario.created_at,
    )


def _origem(request: Request) -> str:
    """O IP de quem chama, para o freio.

    `request.client.host`, e não o `X-Forwarded-For` lido na mão: cabeçalho
    é escrito pelo cliente, e um freio que confia nele é um freio que o
    atacante desliga trocando uma string. Atrás de proxy, o jeito certo é
    subir o uvicorn com `--proxy-headers`, que preenche `client` a partir de
    uma lista de proxies confiáveis — configuração de infraestrutura, não
    `if` no router.
    """
    return request.client.host if request.client else "desconhecido"


def _travar_se_bloqueado(freio: FreioDep, chaves: list[str], agora: datetime) -> None:
    bloqueio = freio.bloqueio(chaves, agora)
    if bloqueio is None:
        return
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"muitas tentativas — tente de novo em {bloqueio.faltam}s",
        # O cabeçalho é o que separa um freio de uma parede: cliente
        # educado obedece, e quem insiste continua tomando 429.
        headers={"Retry-After": str(bloqueio.faltam)},
    )


@router.post("/register", response_model=SessaoOut, status_code=status.HTTP_201_CREATED)
async def cadastrar(
    dados: CadastroIn,
    request: Request,
    resposta: Response,
    session: SessionDep,
    hasher: HasherDep,
    cofre: CofreDep,
    validade: ValidadeDep,
    freio: FreioDep,
    settings: SettingsDep,
) -> SessaoOut:
    """Cria a conta e já devolve a sessão.

    O freio aqui é **só por IP**, e não por e-mail: o e-mail do cadastro é
    escolhido por quem chama, então contar tentativas por ele não freia nada.
    O que se está limitando é outra coisa — varrer a base perguntando quais
    e-mails já têm conta, que o 409 abaixo responde.

    Esse 409 é uma concessão consciente: ele confirma que o e-mail existe. A
    alternativa honesta é responder 201 sempre e mandar um e-mail dizendo "já
    havia conta aqui", que exige verificação de e-mail funcionando — fluxo que
    esta loja não tem. Então fica o 409, com o freio limitando a varredura, e
    esta nota para ninguém achar que passou despercebido.
    """
    agora = datetime.now(UTC)
    chave = [f"cadastro:{_origem(request)}"]
    _travar_se_bloqueado(freio, chave, agora)

    try:
        par = await servico.registrar(
            session,
            hasher,
            cofre,
            nome=dados.nome,
            email=str(dados.email),
            senha=dados.senha,
            validade=validade,
            agora=agora,
        )
    except servico.EmailEmUsoError as erro:
        freio.registrar_falha(chave, agora)
        raise HTTPException(status.HTTP_409_CONFLICT, str(erro)) from erro
    except (SenhaFracaError, EmailInvalidoError) as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(erro)) from erro

    _gravar_cookie(resposta, par.refresh, settings)
    return _saida(par)


@router.post("/login", response_model=SessaoOut)
async def entrar(
    dados: LoginIn,
    request: Request,
    resposta: Response,
    session: SessionDep,
    hasher: HasherDep,
    cofre: CofreDep,
    validade: ValidadeDep,
    freio: FreioDep,
    settings: SettingsDep,
) -> SessaoOut:
    """Entra, ou recusa sem contar por quê.

    Duas chaves no freio, e as duas precisam liberar: o e-mail impede mil
    senhas contra uma conta, o IP impede uma senha contra mil contas. Só a
    primeira deixaria passar o ataque que realmente acontece hoje — lista de
    senhas vazadas testada uma vez em cada e-mail.
    """
    agora = datetime.now(UTC)
    try:
        email = normalizar_email(str(dados.email))
    except EmailInvalidoError as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(erro)) from erro

    chaves = [f"login:{email}", f"ip:{_origem(request)}"]
    _travar_se_bloqueado(freio, chaves, agora)

    try:
        par = await servico.autenticar(
            session,
            hasher,
            cofre,
            email=email,
            senha=dados.senha,
            validade=validade,
            agora=agora,
        )
    except servico.CredenciaisInvalidasError as erro:
        freio.registrar_falha(chaves, agora)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            str(erro),
            headers={"WWW-Authenticate": "Bearer"},
        ) from erro

    freio.limpar(chaves)
    _gravar_cookie(resposta, par.refresh, settings)
    return _saida(par)


@router.post("/refresh", response_model=SessaoOut)
async def renovar(
    resposta: Response,
    session: SessionDep,
    cofre: CofreDep,
    validade: ValidadeDep,
    settings: SettingsDep,
    drop_refresh: Annotated[str | None, Cookie()] = None,
) -> SessaoOut:
    """Troca o refresh por um par novo. É também o bootstrap da sessão.

    A página recarrega e o access, que morava em memória, some junto. Em vez
    de mostrar tela de login para quem está logado, o front chama este
    endpoint na abertura: o cookie viaja sozinho e a sessão volta.

    Reúso de token derruba a família e responde 401, igual a qualquer token
    inválido — a tela não precisa saber a diferença, e contá-la avisaria a
    quem copiou que a cópia foi percebida.
    """
    if not drop_refresh:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "não há sessão para renovar",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        par = await servico.renovar(
            session, cofre, refresh_token=drop_refresh, validade=validade
        )
    except (TokenInvalidoError, servico.ReusoDeTokenError) as erro:
        # O cookie morre junto com a recusa, e o cabeçalho vai dentro da
        # exceção — ver `_cabecalho_que_apaga_o_cookie`.
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "sessão expirada, entre de novo",
            headers=_cabecalho_que_apaga_o_cookie(settings),
        ) from erro

    _gravar_cookie(resposta, par.refresh, settings)
    return _saida(par)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def sair(
    resposta: Response,
    session: SessionDep,
    cofre: CofreDep,
    settings: SettingsDep,
    drop_refresh: Annotated[str | None, Cookie()] = None,
) -> Response:
    """Sai deste aparelho. Sempre 204, mesmo sem cookie.

    Logout que responde erro é o pior tipo de erro: a pessoa clicou para
    sair, e o que ela precisa é ter saído. Sem cookie, já não havia sessão —
    o resultado pedido já é o estado atual.
    """
    if drop_refresh:
        await servico.encerrar(session, cofre, refresh_token=drop_refresh)
    _apagar_cookie(resposta, settings)
    resposta.status_code = status.HTTP_204_NO_CONTENT
    return resposta


@router.get("/me", response_model=UsuarioOut)
async def eu(usuario: UsuarioDep) -> UsuarioOut:
    return _usuario_out(usuario)


@router.get("/me/orders", response_model=list[PedidoResumoOut])
async def meus_pedidos(usuario: UsuarioDep, session: SessionDep) -> list[PedidoResumoOut]:
    """Os pedidos desta conta, do mais novo para o mais velho.

    A contagem de itens sai de um `GROUP BY` na mesma consulta, e não de
    carregar as linhas de cada pedido para medir o tamanho da lista: cinco
    pedidos de quatro itens custariam seis viagens ao banco para desenhar
    cinco linhas de tela.
    """
    itens = func.count(OrderItem.id)
    linhas = await session.execute(
        select(Order, itens)
        .outerjoin(OrderItem, OrderItem.order_id == Order.id)
        .where(Order.user_id == usuario.id)
        .group_by(Order.id)
        .order_by(Order.created_at.desc())
        .limit(50)
    )
    return [
        PedidoResumoOut(
            number=pedido.number,
            status=pedido.status,
            total=Money(pedido.total_cents).as_decimal,
            created_at=pedido.created_at,
            itens=quantos,
        )
        for pedido, quantos in linhas.all()
    ]
