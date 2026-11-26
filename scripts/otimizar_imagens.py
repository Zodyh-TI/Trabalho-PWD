"""Converte as fotos brutas em WebP otimizado, nas duas larguras do site.

    python -m scripts.otimizar_imagens            # processa tudo em brutos/
    python -m scripts.otimizar_imagens --forcar   # refaz mesmo o que já existe

Coloque em `brutos/` (fora do Git) os arquivos com o nome do destino, em
qualquer formato que o Pillow abra (png, jpg, webp):

    brutos/prancha-avalanche-carbon-packshot.png   -> produto (quadrado)
    brutos/prancha-avalanche-carbon-lifestyle.jpg  -> produto (quadrado)
    brutos/prancha-avalanche-carbon-detalhe.png    -> produto (quadrado)
    brutos/familia-neve.png                        -> marca 1:1
    brutos/expedicao-alpes.png                     -> marca 4:5
    brutos/banner-neve.png                         -> marca 21:9
    brutos/acesso.png                              -> marca 3:4
    brutos/hero-snowboard-poster.png               -> marca 16:9

Cada um vira `<nome>.webp` (1200 px de largura) e `<nome>-600.webp`, com
qualidade ~80 e teto de ~180 KB — a qualidade desce até caber. Depois rode
`python -m scripts.seed` para o banco apontar para as fotos novas.

Pillow fica só no requirements-dev.txt: o servidor nunca converte imagem.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image, ImageFile, ImageOps

# Fotos exportadas por alguns geradores chegam com o fim do JPEG cortado;
# o Pillow recusa por padrão, mas a imagem está inteira na prática.
ImageFile.LOAD_TRUNCATED_IMAGES = True

RAIZ = Path(__file__).resolve().parent.parent
BRUTOS = RAIZ / "brutos"
IMG = RAIZ / "web" / "static" / "img"

LARGURAS = (1200, 600)
TETO_BYTES = 180 * 1024
SUFIXOS_PRODUTO = ("-packshot", "-lifestyle", "-detalhe")
PROPORCOES = {
    "familia-": (1, 1),
    "expedicao-": (4, 5),
    "banner-": (21, 9),
    "acesso": (3, 4),
    "hero-": (16, 9),
}


def destino_e_proporcao(stem: str) -> tuple[Path, tuple[int, int]] | None:
    for sufixo in SUFIXOS_PRODUTO:
        if stem.endswith(sufixo):
            slug = stem.removesuffix(sufixo)
            return IMG / "produtos" / slug / f"{stem}.webp", (1, 1)
    for prefixo, proporcao in PROPORCOES.items():
        if stem.startswith(prefixo):
            return IMG / "marca" / f"{stem}.webp", proporcao
    return None


def recortar(imagem: Image.Image, proporcao: tuple[int, int]) -> Image.Image:
    """Recorte central na proporção pedida (sem distorcer)."""
    w, h = imagem.size
    alvo = proporcao[0] / proporcao[1]
    if w / h > alvo:
        nova_w = int(h * alvo)
        x = (w - nova_w) // 2
        return imagem.crop((x, 0, x + nova_w, h))
    nova_h = int(w / alvo)
    y = (h - nova_h) // 2
    return imagem.crop((0, y, w, y + nova_h))


def salvar_webp(imagem: Image.Image, caminho: Path, largura: int) -> int:
    copia = imagem.copy()
    if copia.width > largura:
        copia = copia.resize((largura, round(copia.height * largura / copia.width)), Image.LANCZOS)
    for qualidade in (80, 74, 68, 62, 56, 50):
        buffer = io.BytesIO()
        copia.save(buffer, "WEBP", quality=qualidade, method=6)
        if buffer.tell() <= TETO_BYTES:
            break
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(buffer.getvalue())
    return buffer.tell()


def processar(arquivo: Path, forcar: bool = False) -> str | None:
    alvo = destino_e_proporcao(arquivo.stem)
    if alvo is None:
        return f"ignorado (nome fora do padrão): {arquivo.name}"
    destino, proporcao = alvo
    if destino.exists() and not forcar:
        return None
    with Image.open(arquivo) as bruta:
        imagem = recortar(ImageOps.exif_transpose(bruta).convert("RGB"), proporcao)
    grande = salvar_webp(imagem, destino, LARGURAS[0])
    pequena = salvar_webp(imagem, destino.with_name(f"{destino.stem}-600.webp"), LARGURAS[1])
    return f"{destino.relative_to(RAIZ)}  {grande // 1024} KB / {pequena // 1024} KB"


def main() -> None:
    forcar = "--forcar" in sys.argv
    if not BRUTOS.exists():
        print("Crie a pasta brutos/ e coloque as fotos lá (veja o topo deste arquivo).")
        return
    extensoes = {".png", ".jpg", ".jpeg", ".webp"}
    for arquivo in sorted(BRUTOS.iterdir()):
        if arquivo.suffix.lower() in extensoes:
            linha = processar(arquivo, forcar)
            if linha:
                print(linha)
    total = sum(p.stat().st_size for p in IMG.rglob("*") if p.is_file())
    print(f"Total em web/static/img: {total / 1024 / 1024:.1f} MB (orçamento: 40 MB)")


if __name__ == "__main__":
    main()
