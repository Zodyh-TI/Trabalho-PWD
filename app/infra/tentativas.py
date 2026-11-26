"""O freio de tentativa de login, guardado na memória do processo.

A regra de quando fechar é do domínio (`avaliar_tentativas`); o que existe
aqui é só o lugar onde os carimbos ficam guardados.

**O que isto é e o que não é.** Em um processo, funciona. Com quatro workers
de uvicorn, cada um tem o seu — o limite efetivo vira quatro vezes o
configurado, porque o balanceador espalha as tentativas. A forma honesta de
resolver é um contador compartilhado (Redis `INCR` com `EXPIRE`), e o que
muda nesse dia é esta classe inteira: a política, o cálculo e quem chama
continuam onde estão. Para uma loja de portfólio rodando em um processo, o
armazenamento em memória é o suficiente — e é melhor que não ter freio, que
era o estado até a Fase 2.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Sequence
from datetime import datetime

from app.domain.identity import Bloqueio, PoliticaDeTentativas, avaliar_tentativas

#: Teto de chaves vigiadas ao mesmo tempo.
#:
#: Sem teto, o dicionário é um vazamento com endereço: quem tenta entrar com
#: um e-mail diferente a cada requisição cria uma chave nova por tentativa e
#: come a memória do processo — o freio contra força bruta virando o alvo.
#: Ao encher, sai a chave tocada há mais tempo, que é a que está mais perto
#: de expirar sozinha de qualquer jeito.
TETO_DE_CHAVES = 10_000


class RegistroDeTentativas:
    """Carimbos de falha por chave, com poda e teto."""

    def __init__(self, politica: PoliticaDeTentativas | None = None) -> None:
        self.politica = politica or PoliticaDeTentativas()
        self._falhas: OrderedDict[str, deque[datetime]] = OrderedDict()

    # ------------------------------------------------------------ consulta

    def bloqueio(self, chaves: Sequence[str], agora: datetime) -> Bloqueio | None:
        """O bloqueio mais restritivo entre as chaves, ou `None` se todas liberam.

        São duas chaves na prática — o e-mail e o IP — e as duas precisam
        valer ao mesmo tempo. Só por e-mail, quem tem uma lista de endereços
        testa uma senha em cada conta sem nunca encostar no limite de
        nenhuma. Só por IP, uma botnet dilui o ataque entre mil origens.
        """
        piores = [
            b
            for chave in chaves
            if (b := avaliar_tentativas(self._falhas.get(chave, ()), agora, self.politica))
        ]
        if not piores:
            return None
        return max(piores, key=lambda b: b.libera_em)

    # ------------------------------------------------------------ escrita

    def registrar_falha(self, chaves: Sequence[str], agora: datetime) -> None:
        for chave in chaves:
            fila = self._falhas.get(chave)
            if fila is None:
                fila = deque()
                self._falhas[chave] = fila
            fila.append(agora)
            self._podar(fila, agora)
            self._falhas.move_to_end(chave)
        self._respeitar_teto()

    def limpar(self, chaves: Sequence[str]) -> None:
        """Senha certa apaga o histórico de quem acertou.

        Se não apagasse, cinco erros espalhados ao longo do dia deixariam a
        conta a uma tentativa do bloqueio mesmo depois de entrar — e quem
        erra a senha, acerta e erra de novo é o usuário distraído, não o
        atacante.
        """
        for chave in chaves:
            self._falhas.pop(chave, None)

    # ------------------------------------------------------------ internos

    def _podar(self, fila: deque[datetime], agora: datetime) -> None:
        corte = agora - self.politica.janela
        while fila and fila[0] <= corte:
            fila.popleft()

    def _respeitar_teto(self) -> None:
        while len(self._falhas) > TETO_DE_CHAVES:
            self._falhas.popitem(last=False)
