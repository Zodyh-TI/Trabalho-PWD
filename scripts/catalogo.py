"""O catálogo da DROP: 6 famílias, 24 produtos, todos originais.

Só dados. Quem lê é o `scripts/seed.py` (banco) e o
`scripts/prompts_imagens.py` (o roteiro das fotos em `docs/`). Um lugar só
para o texto do produto e para o prompt da foto dele: quando um muda, o outro
está ao lado.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# ------------------------------------------------------------------ famílias

FAMILIAS: list[dict[str, str]] = [
    {
        "slug": "neve", "name": "Neve", "accent": "#0F3B2E",
        "tagline": "A linha mais limpa da montanha.",
        "summary": "Pranchas, esquis e camadas técnicas para quem desce antes de o sol bater.",
        "cena": "a steep untracked powder slope in the Alps",
    },
    {
        "slug": "montanha", "name": "Montanha", "accent": "#2A2A2A",
        "tagline": "Pedra, raiz e gravidade.",
        "summary": "Downhill e escalada com equipamento que aguenta o terreno que você escolhe.",
        "cena": "a rocky alpine ridge trail at dusk",
    },
    {
        "slug": "mar", "name": "Mar", "accent": "#0F3B2E",
        "tagline": "A onda não espera.",
        "summary": "Surf, kite e wake: peças feitas à mão para a água fria e a água grande.",
        "cena": "a long glassy ocean wave in Hawaii",
    },
    {
        "slug": "ar", "name": "Ar", "accent": "#2A2A2A",
        "tagline": "Quatro mil metros de silêncio.",
        "summary": "Parapente e queda livre, com instrumentos que você confia de olhos fechados.",
        "cena": "the open sky above a mountain valley",
    },
    {
        "slug": "expedicao", "name": "Expedição de Luxo", "accent": "#B08D57",
        "tagline": "O que vai na mochila de quem volta.",
        "summary": "Relojoaria, ótica e couro para as viagens que viram história.",
        "cena": "a high-altitude glacier camp in Patagonia",
    },
    {
        "slug": "clube", "name": "Clube", "accent": "#0F3B2E",
        "tagline": "Tradição, com o mesmo pulso.",
        "summary": "Golfe, polo e vela: os esportes de clube tratados como esporte de verdade.",
        "cena": "a manicured golf course at sunrise",
    },
]

# --------------------------------------------------------------- modalidades
# (slug, nome, família, terreno, tagline)

MODALIDADES: list[tuple[str, str, str, str, str]] = [
    ("snowboard", "Snowboard", "neve", "neve", "Uma prancha, a montanha inteira."),
    ("esqui", "Esqui", "neve", "neve", "Freeride fora da pista marcada."),
    ("downhill", "Downhill", "montanha", "terra", "A trilha mais rápida é a de descida."),
    ("escalada", "Escalada", "montanha", "rocha", "Cada metro conquistado na mão."),
    ("surf", "Surf", "mar", "mar", "Shape artesanal, onda de verdade."),
    ("kitesurf", "Kitesurf", "mar", "mar", "O vento como motor."),
    ("wakeboard", "Wakeboard", "mar", "mar", "A esteira perfeita, todas as vezes."),
    ("parapente", "Parapente", "ar", "ar", "Térmica após térmica."),
    ("paraquedismo", "Paraquedismo", "ar", "ar", "A queda livre, feita sob medida."),
    ("alta-montanha", "Alta montanha", "expedicao", "neve", "Instrumentos para o ar rarefeito."),
    ("travessia", "Travessia", "expedicao", "rocha", "O que atravessa o mundo com você."),
    ("golfe", "Golfe", "clube", "gramado", "Precisão forjada."),
    ("hipismo", "Hipismo", "clube", "gramado", "O couro que conversa com o cavalo."),
    ("vela", "Vela", "clube", "mar", "Regata é esporte de contato com o vento."),
    ("viagem", "Viagem", "clube", "asfalto", "O equipamento chega antes de você."),
]


@dataclass(frozen=True)
class ProdutoSeed:
    slug: str
    nome: str
    modalidade: str
    tipo: str  # equipamento | vestuario
    linha: str
    preco: int  # reais
    medidas: list[str]
    cores: list[str]
    descricao: str
    specs: list[tuple[str, str]]
    limitada: bool = False
    # Para o prompt das fotos (em inglês, como os geradores preferem).
    en: str = ""
    acabamento: str = ""
    macro: str = ""
    cena: str = ""
    extra: dict[str, str] = field(default_factory=dict)


PRODUTOS: list[ProdutoSeed] = [
    # ------------------------------------------------------------------ neve
    ProdutoSeed(
        "prancha-avalanche-carbon", "Prancha Avalanche Carbon", "snowboard", "equipamento",
        "Snowboard em fibra de carbono", 8900, ["154", "158", "162"], ["Carbono"],
        "Laminada à mão em trama de carbono sobre núcleo de freixo e paulownia, a "
        "Avalanche responde ao menor movimento do tornozelo e devolve energia na saída "
        "de cada curva. É rígida onde precisa ser e generosa onde a neve pede perdão.\n\n"
        "A base sinterizada de alta densidade segura a parafina por mais tempo, e as "
        "bordas de aço temperado mordem o gelo duro da manhã sem hesitar. Numerada à "
        "mão no dorso: uma série curta, feita para durar várias temporadas.",
        [("Perfil", "Camber híbrido"), ("Núcleo", "Freixo e paulownia"),
         ("Laminado", "Carbono biaxial"), ("Base", "Sinterizada 8000"), ("Peso (158)", "2,9 kg")],
        limitada=True, en="carbon fiber snowboard", acabamento="woven carbon fiber top sheet",
        macro="woven carbon fiber weave and steel edge", cena="a steep powder couloir in the Alps",
    ),
    ProdutoSeed(
        "esqui-summit-titanal", "Esqui Summit Titanal", "esqui", "equipamento",
        "Par de esquis freeride", 9700, ["172", "180", "188"], ["Grafite"],
        "Duas lâminas de Titanal envolvem o núcleo de madeira e dão ao Summit a calma de "
        "um esqui de pista em velocidade de freeride. A cintura de 106 mm flutua na neve "
        "fresca e ainda segura a borda quando a encosta endurece.\n\n"
        "O rocker suave na ponta perdoa a linha mal lida; a cauda firme termina a curva "
        "com autoridade. Um esqui para quem gosta de escolher o próprio caminho.",
        [("Cintura", "106 mm"), ("Raio (180)", "19 m"), ("Laminado", "Titanal duplo"),
         ("Perfil", "Rocker na ponta, camber no centro"), ("Peso (180)", "2,1 kg por esqui")],
        en="pair of freeride skis", acabamento="brushed graphite titanal top sheet",
        macro="titanal layer and wood core sidewall", cena="deep powder off-piste in the Alps",
    ),
    ProdutoSeed(
        "jaqueta-couloir-3l", "Jaqueta Couloir 3L", "esqui", "vestuario",
        "Jaqueta técnica impermeável", 4600, ["M", "G"], ["Verde alpino", "Carvão"],
        "Membrana de três camadas, costuras seladas e um corte pensado para quem passa o "
        "dia inteiro em movimento. A Couloir protege da nevasca sem transformar a subida "
        "numa sauna: as aberturas sob os braços resolvem o calor em um gesto.\n\n"
        "O capuz acomoda o capacete, os bolsos ficam acima da cadeirinha e os zíperes "
        "funcionam de luva. Discreta na cidade, impecável no cume.",
        [("Membrana", "3 camadas, 28.000 mm"), ("Respirabilidade", "25.000 g/m²/24h"),
         ("Costuras", "Termosseladas"), ("Capuz", "Compatível com capacete")],
        en="technical three-layer ski shell jacket", acabamento="matte waterproof fabric",
        macro="taped seams and waterproof zipper", cena="a windy alpine ridge in a snowstorm",
    ),
    ProdutoSeed(
        "capacete-whiteout-mips", "Capacete Whiteout MIPS", "snowboard", "equipamento",
        "Capacete com sistema MIPS", 2300, ["P", "M", "G"], ["Marfim"],
        "Casco híbrido, forro removível e o sistema MIPS, que reduz a rotação transmitida "
        "à cabeça em impactos oblíquos. O Whiteout pesa pouco, ventila bem e some da "
        "cabeça depois da primeira descida.\n\n"
        "Ajuste micrométrico na nuca, protetores de orelha compatíveis com áudio e uma "
        "integração exata com os óculos da casa.",
        [("Proteção", "MIPS"), ("Casco", "Policarbonato + EPS"), ("Ventilação", "12 entradas"),
         ("Peso (M)", "420 g")],
        en="ski and snowboard helmet", acabamento="matte ivory shell",
        macro="ventilation slider and stitched ear pad", cena="a sunny ski slope at golden hour",
    ),
    # -------------------------------------------------------------- montanha
    ProdutoSeed(
        "bike-descida-dh9", "Bike Descida DH-9", "downhill", "equipamento",
        "Mountain bike downhill full suspension", 38000, ["M", "G", "GG"], ["Carvão"],
        "Quadro em carbono, 200 mm de curso e uma geometria que só faz sentido apontada "
        "para baixo. A DH-9 nasceu nas pistas de Copa do Mundo e foi refinada para quem "
        "quer a mesma precisão sem a equipe de mecânicos atrás.\n\n"
        "Suspensão progressiva, freios de quatro pistões e rodas de 29 polegadas que "
        "passam por cima do que a trilha colocar no caminho.",
        [("Quadro", "Carbono monocoque"), ("Curso", "200 mm / 200 mm"),
         ("Rodas", "29\""), ("Freios", "Hidráulicos, 4 pistões"), ("Peso (G)", "16,4 kg")],
        en="full suspension downhill mountain bike", acabamento="matte black carbon frame",
        macro="carbon frame junction and suspension linkage", cena="a steep forest downhill trail",
    ),
    ProdutoSeed(
        "capacete-ridge-full-face", "Capacete Ridge Full-Face", "downhill", "equipamento",
        "Capacete integral em carbono", 3200, ["M", "G"], ["Carvão", "Latão"],
        "Integral em carbono com queixeira reforçada e ventilação canalizada: o Ridge "
        "protege como capacete de motocross e respira como capacete de trilha.\n\n"
        "Forro antibacteriano removível, viseira ajustável sem ferramentas e fecho "
        "magnético que se opera de luva.",
        [("Casco", "Carbono"), ("Certificação", "ASTM F1952"), ("Ventilação", "18 entradas"),
         ("Peso (M)", "980 g")],
        en="carbon full-face mountain bike helmet", acabamento="carbon shell with brass accents",
        macro="carbon weave and magnetic buckle", cena="a dusty bike park at sunset",
    ),
    ProdutoSeed(
        "kit-cume", "Kit Cume de Escalada", "escalada", "equipamento",
        "Cadeirinha, mosquetões e freio", 2900, ["P/M", "G/GG"], ["Grafite"],
        "Tudo o que a via pede, num estojo só: cadeirinha leve com fivelas de ajuste "
        "rápido, quatro mosquetões de trava automática e um freio assistido que segura "
        "a queda sem drama.\n\n"
        "As peças em alumínio anodizado grafite foram escolhidas pelo peso e pela "
        "pegada — não pelo catálogo.",
        [("Cadeirinha", "380 g, 4 porta-materiais"), ("Mosquetões", "4 × trava automática"),
         ("Freio", "Assistido, corda 8,9–10,5 mm"), ("Norma", "EN 12277 / EN 362")],
        en="climbing harness with carabiners and belay device",
        acabamento="graphite anodized aluminum", macro="anodized carabiner gate",
        cena="a granite rock face in Patagonia",
    ),
    ProdutoSeed(
        "luvas-grip-leather", "Luvas Grip Leather", "downhill", "vestuario",
        "Luvas em couro de cabra", 690, ["P", "M", "G"], ["Caramelo"],
        "Couro de cabra fino na palma, malha respirável no dorso e um punho que não "
        "aperta. As Grip Leather devolvem a sensação do guidão e do freio sem abrir mão "
        "da proteção.\n\n"
        "Pontas compatíveis com tela e costura invertida para que nada incomode depois "
        "de três horas de trilha.",
        [("Palma", "Couro de cabra"), ("Dorso", "Malha respirável"),
         ("Pontas", "Compatíveis com tela")],
        en="leather riding gloves", acabamento="caramel goat leather",
        macro="leather stitching on the palm", cena="a mountain bike trail in autumn",
    ),
    # -------------------------------------------------------------------- mar
    ProdutoSeed(
        "prancha-tubo-gold", "Prancha Tubo Gold", "surf", "equipamento",
        "Surf shortboard artesanal", 6400, ["5'10\"", "6'0\"", "6'2\""], ["Marfim e ouro"],
        "Moldada à mão por um único shaper, a Tubo Gold tem rocker acentuado para "
        "entrar cedo e sair limpa do tubo. A laminação com fios de fibra dourada não é "
        "enfeite: é reforço onde a prancha mais trabalha.\n\n"
        "Cada uma é assinada e numerada. Quando acaba a série, acaba.",
        [("Construção", "PU com resina epóxi"), ("Rabeta", "Squash"),
         ("Quilhas", "Thruster, sistema FCS II"), ("Volume (6'0\")", "28,5 L")],
        limitada=True, en="handshaped surfboard", acabamento="ivory resin with gold fiber inlay",
        macro="gold fiber inlay under glossy resin", cena="a barreling wave in Hawaii",
    ),
    ProdutoSeed(
        "kite-vendaval-12m", "Kite Vendaval 12m", "kitesurf", "equipamento",
        "Kite de alta performance", 11500, ["12 m"], ["Verde alpino", "Marfim"],
        "Cinco costelas, tecido de alta tenacidade e uma resposta de barra que "
        "transforma rajada em altura. O Vendaval relança sozinho da água e mantém a "
        "potência estável quando o vento muda de ideia.\n\n"
        "Acompanha bolsa, bomba e linhas pré-esticadas.",
        [("Área", "12 m²"), ("Costelas", "5"), ("Vento", "14–28 nós"), ("Peso", "4,1 kg")],
        en="kitesurfing kite", acabamento="alpine green and ivory canopy",
        macro="reinforced leading edge stitching", cena="a turquoise lagoon with strong wind",
    ),
    ProdutoSeed(
        "wetsuit-abissal-43", "Wetsuit Abissal 4/3", "surf", "vestuario",
        "Neoprene 4/3 de costura selada", 3100, ["P", "M", "G", "GG"], ["Preto"],
        "Neoprene de células fechadas, forro térmico no tronco e entrada pelo peito sem "
        "zíper nas costas. O Abissal deixa a água fria do lado de fora e os ombros "
        "livres para remar a sessão inteira.\n\n"
        "Costuras coladas, cegas e seladas por fita: nenhuma gota entra.",
        [("Espessura", "4 mm tronco / 3 mm membros"), ("Entrada", "Pelo peito"),
         ("Costuras", "Coladas, cegas e seladas"), ("Forro", "Térmico de secagem rápida")],
        en="surf wetsuit", acabamento="matte black neoprene",
        macro="sealed neoprene seam", cena="a cold-water surf break at dawn",
    ),
    ProdutoSeed(
        "wakeboard-esteira-carbon", "Wakeboard Esteira Carbon", "wakeboard", "equipamento",
        "Prancha de wake em carbono", 4800, ["138", "142", "146"], ["Carbono"],
        "Rocker contínuo para um pop previsível e bordas em carbono para cravar a "
        "esteira. A Esteira é leve na mão e pesada na pressão, como uma prancha de "
        "competição deve ser.\n\n"
        "Quatro quilhas moldadas e insertos de aço inox para fixar qualquer bota.",
        [("Rocker", "Contínuo"), ("Construção", "Carbono e núcleo de madeira"),
         ("Quilhas", "4 moldadas + 2 removíveis")],
        en="carbon wakeboard", acabamento="raw carbon top sheet",
        macro="carbon edge and stainless insert", cena="a calm lake behind a boat at sunset",
    ),
    # --------------------------------------------------------------------- ar
    ProdutoSeed(
        "parapente-termica-elite", "Parapente Térmica Elite", "parapente", "equipamento",
        "Vela de parapente EN-B", 24000, ["S", "M", "L"], ["Marfim e latão"],
        "Uma vela EN-B que voa como categoria superior: planeio limpo, giro coordenado e "
        "uma comunicação de freio que diz exatamente o que o ar está fazendo.\n\n"
        "Tecido de baixa porosidade, linhas sem capa no topo e bordo de ataque com "
        "varetas de nitinol que mantêm o perfil inflado mesmo no ar turbulento.",
        [("Homologação", "EN/LTF B"), ("Células", "56"), ("Alongamento", "5,6"),
         ("Peso (M)", "4,6 kg")],
        en="paraglider wing", acabamento="ivory and brass canopy",
        macro="nitinol rods inside the leading edge", cena="soaring over a mountain valley",
    ),
    ProdutoSeed(
        "capacete-ceu-aberto", "Capacete Céu Aberto", "paraquedismo", "equipamento",
        "Capacete de skydive com viseira", 3900, ["M", "G"], ["Carvão", "Marfim"],
        "Fechado, silencioso e com uma viseira que abre com um toque, o Céu Aberto foi "
        "feito para o salto em que você quer ouvir só o altímetro.\n\n"
        "Encaixe interno para dois altímetros sonoros e liberação rápida em uma mão.",
        [("Casco", "Fibra composta"), ("Viseira", "Policarbonato antirrisco"),
         ("Encaixes", "2 altímetros sonoros"), ("Peso (M)", "1,1 kg")],
        en="skydiving helmet with visor", acabamento="glossy charcoal shell",
        macro="visor hinge and brass hardware", cena="freefall above the clouds",
    ),
    ProdutoSeed(
        "macacao-queda-livre", "Macacão Queda Livre", "paraquedismo", "vestuario",
        "Macacão de skydive sob medida", 5200, ["P", "M", "G"], ["Verde alpino"],
        "Cortado a partir das suas medidas, o Queda Livre ajusta a área de arrasto ao "
        "seu peso e ao seu estilo de voo. Tecido de alta resistência no tronco, "
        "lycra nos membros e grips onde a mão do instrutor procura.\n\n"
        "Prazo de confecção de três semanas; a grade abaixo é o ponto de partida.",
        [("Tronco", "Cordura de alta tenacidade"), ("Membros", "Lycra"),
         ("Confecção", "Sob medida, 3 semanas")],
        en="tailored skydiving jumpsuit", acabamento="alpine green technical fabric",
        macro="reinforced grip stitching", cena="a formation skydive over a coastline",
    ),
    ProdutoSeed(
        "altimetro-altura-zero", "Altímetro Altura Zero", "paraquedismo", "equipamento",
        "Altímetro digital de pulso", 2700, ["Único"], ["Titânio", "Carvão"],
        "Leitura legível em qualquer luz, alarmes visuais configuráveis e um registro "
        "de cada salto com velocidade de queda e altura de abertura.\n\n"
        "Caixa em titânio, pulseira de velcro técnico e bateria que dura uma temporada.",
        [("Faixa", "0–9.000 m"), ("Caixa", "Titânio"), ("Registro", "200 saltos"),
         ("Bateria", "Cerca de 12 meses")],
        en="digital wrist altimeter", acabamento="brushed titanium case",
        macro="titanium bezel and display", cena="an open aircraft door at altitude",
    ),
    # ----------------------------------------------------------- expedição
    ProdutoSeed(
        "cronografo-altitude-8848", "Cronógrafo Altitude 8848", "alta-montanha", "equipamento",
        "Relógio de expedição em titânio", 46000, ["42 mm", "44 mm"], ["Titânio escovado"],
        "Caixa em titânio grau 5, cristal de safira e um movimento automático testado a "
        "−30 °C. O 8848 leva no nome a altitude do teto do mundo e foi feito para "
        "funcionar exatamente lá.\n\n"
        "Luneta com escala de altitude, ponteiros luminescentes e pulseira em couro "
        "e titânio. Série numerada, com certificado.",
        [("Caixa", "Titânio grau 5"), ("Cristal", "Safira antirreflexo"),
         ("Movimento", "Automático, 60 h de reserva"), ("Estanqueidade", "200 m")],
        limitada=True, en="titanium expedition chronograph watch",
        acabamento="brushed grade 5 titanium", macro="brushed titanium case and sapphire crystal",
        cena="a climber's wrist on a Himalayan summit ridge",
    ),
    ProdutoSeed(
        "mochila-travessia", "Mochila Travessia", "travessia", "equipamento",
        "Couro italiano e náilon balístico", 7800, ["35 L", "45 L"], ["Carvão", "Caramelo"],
        "Corpo em náilon balístico, base e alças em couro italiano curtido ao vegetal. A "
        "Travessia passa pela esteira do aeroporto e pela trilha do glaciar com a mesma "
        "compostura.\n\n"
        "Compartimento acolchoado para notebook, acesso lateral e uma costura que "
        "envelhece bem — como o couro.",
        [("Corpo", "Náilon balístico 1680D"), ("Couro", "Italiano, curtimento vegetal"),
         ("Notebook", "Até 16\""), ("Peso (35 L)", "1,6 kg")],
        en="luxury travel backpack", acabamento="ballistic nylon with Italian leather",
        macro="saddle-stitched Italian leather strap", cena="a mountain hut in Patagonia",
    ),
    ProdutoSeed(
        "oculos-glacial", "Óculos Glacial", "alta-montanha", "equipamento",
        "Óculos de altitude em titânio", 2900, ["Único"], ["Lente âmbar", "Lente espelhada"],
        "Armação em titânio, protetores laterais removíveis e lentes categoria 4 para a "
        "luz que só existe acima de cinco mil metros.\n\n"
        "Uma releitura dos óculos de glaciar clássicos, com a ótica de agora.",
        [("Armação", "Titânio"), ("Lente", "Categoria 4, UV400"),
         ("Laterais", "Couro, removíveis")],
        en="titanium glacier sunglasses", acabamento="brushed titanium with leather side shields",
        macro="titanium hinge and leather side shield", cena="a sunlit glacier at high altitude",
    ),
    ProdutoSeed(
        "garrafa-termo-artico", "Garrafa Termo Ártico", "travessia", "equipamento",
        "Em aço e couro", 890, ["750 ml", "1 L"], ["Aço e couro"],
        "Parede dupla a vácuo, aço inoxidável escovado e uma capa de couro costurada à "
        "mão. O café continua quente no cume; a água continua fria no deserto.\n\n"
        "Tampa com copo e vedação que não pinga de cabeça para baixo.",
        [("Isolamento", "24 h quente / 48 h frio"), ("Corpo", "Aço inox 18/8"),
         ("Capa", "Couro costurado à mão")],
        en="vacuum insulated steel flask", acabamento="brushed steel with leather sleeve",
        macro="hand-stitched leather sleeve", cena="a snowy camp at sunrise",
    ),
    # ------------------------------------------------------------------ clube
    ProdutoSeed(
        "taco-fairway-forjado", "Taco Fairway Forjado", "golfe", "equipamento",
        "Set de ferros forjados", 19000, ["Destro", "Canhoto"], ["Aço cromado"],
        "Ferros de 4 a PW forjados em aço carbono macio e acabados à mão. O contato é "
        "silencioso, o voo é baixo e a resposta, honesta: o Fairway diz exatamente onde "
        "a bola encontrou a face.\n\n"
        "Hastes de aço e grips em couro; ajuste de lie e loft incluso.",
        [("Composição", "4 a PW (7 tacos)"), ("Cabeça", "Aço carbono forjado"),
         ("Haste", "Aço, flex regular ou stiff"), ("Grip", "Couro")],
        en="forged golf iron set", acabamento="satin chrome forged steel",
        macro="forged iron face grooves", cena="a golf fairway at sunrise",
    ),
    ProdutoSeed(
        "sela-polo-couro-ingles", "Sela Polo Couro Inglês", "hipismo", "equipamento",
        "Sela de polo em couro inglês", 15500, ["17\"", "17,5\"", "18\""], ["Havana"],
        "Couro inglês selecionado, árvore flexível e um assento plano que deixa o "
        "cavaleiro livre para girar no taco. Montada à mão em pequenas séries.\n\n"
        "O couro escurece com o uso e ganha a forma de quem monta.",
        [("Couro", "Inglês, curtimento vegetal"), ("Árvore", "Flexível"),
         ("Assento", "Plano, de polo")],
        limitada=True, en="leather polo saddle", acabamento="havana brown English leather",
        macro="saddle stitching on English leather", cena="a polo field at golden hour",
    ),
    ProdutoSeed(
        "luva-vela-regata", "Luva Vela Regata", "vela", "vestuario",
        "Luvas de iatismo em couro", 790, ["P", "M", "G"], ["Areia"],
        "Palma em couro sintético resistente à água salgada, reforço entre polegar e "
        "indicador e dedos cortados para os nós que pedem precisão.\n\n"
        "Secam rápido e não endurecem depois da regata.",
        [("Palma", "Couro sintético reforçado"), ("Dedos", "Polegar e indicador abertos"),
         ("Secagem", "Rápida")],
        en="sailing gloves", acabamento="sand colored leather",
        macro="reinforced palm stitching", cena="the deck of a racing yacht",
    ),
    ProdutoSeed(
        "bolsa-hangar", "Bolsa Hangar", "viagem", "equipamento",
        "Bolsa de viagem para equipamentos", 9200, ["90 L", "120 L"], ["Carvão"],
        "Estrutura acolchoada, rodas silenciosas e alças em couro: a Hangar leva "
        "pranchas, tacos ou capacetes sem pedir licença ao balcão de check-in.\n\n"
        "Divisórias removíveis e fundo impermeável para o que volta molhado.",
        [("Volume", "90 L ou 120 L"), ("Corpo", "Náilon balístico"),
         ("Alças", "Couro italiano"), ("Rodas", "Silenciosas, 2")],
        en="luxury equipment travel duffel", acabamento="charcoal ballistic nylon and leather",
        macro="leather handle and metal hardware", cena="a private airfield hangar",
    ),
]

# ----------------------------------------------------------- imagens de marca
# (arquivo sem extensão, proporção, descrição para o placeholder, prompt de cena)

EXPEDICOES = [
    ("alpes", "Alpes", "Linhas virgens acima de Chamonix", "the Alps above Chamonix"),
    ("patagonia", "Patagônia", "Granito, gelo e vento sul", "granite spires in Patagonia"),
    ("havai", "Havaí", "A estação das ondas grandes", "big wave season on Hawaii's North Shore"),
]
