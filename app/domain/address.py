"""Endereço de entrega.

Existe como tipo próprio, e não como seis strings soltas no pedido, porque
três lugares diferentes precisam da mesma resposta para "como se escreve
isto": o comprovante que vai por e-mail, a página do pedido e o rastreio.
Três formatações independentes divergem — e divergem no detalhe que ninguém
testa, como a vírgula antes do número.

Não há validação de CEP aqui: quem sabe se o CEP é atendido é
`app.domain.tracking`, que tem a tabela de faixas. Endereço não valida CEP,
endereço guarda CEP.
"""

from __future__ import annotations

from dataclasses import dataclass

#: As 27 unidades federativas. Serve para recusar "SP " com espaço, "sp"
#: minúsculo e o dedo escorregado em "SQ" — o formulário do front oferece
#: uma lista, mas o servidor não confia no front por princípio.
UFS: frozenset[str] = frozenset({
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
    "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO",
})


class EnderecoInvalidoError(ValueError):
    """Endereço que não dá para entregar."""


@dataclass(frozen=True, slots=True)
class Endereco:
    """Endereço brasileiro, no mínimo que a entrega exige.

    `complemento` é o único opcional de verdade: apartamento, bloco e "fundos"
    não existem em todo endereço, e exigir preenchimento de campo que muitas
    vezes não tem conteúdo ensina a pessoa a escrever "-" ali.
    """

    logradouro: str
    numero: str
    bairro: str
    cidade: str
    uf: str
    cep: str
    complemento: str = ""

    def __post_init__(self) -> None:
        for campo in ("logradouro", "numero", "bairro", "cidade"):
            if not getattr(self, campo).strip():
                raise EnderecoInvalidoError(f"{campo} é obrigatório")
        if self.uf not in UFS:
            raise EnderecoInvalidoError(f"UF desconhecida: {self.uf!r}")

    @classmethod
    def limpo(
        cls,
        *,
        logradouro: str,
        numero: str,
        bairro: str,
        cidade: str,
        uf: str,
        cep: str,
        complemento: str = "",
    ) -> Endereco:
        """Constrói normalizando o que veio do formulário.

        A UF sobe para maiúscula aqui e não no schema de entrada: quem define
        que UF é maiúscula é o domínio, e o dia em que houver uma segunda
        porta de entrada (importação de planilha, painel administrativo) ela
        não vai lembrar de repetir a regra.
        """
        return cls(
            logradouro=logradouro.strip(),
            numero=numero.strip(),
            bairro=bairro.strip(),
            cidade=cidade.strip(),
            uf=uf.strip().upper(),
            cep=cep.strip(),
            complemento=complemento.strip(),
        )

    @property
    def linha_1(self) -> str:
        """Logradouro, número e complemento — a linha que o carteiro lê primeiro."""
        base = f"{self.logradouro}, {self.numero}"
        return f"{base} — {self.complemento}" if self.complemento else base

    @property
    def linha_2(self) -> str:
        """Bairro, cidade/UF e CEP."""
        return f"{self.bairro} · {self.cidade}/{self.uf} · CEP {self.cep}"

    def uma_linha(self) -> str:
        return f"{self.linha_1} — {self.linha_2}"
