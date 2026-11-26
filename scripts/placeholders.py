"""Imagens provisórias, no tom da marca, enquanto as fotos reais não chegam.

Cada foto do catálogo tem um caminho fixo em `web/static/img/`. Se o `.webp`
de verdade já está lá (gerado por `scripts/otimizar_imagens.py`), ele vence;
senão o seed aponta para o `.svg` desenhado aqui — fundo marfim, nome em
serifa e uma linha de latão. O site nunca mostra imagem quebrada.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
STATIC = RAIZ / "web" / "static"
IMG = STATIC / "img"

MARFIM = "#F5F2EA"
CARVAO = "#0D0D0D"
GRAFITE = "#2A2A2A"
NEVOA = "#8A8A85"
VERDE = "#0F3B2E"
LATAO = "#B08D57"

SERIFA = "'Cormorant Garamond', 'Cormorant', Georgia, 'Times New Roman', serif"
SANS = "Manrope, 'Segoe UI', Arial, sans-serif"

#: Silhuetas de paisagem por terreno, num quadro de 1200 × 1200 (escaladas).
SILHUETAS = {
    "neve": "M0 820 L180 560 L300 680 L470 380 L640 640 L760 520 L940 300 L1200 700 "
            "L1200 1200 L0 1200Z",
    "rocha": "M0 860 L140 700 L220 760 L330 420 L380 470 L430 300 L520 640 L640 560 L760 260 "
             "L820 340 L880 220 L980 640 L1200 760 L1200 1200 L0 1200Z",
    "mar": "M0 820 C200 760 320 900 520 840 C720 780 820 900 1020 830 C1100 805 1160 815 1200 830 "
           "L1200 1200 L0 1200Z",
    "ar": "M0 960 C240 900 420 990 640 940 C860 890 1000 960 1200 930 L1200 1200 L0 1200Z",
    "terra": "M0 840 C220 700 380 780 560 700 C760 610 900 760 1200 680 L1200 1200 L0 1200Z",
    "gramado": "M0 900 C300 870 600 910 900 880 C1020 870 1120 880 1200 885 L1200 1200 L0 1200Z",
    "asfalto": "M0 920 L1200 920 L1200 1200 L0 1200Z",
}


def _svg(largura: int, altura: int, corpo: str, titulo: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {largura} {altura}" '
        f'width="{largura}" height="{altura}" role="img" aria-label="{escape(titulo)}">'
        f"<title>{escape(titulo)}</title>{corpo}</svg>"
    )


def _nome_em_linhas(nome: str, max_chars: int = 18) -> list[str]:
    linhas: list[str] = []
    atual = ""
    for palavra in nome.split():
        if atual and len(atual) + 1 + len(palavra) > max_chars:
            linhas.append(atual)
            atual = palavra
        else:
            atual = f"{atual} {palavra}".strip()
    if atual:
        linhas.append(atual)
    return linhas


def _texto_central(nome: str, cor: str, y0: int, tamanho: int, cx: int = 600) -> str:
    linhas = _nome_em_linhas(nome)
    partes = []
    for i, linha in enumerate(linhas):
        partes.append(
            f'<text x="{cx}" y="{y0 + i * int(tamanho * 1.1)}" text-anchor="middle" '
            f'font-family="{SERIFA}" font-weight="300" font-size="{tamanho}" fill="{cor}">'
            f"{escape(linha)}</text>"
        )
    return "".join(partes)


def _wordmark(x: int, y: int, cor: str, tamanho: int = 26) -> str:
    return (
        f'<text x="{x}" y="{y}" text-anchor="middle" font-family="{SERIFA}" font-size="{tamanho}" '
        f'letter-spacing="{tamanho // 2}" fill="{cor}">DROP</text>'
    )


def packshot(nome: str, familia: str) -> str:
    corpo = (
        f'<rect width="1200" height="1200" fill="{MARFIM}"/>'
        f'<rect x="60" y="60" width="1080" height="1080" fill="none" stroke="{LATAO}" '
        f'stroke-width="1.5" opacity=".55"/>'
        f'<ellipse cx="600" cy="900" rx="300" ry="22" fill="{CARVAO}" opacity=".06"/>'
        f'<text x="600" y="430" text-anchor="middle" font-family="{SANS}" font-weight="600" '
        f'font-size="22" letter-spacing="5" fill="{NEVOA}">{escape(familia.upper())}</text>'
        f'<line x1="560" y1="470" x2="640" y2="470" stroke="{LATAO}" stroke-width="2"/>'
        + _texto_central(nome, CARVAO, 580, 84)
        + _wordmark(600, 1060, NEVOA)
    )
    return _svg(1200, 1200, corpo, f"{nome} — foto de estúdio em breve")


def _paisagem(largura: int, altura: int, terreno: str, fundo: str, titulo: str,
              rotulo: str, sub: str = "") -> str:
    silhueta = SILHUETAS.get(terreno, SILHUETAS["neve"])
    escala_x, escala_y = largura / 1200, altura / 1200
    sol_y = int(altura * 0.38)
    corpo = (
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{fundo}"/><stop offset="1" stop-color="{CARVAO}"/>'
        f"</linearGradient></defs>"
        f'<rect width="{largura}" height="{altura}" fill="url(#g)"/>'
        f'<circle cx="{int(largura * 0.72)}" cy="{sol_y}" r="{int(min(largura, altura) * 0.07)}" '
        f'fill="{LATAO}" opacity=".55"/>'
        f'<path d="{silhueta}" transform="scale({escala_x:.4f} {escala_y:.4f})" '
        f'fill="{CARVAO}" opacity=".78"/>'
        f'<path d="{silhueta}" transform="translate(0 {int(altura * 0.06)}) '
        f'scale({escala_x:.4f} {escala_y:.4f})" fill="{CARVAO}" opacity=".9"/>'
    )
    tamanho = int(min(largura, altura) * 0.075)
    base_y = int(altura * 0.82)
    if rotulo:
        corpo += (
            f'<text x="{int(largura * 0.06)}" y="{base_y - tamanho - 10}" font-family="{SANS}" '
            f'font-weight="600" font-size="{max(14, tamanho // 4)}" letter-spacing="4" '
            f'fill="{LATAO}">{escape(rotulo.upper())}</text>'
        )
    corpo += (
        f'<text x="{int(largura * 0.06)}" y="{base_y}" font-family="{SERIFA}" font-weight="300" '
        f'font-size="{tamanho}" fill="{MARFIM}">{escape(titulo)}</text>'
    )
    if sub:
        corpo += (
            f'<text x="{int(largura * 0.06)}" y="{base_y + int(tamanho * 0.7)}" '
            f'font-family="{SANS}" font-size="{max(14, tamanho // 3)}" fill="{MARFIM}" '
            f'opacity=".75">{escape(sub)}</text>'
        )
    return _svg(largura, altura, corpo, f"{titulo} — imagem ilustrativa")


def lifestyle(nome: str, terreno: str, familia: str) -> str:
    return _paisagem(1200, 1200, terreno, VERDE, nome, familia, "Em uso — foto em breve")


def detalhe(nome: str, acabamento: str) -> str:
    linhas = "".join(
        f'<line x1="{x}" y1="0" x2="{x - 600}" y2="1200" stroke="{LATAO}" '
        f'stroke-width="1" opacity=".18"/>'
        for x in range(0, 1900, 28)
    )
    corpo = (
        f'<rect width="1200" height="1200" fill="{GRAFITE}"/>{linhas}'
        f'<rect x="300" y="420" width="600" height="360" fill="{CARVAO}" opacity=".85"/>'
        f'<text x="600" y="520" text-anchor="middle" font-family="{SANS}" font-weight="600" '
        f'font-size="20" letter-spacing="5" fill="{LATAO}">DETALHE</text>'
        + _texto_central(acabamento[:40], MARFIM, 610, 46)
        + _wordmark(600, 740, NEVOA, 20)
    )
    return _svg(1200, 1200, corpo, f"{nome} — detalhe do acabamento")


def tile_familia(nome: str, terreno: str) -> str:
    return _paisagem(1200, 1200, terreno, VERDE, nome, "Coleção")


def banner(nome: str, terreno: str, tagline: str) -> str:
    return _paisagem(2100, 900, terreno, VERDE, nome, "Coleção", tagline)


def cartao_expedicao(nome: str, terreno: str, sub: str) -> str:
    return _paisagem(960, 1200, terreno, GRAFITE, nome, "Expedição", sub)


def acesso() -> str:
    return _paisagem(900, 1200, "neve", VERDE, "Bem-vindo de volta", "DROP")


def gravar(caminho: Path, conteudo: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo, encoding="utf-8")
