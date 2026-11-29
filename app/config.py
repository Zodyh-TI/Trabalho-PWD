from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

#: Raiz do projeto, resolvida a partir deste arquivo e não do diretório atual.
#:
#: No PythonAnywhere o processo não sobe com o `cwd` na pasta do projeto, e
#: todo caminho relativo ("./drop.db", "outbox", ".env") passaria a apontar
#: para outro lugar — sem erro: o SQLite cria um banco vazio novo e o
#: servidor recusa subir dizendo que ele "nunca foi migrado".
RAIZ = Path(__file__).resolve().parent.parent

_PREFIXO_SQLITE = "sqlite:///"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=RAIZ / ".env", extra="ignore")

    app_name: str = "DROP"
    debug: bool = True
    #: Ligado em produção (PythonAnywhere): confia no X-Forwarded-For do
    #: proxy da hospedagem para saber o IP real de quem chama.
    atras_de_proxy: bool = False
    database_url: str = f"{_PREFIXO_SQLITE}{(RAIZ / 'drop.db').as_posix()}"

    # ------------------------------------------------------------- e-mail
    #: Chave da API do Resend. **Vazia é o padrão e é um modo de operação**,
    #: não uma pendência: sem chave o comprovante é gravado em disco como
    #: `.eml`. Quem clona o repositório vê o e-mail sem ter conta em lugar
    #: nenhum, e ligar o envio real é preencher esta linha no `.env`.
    resend_api_key: str = ""

    #: Remetente. O Resend só aceita domínio verificado na conta dele; o
    #: `onboarding@resend.dev` funciona sem verificar nada e só entrega para o
    #: e-mail dono da conta — serve para o primeiro teste, não para a loja.
    mail_from: str = "DROP <onboarding@resend.dev>"

    #: Onde o `ArquivoSender` grava. Fora do `web/`, de propósito: comprovante
    #: com nome e endereço de cliente não pode ficar num diretório servido.
    mail_outbox: Path = RAIZ / "outbox"

    #: Nome da empresa no comprovante. Fica aqui e não fixo no template
    #: porque quem muda nome de loja não deveria precisar abrir HTML.
    company_name: str = "DROP"
    company_tagline: str = "Esportes radicais e de luxo"

    #: Dados que o Decreto 7.962/2013 (art. 2º) manda mostrar em loja on-line.
    #: A DROP é um projeto acadêmico: os padrões são fictícios e dizem isso.
    company_cnpj: str = "00.000.000/0001-00 (fictício)"
    company_endereco: str = "Av. Paulista, 1000, São Paulo/SP (endereço fictício)"
    company_sac: str = "sac@drop.example"

    # ---------------------------------------------------------- identidade
    #: Chave de assinatura dos tokens. **Vazia só sobrevive em debug**, e
    #: mesmo lá com aviso no log: com segredo previsível qualquer pessoa
    #: emite um token de administrador, e esse defeito não tem sintoma — a
    #: loja funciona perfeitamente enquanto é invadida. Ver
    #: `resolver_segredo`, que recusa subir sem ela fora de debug.
    jwt_secret: str = ""

    #: Vida do access token. Curta porque ele não é revogável: o custo de
    #: perguntar ao banco se cada requisição ainda vale é exatamente o que
    #: ter token evita. Quinze minutos é o tamanho da janela de estrago de
    #: um token vazado.
    access_ttl_seconds: int = 15 * 60

    #: Vida do refresh. Longa porque ele é revogável um a um, e porque é o
    #: que decide de quanto em quanto tempo o cliente vê tela de login.
    refresh_ttl_days: int = 30

    #: `Secure` no cookie do refresh. Falso no padrão porque o
    #: desenvolvimento roda em `http://127.0.0.1` e um cookie `Secure` ali
    #: simplesmente não é gravado — o login pareceria quebrado sem erro
    #: nenhum na tela. **Ligar em produção**, junto com o HTTPS.
    cookie_secure: bool = False

    #: Freio do login: tentativas erradas por janela. Ver
    #: `PoliticaDeTentativas` para por que a janela desliza em vez de virar
    #: bloqueio de prazo fixo.
    login_limite: int = 5
    login_janela_segundos: int = 5 * 60

    # ---------------------------------------------------------------- painel
    #: Origens autorizadas a chamar a API de outro endereço.
    #:
    #: O painel agora é servido pela própria app em `/painel/` (mesma origem),
    #: então o padrão é vazio. Só preencha para chamar a API de outro endereço
    #: (ex.: um front em desenvolvimento noutra porta). Lista fechada e
    #: **nunca** `*`: com credencial junto (o cookie do refresh), curinga não
    #: é permitido pelo navegador — e se fosse, qualquer site aberto noutra
    #: aba falaria com esta API usando a sessão de quem está logado.
    #:
    #: Vazio desliga o CORS por completo, que é o estado certo para quem só
    #: sobe a loja.
    painel_origens: str = ""

    #: A partir de quantas peças o painel chama de "estoque baixo", quando a
    #: variante não tem mínimo próprio. Política da loja, não do produto.
    estoque_minimo_padrao: int = 3

    # --------------------------------------------------------------- seed
    #: Conta de administração criada por `python -m scripts.seed`. Fica no
    #: `.env` para que a senha de produção não esteja no repositório.
    admin_email: str = "admin@drop.com"
    admin_senha: str = "drop-admin-2026"

    # ----------------------------------------------------------- pagamentos
    #: Liga `POST /api/orders/{n}/simulate`, o botão que faz o Pix "ser
    #: pago" sem banco do outro lado. Desligado por padrão: numa loja de
    #: verdade quem aprova pagamento é o PSP, nunca o cliente.
    demo_pagamentos: bool = False

    #: Segredo compartilhado com o PSP. O webhook é público (quem chama é o
    #: banco, não um usuário logado), então a prova de origem é o cabeçalho
    #: `X-Webhook-Secret`. Vazio desliga o webhook: sem segredo, qualquer um
    #: na internet marcaria pedido como pago.
    webhook_secret: str = ""

    # --------------------------------------------------------- API externa
    #: Consulta de CEP (BrasilAPI). `brasilapi.com.br` está na lista de sites
    #: liberados da conta gratuita do PythonAnywhere — domínio fora da lista
    #: daria timeout em produção.
    cep_api_url: str = "https://brasilapi.com.br/api/cep/v2"
    cep_timeout_segundos: float = 6.0

    # ------------------------------------------------------------ caminhos
    @field_validator("database_url")
    @classmethod
    def _sqlite_absoluto(cls, valor: str) -> str:
        """`sqlite:///./drop.db` vira caminho absoluto na raiz.

        Quatro barras (`////home/...`) já é absoluto e passa intacto, assim
        como qualquer banco que não seja SQLite. O prefixo antigo, da época
        do driver assíncrono (`sqlite+aiosqlite://`), é aceito e convertido:
        um `.env` velho não derruba o servidor.
        """
        valor = valor.replace("sqlite+aiosqlite://", "sqlite://", 1)
        if not valor.startswith(_PREFIXO_SQLITE):
            return valor
        caminho = valor.removeprefix(_PREFIXO_SQLITE)
        if caminho.startswith("/") or caminho == ":memory:" or Path(caminho).is_absolute():
            return valor
        return f"{_PREFIXO_SQLITE}{(RAIZ / caminho).resolve().as_posix()}"

    @field_validator("mail_outbox")
    @classmethod
    def _outbox_absoluto(cls, valor: Path) -> Path:
        return valor if valor.is_absolute() else RAIZ / valor

    @property
    def origens_permitidas(self) -> list[str]:
        return [o.strip() for o in self.painel_origens.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
