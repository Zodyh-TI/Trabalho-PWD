# DROP — esportes radicais e de luxo

Trabalho final de Programação Web (prof. Fernando). Loja on-line em **FastAPI** com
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

- **Back-end**: Python 3.12, FastAPI, SQLAlchemy 2 assíncrono + aiosqlite (SQLite),
  Alembic, JWT (PyJWT, HS256), argon2id, httpx, pydantic-settings.
- **Front-end**: HTML, CSS e JavaScript puros (ES modules, sem build), servidos pela
  própria app. Chart.js via CDN no painel. Fontes Cormorant Garamond e Manrope.
- **Qualidade**: pytest, flake8 (zero avisos).

## API externa: BrasilAPI (CEP)

`GET https://brasilapi.com.br/api/cep/v2/{cep}`, consumida pelo servidor em
`app/infra/brasilapi.py` e exposta em `GET /api/cep/{cep}` (exige login).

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
| API (Swagger, só com `DEBUG=true`) | http://localhost:8000/docs |

Passo a passo manual: `cp .env.example .env`, depois `alembic upgrade head`,
`python -m scripts.seed` e `uvicorn app.main:app --reload`.

## Testes e lint

```bash
pytest          # inclui os testes de isolamento entre usuários
flake8 .        # zero avisos (config em .flake8)
```

`tests/test_isolamento.py` prova que o usuário A recebe **404** ao ler, editar ou apagar
o endereço e o pedido do usuário B, e **401** sem login. `tests/test_cep.py` testa o
adaptador da BrasilAPI com a rede simulada.

## Estrutura de pastas

```
app/
  api/
    deps.py          dependências: sessão, usuario_atual, AdminDep, pedido_do_usuario
    routers/         auth, admin, painel, catalog, modalities, checkout, me, cep
    schemas.py       entrada e saída (Pydantic)
  domain/            regras puras (estoque, pagamentos, rastreio, identidade)
  services/          casos de uso (checkout, identidade, comprovante)
  infra/             banco, models, segurança, e-mail, brasilapi.py
  config.py          configuração (.env), com caminhos absolutos
  main.py            cria a app, confere o schema do Alembic e serve web/
migrations/          Alembic (env.py assíncrono + revisões)
scripts/             seed.py, catalogo.py, criar_admin.py, otimizar_imagens.py, prompts_imagens.py
tests/               pytest
web/                 site da loja (HTML/CSS/JS) + painel/ + static/
docs/                prompts-imagens.md (roteiro das fotos)
wsgi_pythonanywhere.py   plano B do deploy (WSGI via a2wsgi)
```

## Mapa das rotas

**Públicas:** `GET /api/products`, `/api/products/{slug}`, `/api/families`,
`/api/modalities`, `/api/modalities/{slug}`, `/api/health`, `/api/config`;
`POST /api/auth/register`, `/login`, `/refresh`, `/logout`; e
`POST /api/webhooks/payments`, que exige o cabeçalho `X-Webhook-Secret`.

**Logado (cada um só vê o que é seu):**

| Rota | Sem login | Dono | Outro usuário |
|---|---|---|---|
| `GET /api/auth/me`, `GET /api/auth/me/orders` | 401 | 200 | só os próprios |
| `POST /api/checkout` | 401 | 201 | (o pedido nasce com o dono) |
| `GET /api/orders/{numero}` | 401 | 200 | **404** |
| `POST /api/orders/{numero}/payments` | 401 | 200 | **404** |
| `POST /api/orders/{numero}/simulate` (só com `DEMO_PAGAMENTOS=true`) | 401 | 200 | **404** |
| `GET /api/orders/{numero}/tracking` | 401 | 200 | **404** |
| `GET/POST /api/me/addresses` | 401 | 200/201 | só os próprios |
| `PUT/DELETE /api/me/addresses/{id}` | 401 | 200/204 | **404** |
| `GET/POST/DELETE /api/me/favorites` | 401 | 200/204 | só os próprios |
| `GET /api/me/clube` (pontos, nível, conquistas) | 401 | 200 | só os próprios |
| `GET /api/cep/{cep}` | 401 | 200 | 200 |

Outro usuário recebe 404, e não 403, para não confirmar que o pedido existe. O admin
passa em todas.

**Admin** (`AdminDep` declarado no router inteiro): `/api/admin/*` e `/api/painel/*`.
Sem login dá 401, cliente dá 403.

## Deploy no PythonAnywhere

1. Crie o token de API em *Account → API Token*.
2. **Jeito rápido:** num console Bash do PythonAnywhere, um comando faz tudo
   (clone, virtualenv, `.env` com segredos gerados, migrações, seed, site e conferência):

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/SEU_GITHUB/Trabalho-PWD/main/deploy/pythonanywhere.sh) SEU_GITHUB
```

   Rodar o mesmo comando depois atualiza o site. **Passo a passo manual**, se preferir
   (troque `SEU_GITHUB` pelo seu usuário do GitHub):

```bash
cd ~
git clone https://github.com/SEU_GITHUB/Trabalho-PWD.git     # senha = token do GitHub
cd Trabalho-PWD
mkvirtualenv drop-venv --python=python3.12
pip install -r requirements.txt
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # use em JWT_SECRET
python -c "import secrets; print(secrets.token_urlsafe(32))"   # use em WEBHOOK_SECRET
nano .env    # DEBUG=false, JWT_SECRET, COOKIE_SECURE=true, WEBHOOK_SECRET, ADMIN_SENHA,
             # DATABASE_URL=sqlite+aiosqlite:////home/mateus1008s/Trabalho-PWD/drop.db
alembic upgrade head
python -m scripts.seed
pip install --upgrade pythonanywhere
pa website create --domain mateus1008s.pythonanywhere.com --command '/home/mateus1008s/.virtualenvs/drop-venv/bin/uvicorn --app-dir /home/mateus1008s/Trabalho-PWD --uds ${DOMAIN_SOCKET} --proxy-headers --forwarded-allow-ips=* app.main:app'
```

3. Confira `https://mateus1008s.pythonanywhere.com/api/health`, que deve responder
   `{"status":"ok"}`.
4. Logs: `tail -n 50 /var/log/mateus1008s.pythonanywhere.com.error.log`.

**Plano B (WSGI pela aba Web):** *Add a new web app → Manual configuration → Python
3.12*. Informe a virtualenv `/home/mateus1008s/.virtualenvs/drop-venv`. No arquivo WSGI:

```python
import sys
caminho = "/home/mateus1008s/Trabalho-PWD"
if caminho not in sys.path:
    sys.path.insert(0, caminho)
from wsgi_pythonanywhere import application  # noqa: E402,F401
```

Em *Static files*, mapeie `/static/` para `/home/mateus1008s/Trabalho-PWD/web/static/`.
Ative *Force HTTPS* e clique em *Reload*.

**Atualizar depois:** `git pull`, depois `pip install -r requirements.txt` e
`alembic upgrade head` se for o caso, e por fim
`pa website reload --domain mateus1008s.pythonanywhere.com`.

### Nota sobre o IP atrás do proxy

O freio de login conta tentativas por IP com `request.client.host`. O uvicorn com
`--proxy-headers --forwarded-allow-ips=*` preenche esse valor a partir do
`X-Forwarded-For` que o proxy do PythonAnywhere envia. O código nunca lê o cabeçalho na
mão. O freio também conta por e-mail, então trocar de IP não libera tentativas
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
| O enunciado pedia Flask com Flask-SQLAlchemy | Mantido em FastAPI com SQLAlchemy 2 assíncrono, a mesma stack avaliada no PP3, cujos pontos fortes foram exatamente essa estrutura. Reescrever tudo em Flask às vésperas da entrega arriscaria o que já está pronto e testado. Ver a nota abaixo. |

> **Sobre Flask × FastAPI.** Os dois são microframeworks Python com rotas por
> decorador, e o SQLAlchemy é o mesmo ORM por baixo do Flask-SQLAlchemy. A troca
> mudaria a sintaxe das rotas, não os conceitos do trabalho (rotas protegidas, dados por
> usuário, API externa, migrações e deploy). Se o professor exigir Flask, a separação
> entre `domain/` e `services/` permite portar só a camada `app/api/`.

## Para a apresentação: os trechos-chave

- **Dependência de dono do pedido** (`pedido_do_usuario` em `app/api/deps.py`): toda
  rota `/orders/{numero}` recebe o pedido por essa dependência. Ela busca pelo número e
  confere se `pedido.user_id == usuario.id`; se não for dele (e ele não for admin),
  responde 404. Assim nenhuma rota esquece de checar o dono, e o 404 não revela que o
  pedido existe.
- **Adaptador da API externa** (`app/infra/brasilapi.py`): uma classe isola a BrasilAPI.
  Ela valida o CEP, chama com `httpx.AsyncClient` e timeout, guarda em cache e devolve
  um `CepInfo` ou um `CepError` com mensagem pronta. O router `/api/cep` só traduz para
  HTTP. Trocar de provedor é trocar esse arquivo.
- **`usuario_atual`** (`app/api/deps.py`): lê o `Authorization: Bearer`, valida o JWT
  (assinatura, validade, tipo) e carrega o usuário. Sem token ou com token inválido,
  responde 401. As rotas usam `UsuarioDep` e nunca leem o usuário de outro lugar.
- **`env.py` do Alembic** (`migrations/env.py`): pega a URL do banco das mesmas
  `Settings` da app, importa os models para preencher `Base.metadata` e roda as
  migrações em modo assíncrono, com `render_as_batch` para o SQLite. Na subida, a app
  confere se o banco está no *head* e se recusa a subir se não estiver.
