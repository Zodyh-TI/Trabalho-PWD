"""Cadastro, login, rotação de refresh e logout.

As quatro regras que esta camada existe para garantir:

1. **A senha nunca sai daqui em claro.** Entra, vira hash, some.
2. **Login não conta segredo.** E-mail que não existe, senha errada e conta
   desativada produzem a mesma resposta e custam o mesmo tempo.
3. **Refresh usado é refresh aposentado.** Cada renovação emite um token novo
   e mata o anterior — e um token morto que reaparece derruba a família
   inteira, porque a única explicação para ele reaparecer é cópia.
4. **Nada de estado de sessão no servidor além da lista de revogação.** O
   access token se basta; o refresh tem linha no banco porque precisa morrer
   sob comando.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.identity import (
    Claims,
    Cofre,
    HashDeSenha,
    Role,
    TipoDeToken,
    TokenInvalidoError,
    normalizar_email,
    validar_senha,
)
from app.infra.db import travar
from app.infra.models import RefreshTokenRow, User
from app.infra.security import novo_jti


class EmailEmUsoError(Exception):
    """Já existe conta com este e-mail."""


class CredenciaisInvalidasError(Exception):
    """E-mail desconhecido, senha errada ou conta desativada.

    Um erro para os três casos, e isso é a regra 2 em forma de código. Separar
    em `UsuarioNaoEncontradoError` e `SenhaErradaError` seria mais expressivo
    para quem lê, e transformaria a tela de login num verificador de quais
    e-mails têm conta nesta loja — que é a primeira coisa que se coleta antes
    de um ataque de credencial reaproveitada.
    """


class ReusoDeTokenError(Exception):
    """Um refresh já aposentado voltou a ser apresentado.

    Não é erro de cliente distraído: token rotacionado só reaparece se
    alguém guardou uma cópia. Quem chama responde 401 como em qualquer token
    inválido — mas o efeito colateral é grande, e está em `renovar`.
    """


@dataclass(frozen=True, slots=True)
class ParDeTokens:
    """O que sai de um login bem-sucedido."""

    access: str
    refresh: str
    expira_em_segundos: int
    usuario: User


@dataclass(frozen=True, slots=True)
class Validade:
    """Quanto tempo cada token vive. Vem das settings, não de constante aqui."""

    access_segundos: int
    refresh_dias: int


# ------------------------------------------------------------------ emissão


def _emitir_par(
    session: Session,
    cofre: Cofre,
    usuario: User,
    validade: Validade,
    agora: datetime,
    familia: str,
) -> ParDeTokens:
    """Assina o par e grava a linha do refresh. **Não** dá commit.

    Quem chama decide o momento do commit porque as três entradas (cadastro,
    login e renovação) têm outras escritas na mesma transação — e um commit
    no meio deixaria, por exemplo, o token novo gravado com o antigo ainda
    vivo.
    """
    jti_refresh = novo_jti()
    validade_refresh = agora + timedelta(days=validade.refresh_dias)

    access = cofre.emitir(
        Claims(
            usuario_id=usuario.id,
            papel=usuario.role,
            tipo=TipoDeToken.ACCESS,
            jti=novo_jti(),
            emitido_em=agora,
            expira_em=agora + timedelta(seconds=validade.access_segundos),
        )
    )
    refresh = cofre.emitir(
        Claims(
            usuario_id=usuario.id,
            papel=usuario.role,
            tipo=TipoDeToken.REFRESH,
            jti=jti_refresh,
            emitido_em=agora,
            expira_em=validade_refresh,
            familia=familia,
        )
    )
    session.add(
        RefreshTokenRow(
            jti=jti_refresh,
            user_id=usuario.id,
            family=familia,
            issued_at=agora,
            expires_at=validade_refresh,
        )
    )
    _podar_expirados(session, usuario.id, agora)
    return ParDeTokens(
        access=access,
        refresh=refresh,
        expira_em_segundos=validade.access_segundos,
        usuario=usuario,
    )


def _podar_expirados(session: Session, usuario_id: int, agora: datetime) -> None:
    """Apaga os refresh desta conta que já venceram.

    Sem isto a tabela cresce para sempre: cada login e cada renovação
    acrescentam uma linha, e nada nunca sai. É poda oportunista em vez de
    job — roda no momento em que já se está escrevendo na tabela, e o
    conjunto é pequeno porque é por usuário.

    **Só os expirados.** Linha revogada mas ainda dentro do prazo fica, e
    isso é a regra e não o descuido: é exatamente ela que faz a detecção de
    reúso funcionar. Apagar junto seria apagar a memória do caso que a
    detecção existe para pegar — o token copiado voltaria a ser apenas
    "desconhecido".
    """
    session.execute(
        delete(RefreshTokenRow).where(
            RefreshTokenRow.user_id == usuario_id,
            RefreshTokenRow.expires_at <= agora,
        )
    )


def nova_familia() -> str:
    """Uma corrente de renovações começa aqui: um login, uma família."""
    return uuid.uuid4().hex


# ------------------------------------------------------------------ cadastro


def registrar(
    session: Session,
    hasher: HashDeSenha,
    cofre: Cofre,
    *,
    nome: str,
    email: str,
    senha: str,
    validade: Validade,
    agora: datetime | None = None,
    papel: Role = Role.CLIENTE,
) -> ParDeTokens:
    """Cria a conta e já devolve o par de tokens.

    Entrar automaticamente depois do cadastro não é comodidade: mandar
    alguém digitar de novo a senha que acabou de escolher é o passo em que se
    perde gente, e não protege de nada — quem cadastrou provou que sabe a
    senha no formulário anterior.

    `papel` é parâmetro com padrão de cliente, e **não** vem do corpo da
    requisição em lugar nenhum. É o `scripts/criar_admin.py` que passa outro
    valor. Se viesse do JSON, criar administrador seria uma linha a mais no
    `curl` de qualquer um.
    """
    agora = agora or datetime.now(UTC)
    email = normalizar_email(email)
    validar_senha(senha)

    nome = nome.strip()
    if not nome:
        raise ValueError("informe seu nome")

    usuario = User(
        email=email,
        name=nome,
        password_hash=hasher.hash(senha),
        role=papel,
        created_at=agora,
        last_login_at=agora,
    )
    session.add(usuario)
    try:
        # O flush é o que faz o UNIQUE falar. Um `SELECT ... WHERE email = ?`
        # antes do INSERT responderia a mesma pergunta e mentiria sob
        # concorrência: entre a consulta e a gravação cabe o segundo cadastro.
        session.flush()
    except IntegrityError as erro:
        session.rollback()
        raise EmailEmUsoError("já existe uma conta com este e-mail") from erro

    par = _emitir_par(session, cofre, usuario, validade, agora, nova_familia())
    session.commit()
    return par


# --------------------------------------------------------------------- login


def autenticar(
    session: Session,
    hasher: HashDeSenha,
    cofre: Cofre,
    *,
    email: str,
    senha: str,
    validade: Validade,
    agora: datetime | None = None,
) -> ParDeTokens:
    """Confere a senha e abre uma família nova de refresh.

    Família nova por login, e não uma por usuário: é o que faz "sair deste
    aparelho" derrubar só o aparelho. Com uma família só, deslogar do celular
    deslogaria o computador — ou, pior, a detecção de reúso disparada por um
    aparelho tiraria a pessoa de todos os outros.
    """
    agora = agora or datetime.now(UTC)
    email = normalizar_email(email)

    usuario = session.scalar(select(User).where(User.email == email))

    # Os dois caminhos que recusam gastam um argon2. Sem isto, o "não existe"
    # responde em microssegundos e o "senha errada" em dezenas de
    # milissegundos: dá para separar os dois com um cronômetro, e o formulário
    # de login vira uma lista de quem é cliente da loja.
    if usuario is None:
        hasher.queimar_tempo()
        raise CredenciaisInvalidasError("e-mail ou senha incorretos")

    if not hasher.verificar(senha, usuario.password_hash):
        raise CredenciaisInvalidasError("e-mail ou senha incorretos")

    if not usuario.active:
        # Mesma mensagem das credenciais erradas, de novo de propósito:
        # "sua conta está desativada" confirma que a conta existe e que a
        # senha estava certa.
        raise CredenciaisInvalidasError("e-mail ou senha incorretos")

    # Único instante em que a senha em claro existe junto com o hash antigo —
    # é aqui, e só aqui, que dá para regravar com o custo de hoje.
    if hasher.precisa_reidratar(usuario.password_hash):
        usuario.password_hash = hasher.hash(senha)

    usuario.last_login_at = agora
    par = _emitir_par(session, cofre, usuario, validade, agora, nova_familia())
    session.commit()
    return par


# ------------------------------------------------------------------ renovação


def renovar(
    session: Session,
    cofre: Cofre,
    *,
    refresh_token: str,
    validade: Validade,
    agora: datetime | None = None,
) -> ParDeTokens:
    """Troca um refresh válido por um par novo, aposentando o usado.

    **Rotação com detecção de reúso**, que é o que um refresh de trinta dias
    exige para não virar uma chave permanente:

    - o token apresentado é marcado como substituído e nunca mais vale;
    - se um token **já substituído** aparecer, existem duas cópias dele no
      mundo — a legítima e a de quem copiou. Não há como saber qual é qual,
      então a família inteira cai e os dois lados precisam digitar a senha.
      O cliente honesto leva um login a mais; o outro lado perde o acesso.

    Sem isso, um refresh roubado funciona por trinta dias em silêncio, e a
    vítima não tem como perceber porque a sessão dela continua funcionando.
    """
    agora = agora or datetime.now(UTC)
    claims = cofre.abrir(refresh_token, TipoDeToken.REFRESH)

    linha_id = session.scalar(select(RefreshTokenRow.id).where(RefreshTokenRow.jti == claims.jti))
    if linha_id is None:
        # Assinatura boa e nenhuma linha: token de antes de uma limpeza, ou
        # de outro banco. Não dá para rotacionar o que não se conhece.
        raise TokenInvalidoError("refresh desconhecido")
    # Trava antes de conferir: duas renovações simultâneas com o mesmo token
    # passavam as duas pela conferência e rotacionavam duas vezes.
    travar(session, RefreshTokenRow, [linha_id])
    linha = session.get(RefreshTokenRow, linha_id, populate_existing=True)
    assert linha is not None

    if linha.revoked_at is not None:
        if _troca_recente(session, linha, agora):
            # Várias abas abertas juntas mandam o mesmo cookie: a primeira
            # rotacionou um instante atrás. Não é roubo — emite um par novo na
            # mesma família em vez de derrubar a sessão do cliente.
            usuario = session.get(User, linha.user_id)
            if usuario is None or not usuario.active:
                raise TokenInvalidoError("conta indisponível")
            par = _emitir_par(session, cofre, usuario, validade, agora, linha.family)
            session.commit()
            return par
        _revogar_familia(session, linha.family, agora)
        session.commit()
        raise ReusoDeTokenError("refresh já utilizado")

    if linha.expires_at <= agora:
        raise TokenInvalidoError("refresh expirado")

    usuario = session.get(User, linha.user_id)
    if usuario is None or not usuario.active:
        # Conta desativada no meio de uma sessão: o refresh é o ponto onde
        # isso passa a valer. É o preço de o access não ser revogável — a
        # janela de estrago é o tempo de vida dele, não trinta dias.
        raise TokenInvalidoError("conta indisponível")

    par = _emitir_par(session, cofre, usuario, validade, agora, linha.family)
    linha.revoked_at = agora
    linha.replaced_by = _jti_do(cofre, par.refresh)
    session.commit()
    return par


#: Janela em que o refresh recém-trocado ainda é aceito (abas abertas juntas).
#: Curta de propósito: quem copiou um token precisa usá-lo nesse intervalo, e
#: fora dele o reúso continua derrubando a família inteira.
GRACA_DE_ROTACAO = timedelta(seconds=10)


def _troca_recente(session: Session, linha: RefreshTokenRow, agora: datetime) -> bool:
    """Saiu por rotação (não por logout) há poucos segundos, e a sessão segue viva."""
    if not linha.replaced_by or linha.revoked_at is None:
        return False
    revogado = linha.revoked_at if linha.revoked_at.tzinfo else linha.revoked_at.replace(tzinfo=UTC)
    if agora - revogado > GRACA_DE_ROTACAO:
        return False
    # Depois de um logout (ou de um reúso detectado) a família não tem token
    # vivo: aí o token velho não pode ressuscitar a sessão.
    vivo = session.scalar(
        select(RefreshTokenRow.id).where(
            RefreshTokenRow.family == linha.family, RefreshTokenRow.revoked_at.is_(None)
        ).limit(1)
    )
    return vivo is not None


def _jti_do(cofre: Cofre, refresh: str) -> str:
    """Relê o token recém-emitido para gravar o `replaced_by`.

    Reabrir o que se acabou de assinar parece desperdício, e é barato: HMAC
    de um payload de duzentos bytes. A alternativa era `_emitir_par` devolver
    o `jti` junto, o que empurraria detalhe de rastro para dentro da
    assinatura — e o rastro é de quem investiga, não de quem emite.
    """
    return cofre.abrir(refresh, TipoDeToken.REFRESH).jti


def _revogar_familia(session: Session, familia: str, agora: datetime) -> None:
    """Derruba todos os refresh vivos de uma família.

    UPDATE em massa e não laço sobre objetos carregados: a lista pode ter
    dezenas de linhas de meses de renovação, e carregar todas para marcar uma
    coluna é ida de banco por nada.
    """
    session.execute(
        update(RefreshTokenRow)
        .where(RefreshTokenRow.family == familia, RefreshTokenRow.revoked_at.is_(None))
        .values(revoked_at=agora)
    )


# -------------------------------------------------------------------- logout


def encerrar(
    session: Session,
    cofre: Cofre,
    *,
    refresh_token: str,
    agora: datetime | None = None,
) -> None:
    """Sair: derruba a família do token apresentado.

    A família e não só o token: quem sai quer que aquele aparelho pare de
    entrar, e dentro de uma família todos os tokens vivos são do mesmo
    aparelho. Os outros logins da pessoa continuam de pé.

    Token ilegível não é erro aqui. Quem clicou em "sair" já saiu do ponto de
    vista dele — o cookie vai embora de qualquer jeito — e devolver 401 numa
    ação de logout é a pior forma de dizer "não consegui te deslogar".
    """
    agora = agora or datetime.now(UTC)
    try:
        claims = cofre.abrir(refresh_token, TipoDeToken.REFRESH)
    except TokenInvalidoError:
        return

    linha = session.scalar(
        select(RefreshTokenRow).where(RefreshTokenRow.jti == claims.jti)
    )
    if linha is None:
        return
    _revogar_familia(session, linha.family, agora)
    session.commit()


# ----------------------------------------------------------------- consulta


def usuario_do_access(
    session: Session,
    cofre: Cofre,
    token: str,
) -> User:
    """O dono de um access token, ou `TokenInvalidoError`.

    Vai ao banco a cada requisição autenticada, e isso é decisão consciente:
    o papel e o estado de "ativo" moram lá, e um access de quinze minutos que
    carregasse o papel sem conferir deixaria um administrador rebaixado com
    poder de administrador por mais um quarto de hora. A consulta é por chave
    primária.
    """
    claims = cofre.abrir(token, TipoDeToken.ACCESS)
    usuario = session.get(User, claims.usuario_id)
    if usuario is None or not usuario.active:
        raise TokenInvalidoError("conta indisponível")
    return usuario
