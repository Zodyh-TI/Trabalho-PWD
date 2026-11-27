#!/usr/bin/env bash
# Deploy da DROP (Flask) no PythonAnywhere, sem GitHub.
#
# 1. No seu PC: dê dois cliques em empacotar.bat -> gera drop-deploy.zip
# 2. PythonAnywhere > Files: suba o drop-deploy.zip para /home/SEU_USUARIO/
# 3. PythonAnywhere > Consoles > Bash:
#      unzip -o ~/drop-deploy.zip -d ~/Trabalho-PWD && bash ~/Trabalho-PWD/deploy/pythonanywhere.sh
#
# Rodar de novo (com um zip novo) atualiza o site sem apagar o banco nem o .env.
set -euo pipefail

U="$(whoami)"
DOMINIO="${U}.pythonanywhere.com"
PASTA="$HOME/Trabalho-PWD"
VENV="$HOME/.virtualenvs/drop-venv"
WSGI="/var/www/${U//./_}_pythonanywhere_com_wsgi.py"
API="https://www.pythonanywhere.com/api/v0/user/${U}"
cd "$PASTA"

PY=""
for v in 3.13 3.12 3.11; do
  if command -v "python$v" >/dev/null; then PY="python$v"; break; fi
done
[ -n "$PY" ] || { echo "Precisa de Python 3.11+ no PythonAnywhere"; exit 1; }
PYVER="python${PY#python}"; PYVER="${PYVER/./}"   # ex.: python312

echo "==> Virtualenv ($PY)"
[ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet -r requirements.txt

echo "==> .env de produção"
if [ ! -f .env ]; then
  gerar() { "$VENV/bin/python" -c "import secrets; print(secrets.token_urlsafe($1))"; }
  ADMIN_SENHA="$(gerar 12)"
  cat > .env <<EOF
DEBUG=false
ATRAS_DE_PROXY=true
DATABASE_URL=sqlite:///${PASTA}/drop.db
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
  echo "    SENHA DO ADMIN (admin@drop.com): ${ADMIN_SENHA}   <- anote"
else
  echo "    .env já existe, mantido."
fi

echo "==> Banco"
"$VENV/bin/alembic" upgrade head
"$VENV/bin/python" -m scripts.seed

echo "==> Web app"
api() { curl -fsS -H "Authorization: Token ${API_TOKEN}" "$@"; }
if [ -n "${API_TOKEN:-}" ]; then
  if ! api "$API/webapps/${DOMINIO}/" >/dev/null 2>&1; then
    api -X POST "$API/webapps/" -d "domain_name=${DOMINIO}" -d "python_version=${PYVER}" >/dev/null
    echo "    web app criado"
  fi
  api -X PATCH "$API/webapps/${DOMINIO}/" -d "virtualenv_path=${VENV}" -d "force_https=true" >/dev/null
  if ! api "$API/webapps/${DOMINIO}/static_files/" | grep -q '"/static/"'; then
    api -X POST "$API/webapps/${DOMINIO}/static_files/" \
      -d "url=/static/" -d "path=${PASTA}/web/static/" >/dev/null
  fi
else
  echo "    Sem API token: na aba Web faça uma vez -> Add a new web app ->"
  echo "    Manual configuration -> ${PY}. Depois Virtualenv: ${VENV}"
  echo "    e Static files: /static/ -> ${PASTA}/web/static/  (Force HTTPS: on)"
fi

cat > "$WSGI" <<EOF
import sys
caminho = "${PASTA}"
if caminho not in sys.path:
    sys.path.insert(0, caminho)
from wsgi_pythonanywhere import application  # noqa: E402,F401
EOF
echo "    WSGI escrito em $WSGI"

if [ -n "${API_TOKEN:-}" ]; then
  api -X POST "$API/webapps/${DOMINIO}/reload/" >/dev/null
  sleep 3
  echo "==> Conferindo"
  curl -fsS "https://${DOMINIO}/api/health" && echo
else
  echo "    Na aba Web, clique em Reload."
fi
echo "Pronto: https://${DOMINIO}   painel: https://${DOMINIO}/painel/"
