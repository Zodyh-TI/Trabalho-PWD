"""Gera `docs/prompts-imagens.md`: um prompt pronto por foto do site.

    python -m scripts.prompts_imagens

Copie cada prompt num gerador de imagem (ChatGPT/DALL·E, Gemini/Imagen,
Midjourney, Leonardo, Firefly), salve o resultado em `brutos/` com o nome
indicado e rode `python -m scripts.otimizar_imagens` e `python -m scripts.seed`.
"""

from __future__ import annotations

from pathlib import Path

from scripts.catalogo import EXPEDICOES, FAMILIAS, MODALIDADES, PRODUTOS

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "docs" / "prompts-imagens.md"

NEGATIVO = ("no real brand logos, no text, no watermark, no distorted hands, "
            "no visible faces, no cartoon")
ESTILO = ("high-end editorial style similar to luxury watch advertising, photorealistic, 8k, "
          "sharp focus, muted elegant color grading")


def prompt_produto(en: str, acabamento: str, modo: str, formato: str = "square format") -> str:
    return (
        f"Luxury product photography of {en}, {acabamento}, original design with no logos or "
        f"brand names except a small minimal 'DROP' wordmark, {modo}, {ESTILO}, {formato}."
    )


def gerar() -> str:
    familia_da_mod = {m[0]: m[2] for m in MODALIDADES}
    cena_da_familia = {f["slug"]: f["cena"] for f in FAMILIAS}
    linhas = [
        "# Prompts das imagens da DROP",
        "",
        "Gerado por `python -m scripts.prompts_imagens`. Uma linha por arquivo.",
        "",
        "1. Cole o prompt num gerador de imagem e use o **negativo** abaixo.",
        "2. Salve o resultado em `brutos/` com o nome da coluna *Arquivo* (png ou jpg).",
        "3. Rode `python -m scripts.otimizar_imagens` e depois `python -m scripts.seed`.",
        "",
        f"**Negativo (todas):** {NEGATIVO}",
        "",
        "## Produtos (3 fotos cada, quadradas)",
        "",
        "| Arquivo | Prompt |",
        "|---|---|",
    ]
    for p in PRODUTOS:
        cena = p.cena or cena_da_familia[familia_da_mod[p.modalidade]]
        modos = {
            "packshot": "front view, centered, seamless ivory background #F5F2EA, soft studio "
                        "lighting, subtle contact shadow",
            "lifestyle": f"being used in {cena}, cinematic golden hour light, athlete seen "
                         "from behind, epic landscape",
            "detalhe": f"extreme macro close-up of {p.macro or p.acabamento}",
        }
        for tipo, modo in modos.items():
            linhas.append(f"| `{p.slug}-{tipo}.png` | {prompt_produto(p.en, p.acabamento, modo)} |")

    linhas += ["", "## Marca", "", "| Arquivo | Prompt |", "|---|---|"]
    for f in FAMILIAS:
        cena = f["cena"]
        linhas.append(
            f"| `familia-{f['slug']}.png` | Editorial luxury sports photograph of {cena}, "
            f"athlete seen from behind or no people, cinematic golden hour light, {ESTILO}, "
            f"square format. |"
        )
        linhas.append(
            f"| `banner-{f['slug']}.png` | Wide panoramic editorial photograph of {cena}, "
            f"vast negative space on the left for a headline, {ESTILO}, 21:9 ultra-wide format. |"
        )
    for slug, _nome, _sub, cena in EXPEDICOES:
        linhas.append(
            f"| `expedicao-{slug}.png` | Editorial travel photograph of {cena}, small figure "
            f"of an explorer seen from behind, cinematic light, {ESTILO}, 4:5 portrait format. |"
        )
    linhas.append(
        f"| `acesso.png` | Editorial photograph of a lone snowboarder seen from behind on a "
        f"snowy summit at dawn, calm and quiet mood, {ESTILO}, 3:4 portrait format. |"
    )
    linhas.append("")
    return "\n".join(linhas)


def main() -> None:
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    SAIDA.write_text(gerar(), encoding="utf-8")
    print(f"Escrito {SAIDA.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
