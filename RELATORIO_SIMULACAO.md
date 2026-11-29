# Relatório — simulação de uso, ataques e correções (DROP, 27–28/11/2026)

## Resumo

Ambiente isolado: servidor Flask local em modo produção (`DEBUG=false`, segredos próprios),
com banco `sim.db` recriado do zero a cada rodada. O `drop.db` e o site publicado **não**
foram tocados. Quatro frentes, todas rodadas **antes** e **depois** das correções:

| Frente | Antes | Depois |
|---|---|---|
| Navegadores reais (7 clientes, 14 visitantes, 2 admins, 150 s) | 9 erros de console; **2 compras** concluídas | **0 problemas**, **72 compras** concluídas (41 cartão, 31 Pix) |
| Corridas (mesma ação ao mesmo tempo) | **8 falhas** em 10 (C04 conferido no livro de estoque; C09 e C10 achados no meio da rodada) | **10 de 10 ok** |
| Ataques de segurança (26 verificações) | **5 falhas**, 3 avisos | **0 falhas**, 2 avisos (decisões de negócio) |
| Carga (40 cadastros simultâneos + 40 clientes + 60 visitantes) | 0 erros | 0 erros (custo das travas: ver item 9) |

`pytest`: 36 testes passam (eram 19; 17 novos em `tests/test_robustez.py`). `flake8`: zero
avisos. Os testes novos de comportamento **falham no código antigo** (8 de 11, conferido
com `git stash`), então pegam o defeito se ele voltar.

## Chaves e segredos

**Protegidos.** Verificado na simulação (S12–S14):

- Nenhum valor de `JWT_SECRET`, `WEBHOOK_SECRET`, `ADMIN_SENHA` ou `RESEND_API_KEY` (do
  `.env` real e do da simulação) aparece nos 48 arquivos que o navegador baixa nem em
  `/api/config`. Nenhum hash de senha sai pela API.
- `.env`, `drop.db`, `sim.db`, código-fonte, `.git`, `drop-deploy.zip`, logs e `outbox/`
  não são servidos, nem com path traversal (`/../.env`, `%2e%2e`, etc.).
- O `.env` nunca foi commitado (histórico conferido) e o `drop-deploy.zip` não inclui `.env`
  nem banco. A `RESEND_API_KEY` local está vazia (os e-mails vão para arquivo).
- Tokens forjados (`alg: none`, segredo de desenvolvimento público, segredo vazio, papel
  trocado sem reassinar) não abrem o painel.
- **Ponto de atenção (corrigido por prevenção):** a senha de exemplo do admin
  (`drop-admin-2026`) está no código, no `.env.example` e no README. O `deploy/pythonanywhere.sh`
  gera uma senha aleatória quando cria o `.env`, então o site publicado provavelmente está
  seguro. O seed agora **se recusa a rodar com `DEBUG=false`** se a senha for a de exemplo ou
  tiver menos de 10 caracteres. Vale conferir no PythonAnywhere que o `.env` de lá não usa a
  senha de exemplo. Não testei isso contra o site publicado: atacar o servidor real estava
  fora do escopo.

## O que foi corrigido

### 1. Venda além do estoque e cobrança repetida (grave)

| Teste | Antes | Depois |
|---|---|---|
| C01: 10 pessoas compram a última peça no mesmo instante | **7 levaram** (disponível −6) | 1 levou, 9 receberam 409 |
| C03: pagar o mesmo pedido com cartão em 8 abas | **6 cobranças aprovadas** no mesmo cliente, estoque baixado 6× | 1 cobrança, as outras 409 |
| C04: Pix aprovado e vencido chegando juntos | baixa **e** devolução da mesma reserva | só uma das duas |
| C09: Pix vencido aberto em 8 abas | reserva devolvida **3×** | devolvida 1× |
| S11: mesmo SKU em 3 linhas com 1 peça em estoque | pedido aceito, disponível −2 | 409 |

Os casos C03, C04 e C09 deixavam o livro de estoque **inconsistente**
(`LedgerInconsistencyError`): a variante some da vitrine e o painel deixa de calcular o
saldo dela.

**Causa.** As conferências ("há estoque?", "o pedido ainda está pendente?") eram feitas
**antes** de qualquer trava. O `FOR UPDATE` do código é ignorado pelo SQLite, e o pedido
carregado no começo da requisição ficava com o status antigo na sessão. O site publicado
também usa SQLite.

**Correção.**

- `app/infra/db.py`: novo `travar(session, Modelo, ids)`, um `UPDATE ... SET id = id` que pega a
  trava de escrita antes da leitura. No SQLite, quem chega depois espera; no PostgreSQL,
  trava as linhas como um `FOR UPDATE`. A espera do SQLite subiu de 5 s para 20 s, para que
  a fila não vire erro 500 ("database is locked").
- `app/services/checkout.py`:
  - `criar_pedido` soma linhas repetidas do mesmo SKU, trava as variantes, confere a
    idempotência de novo já com a trava e relê o estoque;
  - `abrir_cobranca` trava o pedido e relê o status;
  - `aplicar_evento` trava e relê pedido e cobrança;
  - `expirar_vencidos` trava os pedidos vencidos e relê antes de devolver a reserva.
- `app/api/routers/painel.py`: o lançamento manual de estoque também trava antes de conferir o saldo.

### 2. Duplo clique no "Finalizar" dava erro 500 (C02)

Antes, 7 de 8 cliques simultâneos com a mesma `Idempotency-Key` recebiam 500 (violação de
`UNIQUE`), embora só um pedido fosse criado. Agora todos recebem o mesmo pedido (201 e 200).
O `flush` do pedido também passou a tratar a violação de unicidade.

### 3. Abrir a loja em várias abas deslogava o cliente (C10)

O refresh token é rotativo e tem detecção de reuso. Várias abas abertas juntas (ou o
navegador restaurando abas) mandam o mesmo cookie ao mesmo tempo, e a segunda era tratada
como roubo de token: a sessão inteira caía (3 de 3 tentativas). Era a causa provável dos 401
no console de um cliente na simulação com navegadores.

**Correção** (`app/services/identity.py`): trava o token antes de conferir e aceita, por
**10 segundos**, o token que acabou de ser trocado, emitindo um par novo na mesma família.
É o mesmo mecanismo do "reuse interval" do Auth0. Fora da janela, o reuso continua
derrubando a família inteira (S06 confirma), e depois de um logout o token antigo não
ressuscita a sessão (teste próprio).

**Troca aceita:** um token copiado e usado nesses 10 s, logo após a rotação legítima, não
derruba a sessão. Para isso, o atacante precisaria do token exatamente nessa janela.

### 4. Pulverização de senha liberada pelo login certo (S24)

O freio tinha duas chaves, a do e-mail e a do IP, mas um login certo zerava **as duas**.
Quem tem uma conta própria intercalava logins certos e testava uma senha em quantas contas
alheias quisesse sem nunca chegar ao limite do IP (0 de 24 tentativas barradas). Agora o login
certo limpa só o contador da própria conta (19 de 24 barradas). Arquivo:
`app/api/routers/auth.py`.

### 5. Sem cabeçalhos de segurança (S15)

Antes não havia nenhum. Agora toda resposta leva:

- `Content-Security-Policy` (`script-src` só do próprio site, do pacote exato do Chart.js no
  CDN e do script inline de acessibilidade por **hash calculado na subida**, `frame-ancestors 'none'`,
  `object-src 'none'`);
- `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` e
  `Cross-Origin-Opener-Policy`;
- HSTS quando `COOKIE_SECURE=true` (HTTPS).

A simulação com navegadores, painel e gráficos incluídos, rodou **sem nenhum bloqueio de CSP**.
Arquivo: `app/main.py`.

### 6. Injeção de fórmula no CSV do painel (S20)

Um cliente que se cadastrava com o nome `=HYPERLINK("https://atacante/...")` virava um link
(ou fórmula) clicável no Excel do admin, nos relatórios de **vendas** e **clientes**. Agora
células de texto que começam com `= + - @ TAB CR` recebem um apóstrofo na frente (recomendação
da OWASP). Arquivo: `app/api/routers/painel.py`.

### 7. Requisições gigantes e números absurdos

- Sem limite, um POST de 30 MB era lido inteiro para a memória. Agora `MAX_CONTENT_LENGTH`
  é 1 MB e a resposta é 413 (S19).
- Um lançamento de estoque com quantidade de 10²⁴ dava erro 500 (estouro de inteiro). Agora o
  limite é ±100.000 (S18; `app/api/schemas_painel.py`).

### 8. Favoritar duas vezes rápido dava erro 500 (C06)

Agora a violação de unicidade é tratada como "já favoritado" (`app/api/routers/me.py`).

### 9. Custo das travas (medido)

Fiz um A/B justo, com o mesmo banco novo e só a carga, entre o código antigo e o novo:

| | Antigo | Novo |
|---|---|---|
| Vazão | 26 req/s | 25 req/s |
| Mediana geral | 1.623 ms | 1.777 ms |
| Checkout p50 | 2,4 s | 3,2 s |

No geral o custo é pequeno. O checkout fica mais lento só sob disputa extrema, porque as
compras entram em fila, e é isso que impede vender a mesma peça duas vezes. Uma pessoa
sozinha abre o catálogo em cerca de 45 ms. A lentidão sob carga vem do servidor de
desenvolvimento do Flask com SQLite atendendo 100 conexões ao mesmo tempo, muito acima do
uso de um trabalho de faculdade.

## O que passou sem precisar de mudança

Rotas privadas sem login (401), cliente comum no painel (403), isolamento entre clientes
(pedido, rastreio, pagamento, simulação, endereços, reuso de `Idempotency-Key` de outra pessoa:
tudo 404/400), cookie do refresh (`HttpOnly`, `SameSite=Strict`, `Path=/api/auth`), logout
revogando no servidor, webhook exigindo segredo, **preço e total do navegador ignorados**,
quantidades inválidas recusadas, CORS fechado, erros sem traceback, `X-Forwarded-For`
forjado sem efeito no freio, tempo de login igual com ou sem conta, cadastro duplicado
simultâneo (1 conta, 409 nas outras) e **nenhum XSS executado**. A cliente maliciosa tinha nome
e endereço com `<img onerror>`, e os admins abriram o painel o tempo todo sem que nada rodasse.

## Arquivos alterados

- **Código:** `app/infra/db.py`, `app/services/checkout.py`, `app/services/identity.py`,
  `app/main.py`, `app/api/routers/auth.py`, `app/api/routers/me.py`,
  `app/api/routers/painel.py`, `app/api/schemas_painel.py`, `scripts/seed.py`.
- **Testes:** `tests/test_robustez.py` (novo), `tests/simulacao/` (novo: `comum.py`,
  `preparar.py`, `navegador.py`, `corridas.py`, `carga.py`, `seguranca.py`, `README.md`).
- **Configuração e documentação:** `requirements-dev.txt` (+ `playwright`), `.gitignore`
  (resultados e e-mails da simulação), `README.md` (seção de testes).
- Nada foi commitado.

## Decisões que ficam com você (não alterei)

1. ~~Estoque preso sem pagar (S21)~~: resolvido na segunda rodada (ver abaixo).
2. **Bloqueio do dono por terceiros (S25).** Quem errar a senha de alguém 5 vezes bloqueia o
   dono por 5 minutos. É a troca clássica do freio por conta; a mitigação comum é um
   "cookie de dispositivo" para aparelhos que já entraram antes.
3. **O freio de login fica na memória do processo.** Com mais de um worker WSGI, cada um tem
   o seu contador (o próprio código já documenta isso). No PythonAnywhere gratuito há um
   worker só, então está correto lá.
4. **Ajuste negativo de estoque abaixo do reservado.** O painel aceita um ajuste que deixa o
   físico menor que o reservado (disponível negativo) se houver pedidos pendentes. Isso
   reflete perda real, mas talvez valha um aviso na tela.
5. **Chart.js por CDN** sem SRI: a CSP restringe ao pacote e à versão exatos. Para fechar de
   vez, baixe o arquivo para `web/static/` ou adicione `integrity=`.

## Comparação com lojas parecidas e exigências legais

Pesquisa em lojas de luxo (Net-a-Porter, Farfetch), de esportes outdoor e radicais (Patagonia,
Arc'teryx, Backcountry, evo, Decathlon) e em plataformas brasileiras (Nuvemshop, VTEX, Shopify,
Tray). Quando não foi possível confirmar algo, isso está indicado.

**A DROP já está no nível delas em:** preço recalculado no servidor, estoque ao vivo com
reserva, idempotência no checkout, isolamento entre clientes e programa de fidelidade com níveis.

**O que falta, por prioridade:**

1. **Desistência da compra (obrigatória por lei).** CDC art. 49 e Decreto 7.962/2013 art. 5º:
   7 dias após a entrega, pelo mesmo meio da compra, com confirmação imediata e estorno ou
   devolução do Pix. Um botão "Desistir da compra" no pedido resolve.
2. **Informações obrigatórias (Decreto 7.962, arts. 2º e 4º).** Faltam CNPJ, endereço e SAC no
   rodapé, e a confirmação com o resumo do contrato para guardar. A etapa "Revisão" do
   checkout já serve como resumo antes da compra.
3. **LGPD.** Faltam política de privacidade com base legal e, na conta, "baixar meus dados" e
   "excluir conta" (art. 18). O cookie do refresh é estritamente necessário e não precisa de
   consentimento.
4. **Estoque preso sem pagar (OWASP OAT-021 "Denial of Inventory").** É o aviso S21. O mercado
   costuma reservar por 10 a 15 minutos (aqui são 30) e limitar pedidos pendentes por conta.
5. **Teste de cartões roubados (OAT-001 Carding).** Hoje não há limite de tentativas de
   pagamento por conta. Com um gateway real, isso vira prioridade.
6. **Funcionalidades:** cupom de desconto, parcelamento, frete por CEP na página do produto,
   "avise-me quando chegar" (combina com o estoque ao vivo), recuperação de carrinho abandonado
   (Nuvemshop) e guia técnico de medidas (evo e Backcountry). Para o posicionamento de luxo,
   programa de usados (Patagonia Worn Wear, Arc'teryx ReBIRD) e um nível de fidelidade só por
   convite (Net-a-Porter EIP).
7. **Cartão (PCI DSS).** A DROP já faz o certo: só trafega o token do gateway e nunca o
   número nem o CVV. Manter assim.

Observações: não encontrei lei brasileira que obrigue um "botão de arrependimento" (o PL
1.355/2026, que sobe o prazo para 14 dias, ainda tramitava). Várias fontes foram lidas pelo
resumo da busca. Os textos do Decreto 7.962, do CDC e da OWASP foram lidos na íntegra.

Fontes principais: planalto.gov.br (Decreto 7.962/2013, CDC), LGPD (camara.leg.br), guia de
cookies da ANPD (resumos Lefosse e Mattos Filho), guia do MED Pix (bcb.gov.br), FAQ do PCI SSC,
OWASP Automated Threats, e páginas de Net-a-Porter, Farfetch, Arc'teryx, evo, Nuvemshop e VTEX.


## Segunda rodada: mudanças estratégicas (28/11/2026)

Feitas a partir da pesquisa acima, mantendo tudo **simulado**, como convém a um trabalho
acadêmico: o estorno é o gateway falso marcando a cobrança como estornada, os e-mails vão
para arquivo e os dados da empresa são fictícios e dizem isso.

| Mudança | Onde | Por quê |
|---|---|---|
| **Desistência da compra.** Botão "Desistir da compra" no pedido pago, até 7 dias depois da entrega, com protocolo na tela e por e-mail e estorno simulado. "Cancelar pedido" no pedido ainda não pago (devolve as peças para a vitrine). Os pontos do DROP Clube saem sozinhos. | `POST /api/orders/<n>/desistir`; `app/domain/orders.py` (`pode_desistir`, `desistir_ate`); `app/services/checkout.py` (`desistir`); `app/services/notify.py`; `web/static/js/paginas/pedido.js` | CDC art. 49 e Decreto 7.962/2013, art. 5º |
| **Baixar meus dados** (arquivo JSON com conta, endereços, favoritos, pedidos e pontos) e **Excluir minha conta**. A exclusão pede a senha, cancela os pendentes, apaga endereços e favoritos, derruba as sessões, anonimiza a conta e libera o e-mail. Os pedidos pagos ficam, por obrigação fiscal. | `GET /api/me/dados`, `DELETE /api/me/conta` (`app/api/routers/me.py`); seção "Seus dados" em `web/static/js/paginas/conta.js` | LGPD art. 18 (acesso, portabilidade, eliminação) |
| **No máximo 3 pedidos aguardando pagamento por conta**, e reserva do Pix de 15 min em vez de 30. A tela já prometia 15. | `app/services/checkout.py`, `app/domain/payments.py` | OWASP OAT-021 (estoque preso sem pagar): era o aviso S21 |
| **Cartões recusados:** no máximo 3 por pedido e 6 por conta por hora. Depois disso, resposta 429 e sugestão de Pix. | `app/services/checkout.py`, rota de pagamento | OWASP OAT-001 (teste de cartão roubado) |
| **Rodapé com identificação da loja** (nome, CNPJ e endereço fictícios, SAC), lidos da configuração (`COMPANY_CNPJ`, `COMPANY_ENDERECO`, `COMPANY_SAC`) e expostos em `/api/config`. Páginas novas **Trocas e desistência** e **Privacidade e seus dados**. | `app/config.py`, `app/main.py`, `web/static/js/ui.js`, `web/trocas.html`, `web/privacidade.html` | Decreto 7.962/2013, art. 2º; LGPD (transparência e cookies) |

**Testes:** `tests/test_direitos.py` (10 testes novos): cancelar pendente devolve o estoque,
desistir estorna e tira os pontos, prazo de 7 dias vencido é recusado, ninguém desiste do
pedido de outra pessoa, limite de pendentes, limite de cartões recusados, exportação dos dados,
exclusão da conta (senha errada recusada, e-mail liberado, pago guardado) e rodapé.
**46 testes passam**; flake8 sem avisos.

**Simulação depois desta rodada** (banco novo):

- navegadores: **0 problemas em 552 ações**, com 10 desistências feitas pela tela, entre
  compras no Pix e no cartão;
- corridas: 10 de 10;
- segurança: 27 verificações, 0 falhas. O S21 (estoque preso) passou de aviso para OK, e o
  S27, novo, barra cartões recusados a partir da 4ª tentativa;
- carga: 1.995 requisições, 0 erros.

**Um engano meu, registrado por transparência:** a simulação acusou confirmações de
"Desistir" que ninguém tinha pedido. Supus que era um clique duplo caindo no botão novo e pus
no app uma trava contra isso, mas a medição mostrou que a causa era o **meu script de teste**:
ele comparava "Desistir" com o texto em maiúsculas do botão ("DESISTIR DA COMPRA") e por isso
não o evitava. Corrigi o script e **retirei a trava do app**, que era desnecessária.

**Continua em aberto:** bloqueio do dono por terceiros (S25), freio de login em memória e
Chart.js sem SRI (itens 2, 3 e 5 acima). Funcionalidades de mercado como cupom, parcelamento,
"avise-me" e guia de medidas ficaram de fora: são recursos novos, não correções.
