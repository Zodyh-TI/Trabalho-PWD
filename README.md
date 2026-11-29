# DROP — esportes radicais e de luxo

Trabalho final de Programação Web (prof. Fernando). Loja on-line em **Flask + Flask-SQLAlchemy** com
catálogo, sacola, checkout em etapas, pagamento simulado (Pix e cartão), rastreio
animado, área do cliente e painel administrativo. Visual de *maison*: equipamento de
alta performance vendido com a linguagem de uma marca de relojoaria.

**Site publicado:** https://mateus1008s.pythonanywhere.com

## Usuários de teste

| Papel | E-mail | Senha |
|---|---|---|
| Cliente | `teste@drop.com` | `Teste@2025` |
| Outro cliente (para ver o isolamento) | `outro@drop.com` | `Outro@2025` |
| Administração | `admin@drop.com` | definida em `ADMIN_SENHA` no `.env` (local: `drop-admin-2026`) |

Entre como `teste@drop.com` e depois como `outro@drop.com`: um não vê pedidos, endereços
nem favoritos do outro.

## Funcionalidades

- **Vitrine**: home editorial (vídeo no hero, coleções, novidades, edição limitada,
  expedições), coleção com filtros (coleção, modalidade, preço, edição limitada) e
  ordenação, busca com sugestões, mega-menu e gaveta no celular.
- **Produto**: galeria com zoom, configurador de acabamento e medida com estoque ao vivo
  ("Últimas 2 peças"), acordeões e "Combina com".
- **Sacola** (gaveta e página) e **checkout em 4 etapas**: Identificação → Endereço →
  Pagamento → Revisão. O endereço vem de "Meus endereços" ou é digitado, e **o CEP
  preenche rua, bairro, cidade e UF pela API externa**.
- **Pagamento simulado**: Pix com QR e copia-e-cola (botão "Simular pagamento" no modo
  demonstração) e cartões de teste (aprovado, recusado, sem saldo, antifraude).
- **Rastreio**: mapa animado Zurique → Guarulhos → cidade do CEP, com linha do tempo.
- **Minha conta**: visão geral, Meus pedidos, Meus endereços (CRUD com CEP automático) e
  Favoritos. Tudo isso é dado da conta, guardado no servidor.
- **DROP Clube (gamificação)**: 1 ponto a cada R$ 10 em pedidos pagos, cinco níveis
  de cliente (Base → Trilha → Cume → Altitude → 8848) com benefícios, seis conquistas
  com bônus de pontos, barra de progresso e extrato (`/conta/clube.html`). Os pontos
  são calculados a partir dos pedidos pagos, então não há um segundo saldo que possa
  divergir quando um pedido expira. O admin vê nível e pontos no detalhe do cliente.
- **Painel** (`/painel/`, só admin): indicadores, gráficos (Chart.js), vendas, estoque
  com alertas e movimentação, produtos (preço, promoção, ativo), clientes e
  exportação em CSV.
- **Acessibilidade**: link "Pular para o conteúdo", foco visível, menus por teclado,
  `aria-expanded`, e botões **Reduzir movimento** e **Aumentar contraste** no rodapé
  (a escolha fica salva).

## Tecnologias

- **Back-end**: Python 3.12, **Flask 3** (blueprints) e **Flask-SQLAlchemy 3** sobre o
  SQLAlchemy 2 (SQLite), Alembic, JWT (PyJWT, HS256), argon2id, httpx, Pydantic
  (validação de entrada e saída) e pydantic-settings.
- **Front-end**: HTML, CSS e JavaScript puros (ES modules, sem build), servidos pela
  própria app. Chart.js via CDN no painel. Fontes Cormorant Garamond e Manrope.
- **Qualidade**: pytest, flake8 (zero avisos).

## API externa: BrasilAPI (CEP)

`GET https://brasilapi.com.br/api/cep/v2/<cep>`, consumida pelo servidor em
`app/infra/brasilapi.py` e exposta em `GET /api/cep/<cep>` (exige login).

- Não precisa de chave, devolve JSON limpo e responde 404 de verdade para CEP inexistente.
- **`brasilapi.com.br` está na lista de sites liberados da conta gratuita do
  PythonAnywhere** (https://www.pythonanywhere.com/whitelist/). Na conta gratuita, o
  servidor só consegue acessar domínios dessa lista.
- O adaptador tem timeout de 6 s, valida os 8 dígitos antes de usar a rede e transforma
  falha de rede, 404 e 5xx em mensagens amigáveis. Também guarda as respostas em cache
  na memória por 24 h.

## Como rodar localmente

**Windows:** dois cliques em `iniciar.bat`.

**Pelo terminal:**

```bash
python -m venv .venv
.venv\Scripts\activate             # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python rodar.py                    # cria .env, migra, carrega o catálogo e sobe
```

| O quê | Endereço |
|---|---|
| Loja | http://localhost:8000 |
| Painel | http://localhost:8000/painel/ |

Passo a passo manual: `cp .env.example .env`, depois `alembic upgrade head`,
`python -m scripts.seed` e `flask --app app.main:app run --port 8000 --debug`.

## Testes e lint

```bash
pytest          # inclui os testes de isolamento entre usuários
flake8 .        # zero avisos (config em .flake8)
```

`tests/test_isolamento.py` prova que o usuário A recebe **404** ao ler, editar ou apagar
o endereço e o pedido do usuário B, e **401** sem login. `tests/test_cep.py` testa o
adaptador da BrasilAPI com a rede simulada. `tests/test_robustez.py` cobre o que a
simulação com muitos usuários encontrou: última peça disputada, duplo clique, várias
abas, cabeçalhos de segurança e exportação CSV.

**Simulação de carga e ataques** (navegadores reais, concorrência, segurança): ver
`tests/simulacao/README.md`. Roda só contra um servidor local com banco próprio.

## Estrutura de pastas

```
app/
  api/
    deps.py          usuario_atual, admin_atual, pedido_do_usuario (dono do pedido)
    http.py          cola Flask + Pydantic: corpo(), consulta(), json(), ErroHttp
    routers/         blueprints: auth, admin, painel, catalog, modalities, checkout, me, cep
    schemas.py       entrada e saída (Pydantic)
  domain/            regras puras (estoque, pagamentos, rastreio, identidade)
  services/          casos de uso (checkout, identidade, comprovante)
  infra/             db.py (Flask-SQLAlchemy), models, segurança, e-mail, brasilapi.py
  config.py          configuração (.env), com caminhos absolutos
  main.py            create_app(): blueprints, erros, schema do Alembic e serve web/
migrations/          Alembic (env.py + revisões)
scripts/             seed.py, catalogo.py, criar_admin.py, otimizar_imagens.py, prompts_imagens.py
tests/               pytest
web/                 site da loja (HTML/CSS/JS) + painel/ + static/
docs/                prompts-imagens.md (roteiro das fotos)
deploy/              pythonanywhere.sh (deploy automático)
wsgi_pythonanywhere.py   entrada WSGI do PythonAnywhere
```

## Mapa das rotas

**Públicas:** `GET /api/products`, `/api/products/<slug>`, `/api/families`,
`/api/modalities`, `/api/modalities/<slug>`, `/api/health`, `/api/config`;
`POST /api/auth/register`, `/login`, `/refresh`, `/logout`; e
`POST /api/webhooks/payments`, que exige o cabeçalho `X-Webhook-Secret`.

**Logado (cada um só vê o que é seu):**

| Rota | Sem login | Dono | Outro usuário |
|---|---|---|---|
| `GET /api/auth/me`, `GET /api/auth/me/orders` | 401 | 200 | só os próprios |
| `POST /api/checkout` | 401 | 201 | (o pedido nasce com o dono) |
| `GET /api/orders/<numero>` | 401 | 200 | **404** |
| `POST /api/orders/<numero>/payments` | 401 | 200 | **404** |
| `POST /api/orders/<numero>/simulate` (só com `DEMO_PAGAMENTOS=true`) | 401 | 200 | **404** |
| `GET /api/orders/<numero>/tracking` | 401 | 200 | **404** |
| `GET/POST /api/me/addresses` | 401 | 200/201 | só os próprios |
| `PUT/DELETE /api/me/addresses/<id>` | 401 | 200/204 | **404** |
| `GET/POST/DELETE /api/me/favorites` | 401 | 200/204 | só os próprios |
| `GET /api/me/clube` (pontos, nível, conquistas) | 401 | 200 | só os próprios |
| `GET /api/cep/<cep>` | 401 | 200 | 200 |

Outro usuário recebe 404, e não 403, para não confirmar que o pedido existe. O admin
passa em todas.

**Admin** (`before_request` do blueprint chama `admin_atual()`): `/api/admin/*` e `/api/painel/*`.
Sem login dá 401, cliente dá 403.

## Deploy no PythonAnywhere (sem GitHub)

1. **No PC:** dois cliques em `empacotar.bat`. Ele gera `drop-deploy.zip` a partir do
   último commit, então `.env`, banco, `outbox/`, `logs/` e `.venv` nunca entram.
2. **PythonAnywhere → Files:** envie o `drop-deploy.zip` para `/home/mateus1008s/`.
3. *(Opcional, mas deixa tudo automático)* **Account → API Token:** clique em *Create*.
4. **PythonAnywhere → Consoles → Bash:**

```bash
unzip -o ~/drop-deploy.zip -d ~/Trabalho-PWD && bash ~/Trabalho-PWD/deploy/pythonanywhere.sh
```

O script cria a virtualenv, instala `requirements.txt`, gera o `.env` de produção
(`DEBUG=false`, `COOKIE_SECURE=true`, `ATRAS_DE_PROXY=true`, segredos aleatórios e a
**senha do admin, mostrada na tela**), roda `alembic upgrade head` e o seed, cria o web
app (Python 3.12, virtualenv, `/static/`, HTTPS), escreve o arquivo WSGI e recarrega.
Sem o token de API, ele mostra os três cliques a fazer na aba **Web** e depois *Reload*.

5. Confira `https://mateus1008s.pythonanywhere.com/api/health` → `{"status":"ok"}`.
   Logs: `tail -n 50 /var/log/mateus1008s.pythonanywhere.com.error.log`.

**Atualizar depois:** gere um zip novo, envie e rode o mesmo comando. O banco e o
`.env` do servidor são mantidos.

**Arquivo WSGI** (o script escreve sozinho em `/var/www/mateus1008s_pythonanywhere_com_wsgi.py`):

```python
import sys
caminho = "/home/mateus1008s/Trabalho-PWD"
if caminho not in sys.path:
    sys.path.insert(0, caminho)
from wsgi_pythonanywhere import application  # noqa: E402,F401
```

### Nota sobre o IP atrás do proxy

O freio de login conta tentativas por IP com `request.remote_addr`. Em produção
(`ATRAS_DE_PROXY=true`) o `ProxyFix` do Werkzeug preenche esse valor com o
`X-Forwarded-For` **do último salto**, que é o proxy do PythonAnywhere; um cabeçalho
forjado pelo cliente fica mais à esquerda e é ignorado. O código nunca lê o cabeçalho
na mão. O freio também conta por e-mail, então trocar de IP não libera tentativas
ilimitadas contra a mesma conta.

## Fotos

Ainda não há fotos geradas por IA. O site usa imagens provisórias no tom da marca
(SVG), criadas pelo seed. Para trocar pelas fotos reais:

1. Gere cada foto com os prompts de `docs/prompts-imagens.md`.
2. Salve as fotos em `brutos/` com o nome indicado no documento.
3. Rode `python -m scripts.otimizar_imagens` e depois `python -m scripts.seed`.

O otimizador gera WebP de 1200 e 600 px com até ~180 KB cada. O orçamento total é de
40 MB.

## Feedback do PP3: o que foi corrigido

| Apontamento | O que foi feito |
|---|---|
| Só o back-end foi entregue; faltava a pasta `web/` | `web/` agora está no repositório: vitrine, coleção, produto, sacola, checkout, entrar, cadastro, Minha conta, pedidos, endereços, favoritos, DROP Clube e o painel. |
| Dashboard: faltava a página com os gráficos | `/painel/` usa Chart.js para mostrar `/api/painel/serie` (faturamento e pedidos no tempo), `/api/painel/mais-vendidos` e `/api/painel/categorias`, além de indicadores, alertas e tabelas. |
| Gamificação | DROP Clube: pontos por compra, níveis de cliente, conquistas e extrato (`app/domain/fidelidade.py`, `GET /api/me/clube`, `/conta/clube.html`), com testes em `tests/test_fidelidade.py`. |
| O enunciado pedia Flask com Flask-SQLAlchemy | O back-end foi portado de FastAPI para **Flask 3 + Flask-SQLAlchemy 3**: cada router virou um *blueprint*, a sessão é `db.session` e os models herdam de `db.Model`. O contrato da API ficou idêntico (mesmas rotas, status e JSON), então o site e o painel não mudaram. As camadas `domain/` e `services/` foram mantidas. |

## Para a apresentação: os trechos-chave

- **Dono do pedido** (`pedido_do_usuario` em `app/api/deps.py`): toda rota
  `/orders/<numero>` começa com `pedido = pedido_do_usuario(numero)`. Ela busca pelo número e
  confere se `pedido.user_id == usuario.id`; se não for dele (e ele não for admin),
  responde 404. Assim nenhuma rota esquece de checar o dono, e o 404 não revela que o
  pedido existe.
- **Adaptador da API externa** (`app/infra/brasilapi.py`): uma classe isola a BrasilAPI.
  Ela valida o CEP, chama com `httpx.Client` e timeout, guarda em cache e devolve
  um `CepInfo` ou um `CepError` com mensagem pronta. O router `/api/cep` só traduz para
  HTTP. Trocar de provedor é trocar esse arquivo.
- **`usuario_atual`** (`app/api/deps.py`): lê o `Authorization: Bearer`, valida o JWT
  (assinatura, validade, tipo) e carrega o usuário. Sem token ou com token inválido,
  responde 401. O usuário fica guardado em `flask.g` durante a requisição. Os blueprints
  `me`, `admin` e `painel` chamam essa checagem num `before_request`, então nenhuma rota
  nova nasce desprotegida.
- **`env.py` do Alembic** (`migrations/env.py`): pega a URL do banco das mesmas
  `Settings` da app, importa os models para preencher `Base.metadata` (a mesma base do
  `db.Model`) e roda as migrações com `render_as_batch` para o SQLite. Na subida, a app
  confere se o banco está no *head* e se recusa a subir se não estiver.
