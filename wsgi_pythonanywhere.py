"""Ponto de entrada WSGI para o PythonAnywhere (aba Web, Flask).

No arquivo WSGI do PythonAnywhere (`/var/www/USUARIO_pythonanywhere_com_wsgi.py`):

    import sys
    caminho = "/home/USUARIO/Trabalho-PWD"
    if caminho not in sys.path:
        sys.path.insert(0, caminho)
    from wsgi_pythonanywhere import application  # noqa: E402,F401

O script `deploy/pythonanywhere.sh` escreve esse arquivo sozinho.
"""

from __future__ import annotations

from app.main import app as application  # noqa: F401
