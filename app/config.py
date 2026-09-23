from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "DROP"
    debug: bool = True
    database_url: str = "sqlite+aiosqlite:///./drop.db"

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
    mail_outbox: Path = Path("outbox")

    #: Nome da empresa no comprovante. Fica aqui e não fixo no template
    #: porque quem muda nome de loja não deveria precisar abrir HTML.
    company_name: str = "DROP"
    company_tagline: str = "Equipamento para a linha de descida"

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
    #: Existe por causa do painel administrativo, que roda em processo e
    #: porta próprios. Lista fechada e **nunca** `*`: com credencial junto
    #: (o cookie do refresh), curinga não é permitido pelo navegador — e se
    #: fosse, qualquer site aberto noutra aba falaria com esta API usando a
    #: sessão de quem está logado.
    #:
    #: Vazio desliga o CORS por completo, que é o estado certo para quem só
    #: sobe a loja.
    painel_origens: str = "http://localhost:8001,http://127.0.0.1:8001"

    #: A partir de quantas peças o painel chama de "estoque baixo", quando a
    #: variante não tem mínimo próprio. Política da loja, não do produto.
    estoque_minimo_padrao: int = 3

    @property
    def origens_permitidas(self) -> list[str]:
        return [o.strip() for o in self.painel_origens.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
