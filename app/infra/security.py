"""A borda da identidade: argon2 para senha, JWT para token.

As duas bibliotecas moram aqui e só aqui. O domínio conhece `HashDeSenha` e
`Cofre` (em `app/domain/identity.py`); trocar argon2 por outro KDF, ou JWT por
token opaco com tabela, não encosta em serviço nem em router.
"""

from __future__ import annotations

import logging
import uuid
from contextlib import suppress
from datetime import UTC, datetime

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.domain.identity import Claims, Role, TipoDeToken, TokenInvalidoError

log = logging.getLogger("drop.security")

#: HS256 e não RS256: chave simétrica basta quando quem assina e quem confere
#: são o mesmo processo. RSA só paga o próprio custo quando um terceiro
#: precisa validar sem poder emitir — não é o caso desta loja.
ALGORITMO = "HS256"

#: O segredo de desenvolvimento. Fixo de propósito: segredo sorteado a cada
#: boot invalidaria todo refresh a cada `--reload`, e "me deslogou de novo"
#: no meio do trabalho ensina a desligar o login em vez de a configurar a
#: chave. Em produção a guarda abaixo recusa subir com ele.
SEGREDO_DE_DESENVOLVIMENTO = "drop-dev-secret-nao-use-fora-da-sua-maquina"


class SegredoAusenteError(RuntimeError):
    """Sem `JWT_SECRET` configurado e fora de debug."""


def resolver_segredo(configurado: str, debug: bool) -> str:
    """O segredo de assinatura, ou um estouro que diz o que fazer.

    Falhar no boot é o ponto: com segredo previsível qualquer um emite um
    token de administrador, e esse defeito não tem sintoma — a loja funciona
    perfeitamente enquanto é invadida.
    """
    if configurado:
        return configurado
    if not debug:
        raise SegredoAusenteError(
            "JWT_SECRET vazio com DEBUG desligado. Gere um com "
            "`python -c \"import secrets; print(secrets.token_urlsafe(48))\"` "
            "e ponha no .env antes de subir."
        )
    log.warning("JWT_SECRET vazio: usando o segredo de desenvolvimento, que é público.")
    return SEGREDO_DE_DESENVOLVIMENTO


class Argon2Hasher:
    """`HashDeSenha` sobre argon2id.

    Os parâmetros vêm do padrão da biblioteca, que segue a recomendação da
    RFC 9106 — e ficam **dentro do hash**, não numa constante daqui. É o que
    permite subir o custo no ano que vem sem invalidar senha nenhuma:
    `precisa_reidratar` reconhece o hash antigo e o login regrava.
    """

    def __init__(self, hasher: PasswordHasher | None = None) -> None:
        self._ph = hasher or PasswordHasher()
        # Hash de uma senha que não é de ninguém, calculado uma vez na
        # construção. É contra ele que o login sem usuário gasta tempo — ver
        # `queimar_tempo`. Calcular aqui e não a cada chamada evita que o
        # próprio disfarce tenha um custo diferente do caminho real.
        self._isca = self._ph.hash("senha-que-nao-e-de-ninguem")

    def hash(self, senha: str) -> str:
        return self._ph.hash(senha)

    def verificar(self, senha: str, hash_guardado: str) -> bool:
        try:
            return self._ph.verify(hash_guardado, senha)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            # `InvalidHashError` é hash corrompido no banco, não senha errada.
            # Vira "não autenticado" do mesmo jeito: a diferença não muda o
            # que o cliente pode fazer, e vazá-la conta sobre o estado interno.
            return False

    def precisa_reidratar(self, hash_guardado: str) -> bool:
        try:
            return self._ph.check_needs_rehash(hash_guardado)
        except InvalidHashError:
            return False

    def queimar_tempo(self) -> None:
        # O erro é o desfecho esperado: a isca não corresponde a senha
        # nenhuma. O que interessa é o tempo gasto no caminho até ele.
        with suppress(VerifyMismatchError, VerificationError, InvalidHashError):
            self._ph.verify(self._isca, "qualquer-coisa")


class CofreJWT:
    """`Cofre` sobre JWT assinado."""

    def __init__(self, segredo: str) -> None:
        self._segredo = segredo

    def emitir(self, claims: Claims) -> str:
        corpo: dict[str, object] = {
            # `sub` é string por especificação, e o PyJWT recente recusa
            # inteiro. O serviço converte de volta na abertura.
            "sub": str(claims.usuario_id),
            "role": claims.papel.value,
            "typ": claims.tipo.value,
            "jti": claims.jti,
            "iat": int(claims.emitido_em.timestamp()),
            "exp": int(claims.expira_em.timestamp()),
        }
        if claims.familia:
            corpo["fam"] = claims.familia
        return jwt.encode(corpo, self._segredo, algorithm=ALGORITMO)

    def abrir(self, token: str, tipo: TipoDeToken) -> Claims:
        try:
            corpo = jwt.decode(
                token,
                self._segredo,
                # Lista fechada, e é o detalhe que mais derrubou biblioteca de
                # JWT na vida real: sem ela, um token com `alg: none` — ou
                # assinado em HMAC usando a chave pública como segredo — passa
                # na conferência. O verificador tem que dizer o que aceita.
                algorithms=[ALGORITMO],
                options={"require": ["exp", "iat", "sub", "jti"]},
            )
        except jwt.PyJWTError as erro:
            raise TokenInvalidoError(str(erro)) from erro

        if corpo.get("typ") != tipo.value:
            # Assinatura válida, propósito errado: é o refresh de trinta dias
            # tentando abrir porta de access. A assinatura confere, e é só
            # isso que um verificador ingênuo pergunta.
            raise TokenInvalidoError("tipo de token inesperado")

        try:
            usuario_id = int(corpo["sub"])
            papel = Role(corpo["role"])
        except (KeyError, TypeError, ValueError) as erro:
            raise TokenInvalidoError("claims incompletas") from erro

        return Claims(
            usuario_id=usuario_id,
            papel=papel,
            tipo=tipo,
            jti=str(corpo["jti"]),
            emitido_em=datetime.fromtimestamp(int(corpo["iat"]), tz=UTC),
            expira_em=datetime.fromtimestamp(int(corpo["exp"]), tz=UTC),
            familia=str(corpo.get("fam", "")),
        )


def novo_jti() -> str:
    """Identificador de token. `uuid4` — sorteado, não sequencial.

    Sequencial contaria quantos logins a loja teve e deixaria adivinhar o
    próximo, que é justamente o que a lista de revogação não pode aceitar.
    """
    return uuid.uuid4().hex


def construir_hasher() -> Argon2Hasher:
    return Argon2Hasher()


def construir_cofre(segredo: str, debug: bool) -> CofreJWT:
    return CofreJWT(resolver_segredo(segredo, debug))
