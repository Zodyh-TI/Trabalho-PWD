"""Recria o banco da simulação (sim.db) do zero: migra e roda o seed.

Uso: python -m tests.simulacao.preparar   (com as variáveis do README exportadas)
Nunca toca o drop.db: recusa rodar se DATABASE_URL não apontar para sim.db.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def main() -> int:
    url = os.environ.get("DATABASE_URL", "")
    if not url.endswith("sim.db"):
        print("DATABASE_URL precisa apontar para sim.db (veja tests/simulacao/README.md)")
        return 1
    for sufixo in ("", "-journal", "-wal", "-shm"):
        (RAIZ / f"sim.db{sufixo}").unlink(missing_ok=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=RAIZ, check=True)
    subprocess.run([sys.executable, "-m", "scripts.seed"], cwd=RAIZ, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
