"""Rastreamento: o itinerário e onde a encomenda está nele.

A loja despacha de Zurique. O trajeto tem dois trechos — o voo até Guarulhos
e o rodoviário de Guarulhos até a cidade do CEP — e oito paradas entre a
fábrica e a porta.

O que é simulado, e assumido como tal
-------------------------------------
Num sistema real cada parada chega por webhook da transportadora, com hora
própria, e a loja só guarda o que recebeu. Aqui não há transportadora: a
posição é **derivada do tempo decorrido** desde o pagamento, por uma tabela
de durações declarada abaixo.

Isso tem uma vantagem sobre inventar um job que grava paradas falsas: a
função é pura e determinística, dá para testar "aos 95 segundos a encomenda
está em voo, 62% do trecho" sem relógio, sem banco e sem esperar. E o dia em
que existir transportadora de verdade, o que muda é a origem dos carimbos —
o itinerário e a régua continuam valendo.

As durações são comprimidas de propósito: o trajeto inteiro leva pouco mais
de três minutos, porque uma demonstração em que o avião chega em dois dias
não demonstra nada.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Trecho(StrEnum):
    """Onde a encomenda se move. `None` de trecho = parada em solo firme."""

    AR = "ar"
    SOLO = "solo"


class Etapa(StrEnum):
    FABRICA = "fabrica"
    EMBARQUE = "embarque"
    VOO = "voo"
    POUSO = "pouso"
    ALFANDEGA = "alfandega"
    TRANSITO = "transito"
    ENTREGA = "entrega"
    ENTREGUE = "entregue"


@dataclass(frozen=True, slots=True)
class Ponto:
    """Um lugar no mapa. `lat`/`lon` em graus decimais."""

    nome: str
    uf: str
    lat: float
    lon: float


#: A fábrica. Tudo sai daqui.
ZURIQUE = Ponto(nome="Zurique", uf="CH", lat=47.3769, lon=8.5417)

#: A escala. Todo pacote entra no país por Guarulhos.
#:
#: O nome é "Guarulhos" e não "São Paulo" porque é o aeroporto, não a
#: cidade — as paradas já diziam "Guarulhos (GRU)" e só este ponto discordava.
#: Ficou visível quando o mapa passou a desenhar rótulo: com o destino em São
#: Paulo, escala e destino são pontos a 20 km um do outro e a tela imprimia
#: "São Paulo" duas vezes, uma em cima da outra.
GUARULHOS = Ponto(nome="Guarulhos", uf="SP", lat=-23.4356, lon=-46.4731)


@dataclass(frozen=True, slots=True)
class Parada:
    etapa: Etapa
    rotulo: str
    #: Texto do lugar. `{destino}` é trocado pela cidade do CEP.
    onde: str
    #: Quanto esta parada dura, em segundos de demonstração.
    duracao: int
    #: Em que trecho a encomenda está *durante* esta parada.
    trecho: Trecho | None = None


#: O itinerário, em ordem. A última parada não tem duração: é o fim.
#:
#: O voo é a parada mais longa de propósito — é o trecho que a tela desenha
#: e o único em que olhar o avião andar tem graça.
ITINERARIO: tuple[Parada, ...] = (
    Parada(Etapa.FABRICA, "Saiu da fábrica", "Zurique, CH", 12),
    Parada(Etapa.EMBARQUE, "Embarcado", "Aeroporto de Zurique (ZRH)", 15),
    Parada(Etapa.VOO, "Em voo", "Sobre o Atlântico", 70, Trecho.AR),
    Parada(Etapa.POUSO, "Pousou no Brasil", "Guarulhos (GRU)", 12),
    Parada(Etapa.ALFANDEGA, "Liberado na alfândega", "Guarulhos, SP", 20),
    Parada(Etapa.TRANSITO, "A caminho", "Rumo a {destino}", 45, Trecho.SOLO),
    Parada(Etapa.ENTREGA, "Saiu para entrega", "{destino}", 20),
    Parada(Etapa.ENTREGUE, "Entregue", "{destino}", 0),
)

DURACAO_TOTAL = sum(p.duracao for p in ITINERARIO)


#: Cidade de destino por faixa de CEP.
#:
#: Tabela separada da de frete (`services/checkout.py`) de propósito: frete é
#: preço por região, e isto é geografia por cidade. Juntar as duas obrigaria
#: a mesma granularidade nas duas coisas, e elas não têm.
#:
#: A cidade é a capital ou o polo da faixa, não o município exato do CEP —
#: para desenhar um ponto num mapa esquemático, é o que basta.
CIDADES_POR_CEP: tuple[tuple[int, int, Ponto], ...] = (
    (1000000, 9999999, Ponto("São Paulo", "SP", -23.5505, -46.6333)),
    (10000000, 19999999, Ponto("Campinas", "SP", -22.9056, -47.0608)),
    (20000000, 28999999, Ponto("Rio de Janeiro", "RJ", -22.9068, -43.1729)),
    (29000000, 29999999, Ponto("Vitória", "ES", -20.3155, -40.3128)),
    (30000000, 39999999, Ponto("Belo Horizonte", "MG", -19.9167, -43.9345)),
    (40000000, 48999999, Ponto("Salvador", "BA", -12.9777, -38.5016)),
    (49000000, 49999999, Ponto("Aracaju", "SE", -10.9472, -37.0731)),
    (50000000, 56999999, Ponto("Recife", "PE", -8.0476, -34.8770)),
    (57000000, 57999999, Ponto("Maceió", "AL", -9.6658, -35.7353)),
    (58000000, 58999999, Ponto("João Pessoa", "PB", -7.1195, -34.8450)),
    (59000000, 59999999, Ponto("Natal", "RN", -5.7945, -35.2110)),
    (60000000, 63999999, Ponto("Fortaleza", "CE", -3.7319, -38.5267)),
    (64000000, 64999999, Ponto("Teresina", "PI", -5.0892, -42.8019)),
    (65000000, 65999999, Ponto("São Luís", "MA", -2.5297, -44.3028)),
    (66000000, 68899999, Ponto("Belém", "PA", -1.4558, -48.5039)),
    (68900000, 68999999, Ponto("Macapá", "AP", 0.0349, -51.0694)),
    (69000000, 69299999, Ponto("Manaus", "AM", -3.1190, -60.0217)),
    (69300000, 69399999, Ponto("Boa Vista", "RR", 2.8235, -60.6758)),
    (69400000, 69899999, Ponto("Manaus", "AM", -3.1190, -60.0217)),
    (69900000, 69999999, Ponto("Rio Branco", "AC", -9.9747, -67.8100)),
    (70000000, 73699999, Ponto("Brasília", "DF", -15.7939, -47.8828)),
    (73700000, 76799999, Ponto("Goiânia", "GO", -16.6869, -49.2648)),
    (76800000, 76999999, Ponto("Porto Velho", "RO", -8.7619, -63.9039)),
    (77000000, 77999999, Ponto("Palmas", "TO", -10.1849, -48.3336)),
    (78000000, 78999999, Ponto("Cuiabá", "MT", -15.6014, -56.0979)),
    (79000000, 79999999, Ponto("Campo Grande", "MS", -20.4697, -54.6201)),
    (80000000, 87999999, Ponto("Curitiba", "PR", -25.4284, -49.2733)),
    (88000000, 89999999, Ponto("Florianópolis", "SC", -27.5954, -48.5480)),
    (90000000, 99999999, Ponto("Porto Alegre", "RS", -30.0346, -51.2177)),
)


class CepForaDeCoberturaError(Exception):
    """CEP que não cai em nenhuma faixa conhecida."""


def destino_por_cep(cep: str) -> Ponto:
    digitos = "".join(c for c in cep if c.isdigit())
    if len(digitos) != 8:
        raise CepForaDeCoberturaError(f"CEP inválido: {cep}")

    numero = int(digitos)
    for inicio, fim, ponto in CIDADES_POR_CEP:
        if inicio <= numero <= fim:
            return ponto
    raise CepForaDeCoberturaError(f"CEP fora das faixas atendidas: {cep}")


@dataclass(frozen=True, slots=True)
class Posicao:
    """Onde a encomenda está, num instante."""

    etapa: Etapa
    #: Índice da parada atual em ITINERARIO.
    indice: int
    #: Quanto da parada atual já passou, de 0 a 1.
    fracao: float
    #: Em que trecho ela se move agora, se estiver se movendo.
    trecho: Trecho | None
    entregue: bool

    @property
    def concluidas(self) -> int:
        """Quantas paradas já ficaram para trás."""
        return self.indice


def posicao_em(decorrido: float) -> Posicao:
    """A posição depois de `decorrido` segundos desde o pagamento.

    Antes do pagamento não existe encomenda, então `decorrido` negativo é
    tratado como zero — a alternativa seria estourar numa consulta de tela,
    que é o pior lugar para descobrir um relógio fora de sincronia.
    """
    restante = max(decorrido, 0.0)

    for i, parada in enumerate(ITINERARIO):
        if parada.duracao == 0:
            break
        if restante < parada.duracao:
            return Posicao(
                etapa=parada.etapa,
                indice=i,
                fracao=restante / parada.duracao,
                trecho=parada.trecho,
                entregue=False,
            )
        restante -= parada.duracao

    ultima = len(ITINERARIO) - 1
    return Posicao(
        etapa=ITINERARIO[ultima].etapa,
        indice=ultima,
        fracao=1.0,
        trecho=None,
        entregue=True,
    )


def inicio_de(indice: int) -> int:
    """Em que segundo do trajeto a parada `indice` começa.

    Serve para carimbar cada parada já cumprida com a hora em que ela
    aconteceu, em vez de mostrar oito vezes a mesma hora do pagamento.
    """
    return sum(p.duracao for p in ITINERARIO[:indice])
