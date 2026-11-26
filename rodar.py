"""Sobe a DROP inteira com um comando.

    python rodar.py            # migra, carrega o catálogo (idempotente) e sobe a loja
    python rodar.py --sem-navegador

    Loja   http://localhost:8000
    Painel http://localhost:8000/painel/
    API    http://localhost:8000/docs

Ctrl+C derruba o servidor.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
PY = sys.executable
AMBIENTE = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def passo(titulo: str, *args: str) -> None:
    print(f"\n==> {titulo}")
    subprocess.run([PY, *args], cwd=RAIZ, env=AMBIENTE, check=True)


def esperar(url: str, segundos: float = 30) -> bool:
    fim = time.time() + segundos
    while time.time() < fim:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return True
        except Exception:
            time.sleep(0.4)
    return False


def main() -> None:
    if not (RAIZ / ".env").exists():
        import secrets

        texto = (RAIZ / ".env.example").read_text(encoding="utf-8")
        texto = texto.replace('JWT_SECRET=""', f'JWT_SECRET="{secrets.token_urlsafe(48)}"')
        (RAIZ / ".env").write_text(texto, encoding="utf-8")
        print("==> .env criado a partir do .env.example (com JWT_SECRET novo)")

    passo("Aplicando migrações", "-m", "alembic", "upgrade", "head")
    passo("Conferindo catálogo", "-m", "scripts.seed")

    (RAIZ / "logs").mkdir(exist_ok=True)
    loja = subprocess.Popen(
        [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        cwd=RAIZ, env=AMBIENTE,
    )

    try:
        ok = esperar("http://127.0.0.1:8000/api/health")
        if ok:
            print(
                "\n========================================================\n"
                "  DROP no ar\n"
                "  Loja    http://localhost:8000\n"
                "  Painel  http://localhost:8000/painel/\n"
                "  Teste   teste@drop.com / Teste@2025\n"
                "  API     http://localhost:8000/docs\n"
                "  Ctrl+C para parar\n"
                "========================================================\n"
            )
            if "--sem-navegador" not in sys.argv:
                webbrowser.open("http://localhost:8000")
        while loja.poll() is None:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        if loja.poll() is None:
            loja.terminate()
        try:
            loja.wait(timeout=5)
        except subprocess.TimeoutExpired:
            loja.kill()
        print("DROP parada.")


if __name__ == "__main__":
    main()
