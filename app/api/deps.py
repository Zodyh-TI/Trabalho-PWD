"""Dependências compartilhadas dos routers.

`Annotated` em vez de `Depends` no valor default: o default é avaliado uma vez
na importação do módulo, então injeção ali é armadilha fora do FastAPI — e o
alias deixa a assinatura tipada de verdade para o mypy.
"""

from __future__ import annotations

from datetime import timedelta
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Path, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.domain.identity import (
    Cofre,
    HashDeSenha,
    PoliticaDeTentativas,
    Role,
    TokenInvalidoError,
)
from app.domain.mail import EmailSender
from app.infra.db import get_session
from app.infra.mail import construir_sender
from app.infra.models import Order, User
from app.infra.security import construir_cofre, construir_hasher
from app.infra.tentativas import RegistroDeTentativas
from app.services import checkout as servico_checkout
from app.services.identity import Validade, usuario_do_access

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_email_sender() -> EmailSender:
    """O adaptador de e-mail do processo.

    Dependency e não import direto para o teste poder trocar por
    `MemoriaSender` com `dependency_overrides` — a mesma saída usada para a
    sessão de banco. Sem isso, provar que o comprovante sai com o total certo
    exigiria rede.
    """
    settings = get_settings()
    return construir_sender(
        api_key=settings.resend_api_key,
        remetente=settings.mail_from,
        pasta_de_saida=settings.mail_outbox,
    )


EmailSenderDep = Annotated[EmailSender, Depends(get_email_sender)]


# --------------------------------------------------------------- identidade

#: O esquema declarado para a documentação. `auto_error=False` porque há
#: endpoint que aceita visitante: com o erro automático ligado, a ausência de
#: cabeçalho viraria 403 antes de o router ter chance de dizer que tudo bem
#: não estar logado.
bearer = HTTPBearer(auto_error=False, description="Access token da Fase 2")

CredencialDep = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


@lru_cache
def get_hasher() -> HashDeSenha:
    """O hasher do processo, construído uma vez.

    `lru_cache` não é microotimização: o `Argon2Hasher` calcula na construção
    o hash-isca que iguala o tempo do login sem usuário. Construir um a cada
    requisição pagaria esse custo de novo em toda chamada.

    É também a costura que o teste usa: `dependency_overrides` troca por um
    argon2 de custo baixo, porque 200 testes hashando com o parâmetro de
    produção somariam minutos de espera para provar regra que não é sobre o
    custo do KDF.
    """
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


HasherDep = Annotated[HashDeSenha, Depends(get_hasher)]
CofreDep = Annotated[Cofre, Depends(get_cofre)]
FreioDep = Annotated[RegistroDeTentativas, Depends(get_freio)]
ValidadeDep = Annotated[Validade, Depends(get_validade)]


def _nao_autenticado(detalhe: str) -> HTTPException:
    # `WWW-Authenticate` não é formalidade: é o que diz ao cliente que a
    # recusa é por falta de credencial e não por falta de permissão — a
    # diferença entre "entre" e "não adianta entrar".
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detalhe,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def usuario_opcional(
    session: SessionDep,
    cofre: CofreDep,
    credencial: CredencialDep,
) -> User | None:
    """O usuário logado, ou `None` — sem recusar ninguém.

    É o que o checkout usa. Comprar sem conta continua sendo o caminho
    principal da loja, e um token vencido no meio de uma compra não pode
    transformar a finalização em erro: o pedido sai como de convidado, que é
    exatamente o que aconteceria se a pessoa nunca tivesse entrado.
    """
    if credencial is None:
        return None
    try:
        return await usuario_do_access(session, cofre, credencial.credentials)
    except TokenInvalidoError:
        return None


async def usuario_atual(
    session: SessionDep,
    cofre: CofreDep,
    credencial: CredencialDep,
) -> User:
    """O usuário logado, ou 401."""
    if credencial is None:
        raise _nao_autenticado("faça login para continuar")
    try:
        return await usuario_do_access(session, cofre, credencial.credentials)
    except TokenInvalidoError as erro:
        raise _nao_autenticado("sessão expirada, entre de novo") from erro


UsuarioDep = Annotated[User, Depends(usuario_atual)]
UsuarioOpcionalDep = Annotated[User | None, Depends(usuario_opcional)]


async def admin_atual(usuario: UsuarioDep) -> User:
    """Administrador, ou 403.

    403 e não 401: o cliente logado **está** autenticado, e mandá-lo para a
    tela de login seria a resposta errada para uma pergunta que ele já
    respondeu. Quem lê o status decide entre "entre" e "não é para você".
    """
    if usuario.role is not Role.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="área restrita à administração",
        )
    return usuario


AdminDep = Annotated[User, Depends(admin_atual)]


# ------------------------------------------------------------ dono do dado


async def pedido_do_usuario(
    numero: Annotated[str, Path(description="Número do pedido, ex.: DRP-2611-248315")],
    usuario: UsuarioDep,
    session: SessionDep,
) -> Order:
    """O pedido da URL, **se for de quem pediu**. Senão, 404.

    É a única porta de entrada para toda rota `/orders/{numero}/...`. Antes
    dela, saber (ou adivinhar) o número bastava para ver nome, endereço e
    disparar pagamento — a falha clássica de IDOR: o ID vem da URL e
    ninguém confere de quem ele é.

    404 e não 403 de propósito: 403 diria "esse pedido existe, só não é
    seu", e isso já é informação para quem está varrendo números. Para quem
    não é dono, o pedido simplesmente não existe. O administrador passa.
    """
    pedido = await servico_checkout.buscar_pedido(session, numero)
    if pedido is None or (usuario.role is not Role.ADMIN and pedido.user_id != usuario.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Pedido não encontrado")
    return pedido


PedidoDoUsuarioDep = Annotated[Order, Depends(pedido_do_usuario)]
