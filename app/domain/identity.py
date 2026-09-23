"""Identidade: papéis, regra de senha, formato de token e freio de tentativa.

Este módulo não importa argon2 nem JWT. Ele **declara** o que a borda precisa
saber fazer (`HashDeSenha`, `Cofre`) e guarda as regras que valem
independentemente de quem implementa: o que é uma senha aceitável, o que um
token carrega e quando uma sequência de erros de senha deixa de ser
esquecimento e vira força bruta.

A razão é a de sempre nesta base: regra de negócio se testa sem subir
infraestrutura. `avaliar_tentativas` é função pura com o instante entrando por
parâmetro — dá para provar "na sexta falha, bloqueia por 4 minutos e 12
segundos" sem relógio, sem banco e sem esperar.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol


class Role(StrEnum):
    """O que a conta pode fazer.

    Dois papéis e não uma lista de permissões: a loja tem exatamente dois
    tipos de gente dentro dela, e um sistema de permissão granular sem um
    segundo caso de uso é complexidade escrita em cima de suposição. O dia em
    que existir "operador de estoque" o enum ganha um membro — e é aí que se
    decide se vira tabela.
    """

    CLIENTE = "cliente"
    ADMIN = "admin"


class TipoDeToken(StrEnum):
    """O que o token autoriza.

    Os dois são assinados com a mesma chave, então o tipo **tem** que viajar
    dentro do payload e ser conferido na entrada. Sem isso, um refresh de 30
    dias vale como access em qualquer endpoint — a assinatura confere, e é só
    isso que um verificador ingênuo pergunta.
    """

    ACCESS = "access"
    REFRESH = "refresh"


# --------------------------------------------------------------------- senha

#: Mínimo de caracteres. Comprimento é a única exigência que sobrevive ao
#: contato com gente de verdade: obrigar símbolo e maiúscula produz `Senha@1`,
#: que é curta, previsível e passa em toda regra de complexidade já escrita.
SENHA_MINIMA = 10

#: Teto. Não é regra de segurança, é limite de recurso: o argon2 processa a
#: entrada inteira, e aceitar um megabyte de "senha" é um jeito barato de
#: pagar CPU pelo outro lado.
SENHA_MAXIMA = 128


class SenhaFracaError(ValueError):
    """A senha não passa na regra. A mensagem é para o cliente ler."""


class EmailInvalidoError(ValueError):
    """O e-mail não tem forma de e-mail."""


def normalizar_email(bruto: str) -> str:
    """Espaço fora, tudo minúsculo.

    A parte antes do `@` é, pela RFC, sensível a maiúscula — na prática
    nenhum provedor trata `Ana@` e `ana@` como caixas diferentes, e quem
    cadastra com Caps Lock ligado e tenta entrar sem ele é caso real e
    frequente. Normalizar aqui é o que garante que o UNIQUE do banco veja os
    dois como a mesma conta; deixar para o banco seria depender de collation,
    que muda entre SQLite e Postgres.
    """
    email = bruto.strip().lower()
    # Validação de forma fica no schema do Pydantic (`EmailStr`), que conhece
    # a gramática de verdade. Aqui só se recusa o que nem chega perto, para
    # que chamador de fora da API não grave lixo.
    if email.count("@") != 1 or email.startswith("@") or email.endswith("@"):
        raise EmailInvalidoError("informe um e-mail válido")
    return email


def validar_senha(senha: str) -> None:
    """Recusa o que não deveria virar conta. Silêncio quer dizer aprovado."""
    if len(senha) < SENHA_MINIMA:
        raise SenhaFracaError(f"a senha precisa de pelo menos {SENHA_MINIMA} caracteres")
    if len(senha) > SENHA_MAXIMA:
        raise SenhaFracaError(f"a senha passa de {SENHA_MAXIMA} caracteres")
    # Uma senha de dez espaços tem dez caracteres. O teste é sobre o que
    # sobra depois de tirar a borda — não é política de complexidade, é
    # recusa do caso degenerado.
    if not senha.strip():
        raise SenhaFracaError("a senha não pode ser só espaço")


# --------------------------------------------------------------------- token


@dataclass(frozen=True, slots=True)
class Claims:
    """O conteúdo de um token, já conferido.

    `jti` existe nos dois tipos, mas só o refresh guarda linha no banco: é
    ele que precisa ser revogável um a um. Access token de vida curta não se
    revoga — se revogasse, cada requisição custaria uma ida ao banco para
    perguntar se o token ainda vale, que é exatamente o custo que ter token
    evita.

    `familia` amarra a corrente de refreshes de um mesmo login. Ver
    `app/services/identity.py` para o que ela resolve.
    """

    usuario_id: int
    papel: Role
    tipo: TipoDeToken
    jti: str
    emitido_em: datetime
    expira_em: datetime
    familia: str = ""


class TokenInvalidoError(Exception):
    """Assinatura errada, prazo vencido, formato quebrado ou tipo trocado.

    Um erro só para os quatro casos, de propósito: a resposta ao cliente é a
    mesma, e distinguir "expirou" de "assinatura não confere" na mensagem
    conta ao atacante o que faltou acertar.
    """


class HashDeSenha(Protocol):
    """Quem sabe transformar senha em hash e conferir de volta."""

    def hash(self, senha: str) -> str: ...

    def verificar(self, senha: str, hash_guardado: str) -> bool: ...

    def precisa_reidratar(self, hash_guardado: str) -> bool:
        """O hash foi feito com parâmetros mais fracos que os de hoje.

        Existe porque custo de argon2 sobe com o hardware: o que era caro em
        2026 fica barato depois. Quem sabe disso é a implementação, e o
        serviço de login regrava o hash na próxima vez que a senha certa
        passar por ele — é o único instante em que a senha em claro está
        disponível para regravar.
        """
        ...

    def queimar_tempo(self) -> None:
        """Gasta o tempo de uma verificação que não vai acontecer.

        Login com e-mail inexistente não tem hash para conferir, e responder
        na hora entrega a diferença: quem mede o tempo da resposta descobre
        quais e-mails têm conta. Então o caminho sem usuário verifica uma
        senha contra um hash de mentira, e os dois caminhos custam igual.
        """
        ...


class Cofre(Protocol):
    """Quem assina e confere token. A implementação usa JWT; o domínio não sabe."""

    def emitir(self, claims: Claims) -> str: ...

    def abrir(self, token: str, tipo: TipoDeToken) -> Claims:
        """Devolve as claims ou estoura `TokenInvalidoError`.

        O `tipo` é parâmetro obrigatório, e não um campo que o chamador
        confere depois, porque conferir depois é o passo que se esquece.
        """
        ...


# ------------------------------------------------------------------- tentativas


@dataclass(frozen=True, slots=True)
class PoliticaDeTentativas:
    """Quantas senhas erradas cabem numa janela de tempo.

    Janela deslizante em vez de bloqueio com prazo fixo, e isso é uma
    escolha: bloqueio fixo transforma o freio em arma. Quem souber o e-mail
    de alguém dispara seis senhas erradas e tranca a conta da pessoa pelo
    tempo que o prazo mandar — ataque de negação com custo zero. Com janela
    deslizante, o bloqueio expira sozinho conforme as falhas velhas saem da
    janela, e o teto de tentativas por hora continua baixo.
    """

    limite: int = 5
    janela: timedelta = timedelta(minutes=5)

    def __post_init__(self) -> None:
        if self.limite < 1:
            raise ValueError("limite de tentativas precisa ser pelo menos 1")


@dataclass(frozen=True, slots=True)
class Bloqueio:
    """A resposta do freio quando ele fecha."""

    libera_em: datetime
    #: Segundos até liberar, arredondados para cima. É o que vai no
    #: `Retry-After` — cabeçalho em segundos, e arredondar para baixo
    #: convidaria o cliente educado a tentar cedo demais e levar outro 429.
    faltam: int


def avaliar_tentativas(
    falhas: Sequence[datetime],
    agora: datetime,
    politica: PoliticaDeTentativas,
) -> Bloqueio | None:
    """`None` libera; `Bloqueio` fecha.

    Pura de propósito: recebe os carimbos e o instante, não vai ao relógio
    nem ao banco. É o que permite provar o comportamento de borda — a quinta
    falha passa, a sexta não — sem `sleep` em teste.

    `falhas` não precisa vir ordenada nem podada: a função filtra a janela e
    tira o mínimo. Quem guarda a lista é a borda, e exigir ordem dela seria
    um contrato implícito esperando ser quebrado.
    """
    corte = agora - politica.janela
    dentro = [t for t in falhas if t > corte]
    if len(dentro) < politica.limite:
        return None

    # Libera quando a falha mais antiga da janela sair dela — é o instante em
    # que a contagem volta a caber no limite.
    libera_em = min(dentro) + politica.janela
    restante = (libera_em - agora).total_seconds()
    # Nunca zero: devolver "tente em 0 segundos" junto com uma recusa é
    # contraditório, e o cliente que obedecer entra em laço apertado.
    faltam = max(1, int(-(-restante // 1)))
    return Bloqueio(libera_em=libera_em, faltam=faltam)
