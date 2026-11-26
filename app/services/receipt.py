"""O comprovante de compra: o que ele diz e como ele se desenha.

Separado do adaptador de envio de propósito. Aqui não há HTTP, chave de API
nem `await` — é uma função pura de pedido para `Mensagem`, e por isso o teste
que prova "o total no e-mail é o total do pedido" roda sem rede e sem banco.

**Por que HTML de e-mail é feio.** Cliente de e-mail não é navegador. O
Outlook renderiza com o motor do Word; o Gmail apaga a tag `<style>` inteira
em boa parte dos casos e não conhece variável CSS. O que sobra, e funciona
em todos, é o que está aqui: tabela para layout, estilo inline em cada
elemento, largura em pixel. Escrever isto com `flex` daria um comprovante
bonito no Chrome e uma pilha de texto no celular de quem comprou.

**Por que a logo não é imagem.** A marca da DROP é tipográfica — `DROP` com
o O em ouro, que é o que o site desenha em CSS. Reproduzir isso como PNG
anexo tem dois custos: cliente de e-mail bloqueia imagem por padrão, e o
comprovante chegaria decapitado justamente na primeira impressão. Em célula
de tabela com cor de fundo, a marca aparece sempre. O `Anexo` com `content_id`
existe no contrato para o dia em que houver um logotipo desenhado de verdade.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from app.domain.address import Endereco
from app.domain.mail import Mensagem
from app.domain.money import Money

# ----------------------------------------------------------------- paleta
# Os mesmos valores de `web/css/style.css`, escritos literalmente: e-mail não
# tem `var()`. Ficam nomeados aqui para a divergência ser visível quando a
# marca mudar de cor — seis hex soltos no meio do HTML não são.
DEEP = "#16243f"
IVORY = "#f7f5f0"
GOLD = "#a37e2c"
ON_DEEP = "#f2efe7"
INK = "#1a1d1b"
LINHA = "#ddd8cd"
FRACO = "#6b6c68"

#: Pilha com serifada primeiro: é a família do site, e o que o cliente de
#: e-mail não tiver ele resolve para a seguinte sozinho.
FONTE = "Georgia, 'Times New Roman', serif"
FONTE_TEXTO = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"


@dataclass(frozen=True, slots=True)
class ItemDoComprovante:
    nome: str
    medida: str
    cor: str
    quantidade: int
    total: Money


@dataclass(frozen=True, slots=True)
class Comprovante:
    """Tudo que o comprovante mostra, já resolvido.

    Um dataclass no meio do caminho em vez de passar o `Order` direto: o
    template não deveria poder disparar lazy load de relação no meio da
    renderização, e um tipo fechado diz exatamente o que o e-mail depende.
    """

    empresa: str
    assinatura: str
    numero: str
    cliente: str
    email: str
    endereco: Endereco
    itens: tuple[ItemDoComprovante, ...]
    subtotal: Money
    frete: Money
    total: Money
    forma_de_pagamento: str
    codigo_de_rastreio: str


def _logo() -> str:
    """A marca. Letra a letra, porque `letter-spacing` é irregular no Outlook."""
    letras = "".join(
        f'<span style="color:{GOLD if letra == "O" else ON_DEEP};">{letra}</span>'
        f'<span style="font-size:1px;">&nbsp;&nbsp;</span>'
        for letra in "DROP"
    )
    return (
        f'<div style="font-family:{FONTE};font-size:26px;line-height:1;'
        f'letter-spacing:8px;text-transform:uppercase;">{letras}</div>'
    )


def _linha_de_item(item: ItemDoComprovante) -> str:
    detalhe = " · ".join(p for p in (item.medida, item.cor) if p)
    return f"""
      <tr>
        <td style="padding:12px 0;border-bottom:1px solid {LINHA};font-family:{FONTE_TEXTO};
            font-size:14px;color:{INK};">
          {escape(item.nome)}
          <div style="font-size:12px;color:{FRACO};padding-top:3px;">{escape(detalhe)}</div>
        </td>
        <td style="padding:12px 0;border-bottom:1px solid {LINHA};font-family:{FONTE_TEXTO};
            font-size:14px;color:{FRACO};text-align:center;width:44px;">
          {item.quantidade}
        </td>
        <td style="padding:12px 0;border-bottom:1px solid {LINHA};font-family:{FONTE_TEXTO};
            font-size:14px;color:{INK};text-align:right;white-space:nowrap;">
          {item.total.format_br()}
        </td>
      </tr>"""


def _linha_de_soma(rotulo: str, valor: str, *, forte: bool = False) -> str:
    peso = "700" if forte else "400"
    tamanho = "17px" if forte else "14px"
    cor = INK if forte else FRACO
    return f"""
      <tr>
        <td colspan="2" style="padding:{'14px' if forte else '6px'} 0 0;font-family:{FONTE_TEXTO};
            font-size:{tamanho};font-weight:{peso};color:{cor};">{escape(rotulo)}</td>
        <td style="padding:{'14px' if forte else '6px'} 0 0;font-family:{FONTE_TEXTO};
            font-size:{tamanho};font-weight:{peso};color:{cor};text-align:right;white-space:nowrap;
            ">{valor}</td>
      </tr>"""


def montar_html(c: Comprovante) -> str:
    itens = "".join(_linha_de_item(i) for i in c.itens)
    somas = (
        _linha_de_soma("Subtotal", c.subtotal.format_br())
        + _linha_de_soma("Frete", "Cortesia" if c.frete.cents == 0 else c.frete.format_br())
        + _linha_de_soma("Total", c.total.format_br(), forte=True)
    )
    return f"""<!doctype html>
<html lang="pt-BR">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Comprovante {escape(c.numero)}</title></head>
<body style="margin:0;padding:0;background:{IVORY};">
  <!-- Pré-cabeçalho: o trecho que a caixa de entrada mostra ao lado do
       assunto. Sem ele, o cliente mostra o começo do HTML. -->
  <div style="display:none;max-height:0;overflow:hidden;opacity:0;">
    Comprovante {escape(c.numero)} — {c.total.format_br()} — entrega em
        {escape(c.endereco.cidade)}/{escape(c.endereco.uf)}
  </div>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
      style="background:{IVORY};">
    <tr><td align="center" style="padding:28px 16px;">

      <table role="presentation" width="560" cellpadding="0" cellspacing="0" border="0"
          style="width:560px;max-width:100%;background:#ffffff;border:1px solid {LINHA};">

        <tr>
          <td style="background:{DEEP};padding:26px 30px;">
            {_logo()}
            <div style="font-family:{FONTE_TEXTO};font-size:11px;letter-spacing:2px;
                text-transform:uppercase;color:{ON_DEEP};opacity:.72;padding-top:10px;">
              {escape(c.assinatura)}
            </div>
          </td>
        </tr>

        <tr>
          <td style="padding:30px 30px 6px;">
            <div style="font-family:{FONTE};font-size:22px;color:{INK};">Obrigado,
                {escape(c.cliente)}.</div>
            <div style="font-family:{FONTE_TEXTO};font-size:14px;color:{FRACO};padding-top:8px;
                line-height:1.55;">
              O pagamento de <strong style="color:{INK};">{c.total.format_br()}</strong> foi
                  aprovado e a encomenda saiu para entrega.
            </div>
          </td>
        </tr>

        <tr>
          <td style="padding:22px 30px 0;">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td style="font-family:{FONTE_TEXTO};font-size:10px;letter-spacing:1.6px;
                    text-transform:uppercase;color:{FRACO};padding-bottom:4px;">Pedido</td>
                <td style="font-family:{FONTE_TEXTO};font-size:10px;letter-spacing:1.6px;
                    text-transform:uppercase;color:{FRACO};padding-bottom:4px;text-align:right;
                    ">Rastreio</td>
              </tr>
              <tr>
                <td style="font-family:{FONTE_TEXTO};font-size:14px;color:{INK};
                    ">{escape(c.numero)}</td>
                <td style="font-family:{FONTE_TEXTO};font-size:14px;color:{INK};text-align:right;
                    ">{escape(c.codigo_de_rastreio)}</td>
              </tr>
            </table>
          </td>
        </tr>

        <tr>
          <td style="padding:24px 30px 0;">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
                border="0">{itens}{somas}</table>
          </td>
        </tr>

        <tr>
          <td style="padding:26px 30px 0;">
            <div style="font-family:{FONTE_TEXTO};font-size:10px;letter-spacing:1.6px;
                text-transform:uppercase;color:{FRACO};padding-bottom:8px;">Entregue em</div>
            <div style="font-family:{FONTE_TEXTO};font-size:14px;color:{INK};line-height:1.65;">
              {escape(c.endereco.linha_1)}<br>{escape(c.endereco.linha_2)}
            </div>
          </td>
        </tr>

        <tr>
          <td style="padding:22px 30px 30px;">
            <div style="font-family:{FONTE_TEXTO};font-size:10px;letter-spacing:1.6px;
                text-transform:uppercase;color:{FRACO};padding-bottom:6px;">Forma de pagamento</div>
            <div style="font-family:{FONTE_TEXTO};font-size:14px;color:{INK};
                ">{escape(c.forma_de_pagamento)}</div>
          </td>
        </tr>

        <tr>
          <td style="background:{IVORY};border-top:1px solid {LINHA};padding:18px 30px;
              font-family:{FONTE_TEXTO};font-size:11px;line-height:1.6;color:{FRACO};">
            <strong style="color:{INK};">{escape(c.empresa)}</strong> — projeto de demonstração.
            Nenhuma venda é processada e nenhum valor é cobrado de verdade.
          </td>
        </tr>

      </table>
    </td></tr>
  </table>
</body>
</html>"""


def montar_texto(c: Comprovante) -> str:
    """A versão em texto puro.

    Não é rascunho do HTML: é o que aparece em leitor de tela, em cliente que
    recusa HTML e no preview de várias caixas de entrada. Leva a mesma
    informação, na mesma ordem.
    """
    itens = "\n".join(
        f"  {i.quantidade}x {i.nome}"
        + (f" ({' · '.join(p for p in (i.medida, i.cor) if p)})" if i.medida or i.cor else "")
        + f" — {i.total.format_br()}"
        for i in c.itens
    )
    frete = "Cortesia" if c.frete.cents == 0 else c.frete.format_br()
    return f"""{c.empresa} — comprovante de compra

Obrigado, {c.cliente}.
O pagamento de {c.total.format_br()} foi aprovado e a encomenda saiu para entrega.

Pedido:   {c.numero}
Rastreio: {c.codigo_de_rastreio}

Itens
{itens}

Subtotal: {c.subtotal.format_br()}
Frete:    {frete}
Total:    {c.total.format_br()}

Entregue em
  {c.endereco.linha_1}
  {c.endereco.linha_2}

Forma de pagamento: {c.forma_de_pagamento}

{c.empresa} — projeto de demonstração. Nenhuma venda é processada.
"""


def montar_mensagem(c: Comprovante) -> Mensagem:
    return Mensagem(
        para=c.email,
        # O número no assunto é o que torna o e-mail encontrável seis meses
        # depois, quando a pessoa busca pelo pedido na caixa dela.
        assunto=f"{c.empresa} · comprovante do pedido {c.numero}",
        html=montar_html(c),
        texto=montar_texto(c),
    )
