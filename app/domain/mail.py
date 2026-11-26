"""O contrato de envio de e-mail.

Mesma escolha do `PaymentGateway`: um `Protocol` no domínio, implementações
na borda. O caso de uso manda "envie este comprovante" e não sabe se do outro
lado tem uma API HTTP, um SMTP ou um arquivo em disco — e por isso o teste
não precisa de rede para provar que o comprovante sai com o valor certo.

O que este módulo deliberadamente **não** tem: nada de HTML, nada de assunto,
nada de remetente. Isso é conteúdo, mora em `app.services.receipt`, e mistura
aqui transformaria trocar de provedor em reescrever o comprovante.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class EmailError(Exception):
    """O provedor recusou ou não respondeu."""


@dataclass(frozen=True, slots=True)
class Anexo:
    nome: str
    conteudo: bytes
    tipo: str
    #: Preenchido quando o anexo é imagem embutida no corpo, referenciada por
    #: `cid:`. Sem isto o cliente de e-mail mostra a imagem como anexo solto
    #: no rodapé em vez de desenhá-la no lugar certo.
    content_id: str | None = None


@dataclass(frozen=True, slots=True)
class Mensagem:
    para: str
    assunto: str
    html: str
    #: Corpo alternativo em texto puro. Não é acessório: mensagem só-HTML
    #: pontua pior em filtro de spam, e leitor de tela agradece.
    texto: str
    anexos: list[Anexo] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Entrega:
    """O que o provedor devolveu. `id` é o que se leva ao suporte dele."""

    id: str
    provedor: str


class EmailSender(Protocol):
    """Quem sabe pôr uma mensagem no mundo."""

    async def enviar(self, mensagem: Mensagem) -> Entrega: ...
