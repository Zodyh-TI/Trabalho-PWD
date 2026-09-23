"""Os adaptadores de e-mail: Resend, arquivo e memória.

A escolha de qual entra no ar é do `Settings`, não de um `if` espalhado pelo
código. Sem chave configurada a loja **não** finge que enviou e também não
quebra: grava a mensagem em disco, com anexo e tudo, num `.eml` que abre em
qualquer cliente. É a única forma honesta de um projeto de portfólio se
comportar — quem clonar o repositório vê o comprovante de verdade sem ter
conta em provedor nenhum.
"""

from __future__ import annotations

import base64
import email.utils
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path

import httpx

from app.domain.mail import Anexo, EmailError, Entrega, Mensagem


def _para_eml(mensagem: Mensagem, remetente: str) -> bytes:
    """Monta a mensagem MIME. Usada pelo adaptador de arquivo.

    `related` dentro de `alternative` é a estrutura que faz imagem embutida
    aparecer no corpo em vez de virar anexo solto — a ordem importa e é a
    parte que se erra.
    """
    msg = EmailMessage()
    msg["Subject"] = mensagem.assunto
    msg["From"] = remetente
    msg["To"] = mensagem.para
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain="drop.local")

    msg.set_content(mensagem.texto)
    msg.add_alternative(mensagem.html, subtype="html")

    if mensagem.anexos:
        # `get_body` acha a parte HTML pelo tipo em vez de por posição. O
        # índice `[-1]` funcionava e era frágil: basta `add_alternative` ganhar
        # mais uma parte para a imagem ir parar na errada.
        parte_html = msg.get_body(preferencelist=("html",))
        if parte_html is None:  # pragma: no cover - só se o corpo HTML sumir
            raise EmailError("mensagem sem parte HTML para embutir o anexo")
        for anexo in mensagem.anexos:
            tipo, _, subtipo = anexo.tipo.partition("/")
            parte_html.add_related(
                anexo.conteudo,
                maintype=tipo,
                subtype=subtipo,
                cid=f"<{anexo.content_id}>" if anexo.content_id else None,
                filename=anexo.nome,
            )
    return msg.as_bytes()


class ArquivoSender:
    """Grava o e-mail em disco em vez de enviar.

    O padrão quando não há chave. O arquivo é um `.eml` de verdade: duplo
    clique abre no cliente de e-mail com a logo no lugar, e é assim que se
    confere o comprovante sem gastar envio.
    """

    provedor = "arquivo"

    def __init__(self, pasta: Path, remetente: str) -> None:
        self.pasta = pasta
        self.remetente = remetente

    async def enviar(self, mensagem: Mensagem) -> Entrega:
        self.pasta.mkdir(parents=True, exist_ok=True)
        marca = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        identificador = f"{marca}-{uuid.uuid4().hex[:6]}"
        destino = self.pasta / f"{identificador}.eml"
        destino.write_bytes(_para_eml(mensagem, self.remetente))
        return Entrega(id=identificador, provedor=self.provedor)


class MemoriaSender:
    """Guarda numa lista. Existe para os testes lerem o que foi enviado."""

    provedor = "memoria"

    def __init__(self) -> None:
        self.enviadas: list[Mensagem] = []

    async def enviar(self, mensagem: Mensagem) -> Entrega:
        self.enviadas.append(mensagem)
        return Entrega(id=f"mem-{len(self.enviadas)}", provedor=self.provedor)


class ResendSender:
    """Envio real pela API do Resend.

    Um POST com JSON, sem SDK. O SDK do Resend traria um cliente HTTP próprio
    e uma segunda forma de configurar timeout — e o que ele faz cabe em vinte
    linhas.
    """

    provedor = "resend"
    URL = "https://api.resend.com/emails"

    def __init__(self, api_key: str, remetente: str, timeout: float = 10.0) -> None:
        if not api_key:
            raise EmailError("ResendSender exige uma API key")
        self._api_key = api_key
        self.remetente = remetente
        self.timeout = timeout

    def _corpo(self, mensagem: Mensagem) -> dict[str, object]:
        corpo: dict[str, object] = {
            "from": self.remetente,
            "to": [mensagem.para],
            "subject": mensagem.assunto,
            "html": mensagem.html,
            "text": mensagem.texto,
        }
        if mensagem.anexos:
            corpo["attachments"] = [
                {
                    "filename": a.nome,
                    "content": base64.b64encode(a.conteudo).decode("ascii"),
                    "content_type": a.tipo,
                    **({"content_id": a.content_id} if a.content_id else {}),
                }
                for a in mensagem.anexos
            ]
        return corpo

    async def enviar(self, mensagem: Mensagem) -> Entrega:
        async with httpx.AsyncClient(timeout=self.timeout) as cliente:
            try:
                resposta = await cliente.post(
                    self.URL,
                    json=self._corpo(mensagem),
                    headers={"Authorization": f"Bearer {self._api_key}"},
                )
            except httpx.HTTPError as erro:  # rede caiu, DNS, timeout
                raise EmailError(f"Resend inacessível: {erro}") from erro

        if resposta.status_code >= 400:
            # O corpo do erro do Resend diz o que houve ("domain not
            # verified", tipicamente). Sem ele, o log fica com um 422 mudo.
            raise EmailError(f"Resend recusou ({resposta.status_code}): {resposta.text[:300]}")

        identificador = resposta.json().get("id", "")
        return Entrega(id=str(identificador), provedor=self.provedor)


def construir_sender(
    *,
    api_key: str,
    remetente: str,
    pasta_de_saida: Path,
) -> ArquivoSender | ResendSender:
    """Escolhe o adaptador pela configuração.

    A chave ausente não é erro: é o modo de desenvolvimento, e ele grava em
    disco. Chave presente é intenção explícita de enviar de verdade.
    """
    if api_key.strip():
        return ResendSender(api_key=api_key.strip(), remetente=remetente)
    return ArquivoSender(pasta=pasta_de_saida, remetente=remetente)


__all__ = [
    "Anexo",
    "ArquivoSender",
    "MemoriaSender",
    "ResendSender",
    "construir_sender",
]
