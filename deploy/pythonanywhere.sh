#!/usr/bin/env bash
# Deploy completo da DROP no PythonAnywhere, num comando só.
# Uso (console Bash do PythonAnywhere):
#   bash <(curl -fsSL https://raw.githubusercontent.com/USUARIO_GITHUB/Trabalho-PWD/main/deploy/pythonanywhere.sh) USUARIO_GITHUB
# Rodar de novo atualiza o site (git pull + migrações + reload), sem apagar dados.
set -euo pipefail

GITHUB_USER="${1:?informe o usuario do GitHub: bash pythonanywhere.sh USUARIO_GITHUB}"
PA_USER="$(whoami)"
DOMINIO="${PA_USER}.pythonanywhere.com"
PASTA="$HOME/Trabalho-PWD"
VENV="$HOME/.virtualenvs/drop-venv"

echo "==> Código"
if [ -d "$PASTA/.git" ]; then
  git -C "$PASTA" pull --ff-only
else
  git clone "https://github.com/${GITHUB_USER}/Trabalho-PWD.git" "$PASTA"
fi
cd "$PASTA"

echo "==> Virtualenv"
[ -x "$VENV/bin/python" ] || python3.12 -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet -r requirements.txt

echo "==> .env de produção"
if [ ! -f .env ]; then
  gerar() { "$VENV/bin/python" -c "import secrets; print(secrets.token_urlsafe($1))"; }
  ADMIN_SENHA="$(gerar 12)"
  cat > .env <<EOF
DEBUG=false
DATABASE_URL=sqlite+aiosqlite:///${PASTA}/drop.db
JWT_SECRET=$(gerar 48)
COOKIE_SECURE=true
WEBHOOK_SECRET=$(gerar 32)
ADMIN_EMAIL=admin@drop.com
ADMIN_SENHA=${ADMIN_SENHA}
DEMO_PAGAMENTOS=true
PAINEL_ORIGENS=""
RESEND_API_KEY=""
EOF
  chmod 600 .env
  echo "    Senha do admin (admin@drop.com): ${ADMIN_SENHA}  <- anote"
else
  echo "    .env já existe, mantido."
fi

echo "==> Banco"
"$VENV/bin/alembic" upgrade head
"$VENV/bin/python" -m scripts.seed

echo "==> Site"
"$VENV/bin/pip" install --quiet --upgrade pythonanywhere
PA="$VENV/bin/pa"
if "$PA" website get --domain "$DOMINIO" >/dev/null 2>&1; then
  "$PA" website reload --domain "$DOMINIO"
else
  "$PA" website create --domain "$DOMINIO" --command \
    "$VENV/bin/uvicorn --app-dir $PASTA --uds \${DOMAIN_SOCKET} --proxy-headers --forwarded-allow-ips=* app.main:app"
fi

echo "==> Conferindo"
sleep 5
curl -fsS "https://${DOMINIO}/api/health" && echo
echo "Pronto: https://${DOMINIO}  (painel: https://${DOMINIO}/painel/)"
