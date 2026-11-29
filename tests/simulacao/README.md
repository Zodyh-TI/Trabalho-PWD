# Simulação de uso, concorrência e ataques

Scripts que colocam muita gente usando a loja ao mesmo tempo contra um **servidor local
isolado**, com banco próprio (`sim.db`). Nunca rodam contra o site publicado nem tocam o
`drop.db`. Os nomes não começam com `test_`, então o `pytest` não os coleta.

## Preparar

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium

# variáveis da simulação (Git Bash; no PowerShell use $env:NOME="valor")
export DATABASE_URL="sqlite:///sim.db" DEBUG=false DEMO_PAGAMENTOS=true \
  JWT_SECRET="sim-segredo-local-0123456789abcdef0123456789abcdef" \
  WEBHOOK_SECRET="sim-webhook-segredo-0123456789" ADMIN_SENHA="Sim-Admin-2026!" \
  MAIL_OUTBOX="tests/simulacao/outbox-sim" PYTHONUTF8=1

python -m tests.simulacao.preparar                 # recria sim.db (migra + seed)
python -m flask --app app.main:app run --host 127.0.0.1 --port 8100
```

## Rodar (outro terminal, mesmas variáveis)

| Comando | O que faz |
|---|---|
| `python -m tests.simulacao.navegador` | 7 clientes (1 com nome/endereço maliciosos), 14 visitantes e 2 admins em navegadores reais por 150 s: compram pelas 4 etapas do checkout com clique duplo, pagam Pix ou cartão, navegam, buscam, clicam ao acaso. Coleta erros de console, bloqueios de CSP, 5xx, XSS executado e páginas mais largas que o celular. |
| `python -m tests.simulacao.corridas` | A mesma ação ao mesmo tempo: 10 pessoas na última peça, duplo clique no checkout, pagar em 8 abas, Pix aprovado e vencido juntos, cadastro e favorito duplicados, Pix vencido aberto em 8 abas, 4 abas renovando a sessão. Confere o estoque depois. |
| `python -m tests.simulacao.carga` | 40 cadastros simultâneos, 40 clientes navegando e comprando por 45 s, 60 visitantes. Latência p50/p95 e erros. |
| `python -m tests.simulacao.seguranca` | 26 ataques: sem login, papel, IDOR, tokens forjados, refresh, webhook, preço adulterado, estoque, segredos expostos, path traversal, cabeçalhos, CORS, entradas malformadas, corpo gigante, injeção de CSV, força bruta e pulverização de senha. |

Variáveis: `SIM_URL`, `SIM_SEGUNDOS`, `SIM_USUARIOS`, `SIM_VISITANTES`, `SIM_CLIENTES`,
`SIM_RODADA` (sufixo dos arquivos em `tests/simulacao/resultados/`, ignorados pelo git).

Os testes de força bruta usam endereços de loopback próprios (`127.x.y.z`) para não
bloquear uns aos outros. O freio de login fica na memória do processo: reiniciar o
servidor zera os bloqueios. Recrie o `sim.db` antes de uma rodada completa (a carga e as
corridas consomem estoque).
