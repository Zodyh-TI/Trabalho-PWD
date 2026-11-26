"""Plano B do deploy: a app FastAPI (ASGI) exposta como WSGI.

O caminho principal no PythonAnywhere é o deploy ASGI (`pa website create`,
com uvicorn). Se a conta não aceitar, a aba Web (WSGI, a mesma do Flask)
serve a loja por meio do `a2wsgi`, que traduz WSGI para ASGI.

No arquivo WSGI do PythonAnywhere:

    import sys
    caminho = "/home/USUARIO/REPO"
    if caminho not in sys.path:
        sys.path.insert(0, caminho)
    from wsgi_pythonanywhere import application  # noqa: E402,F401
"""

from __future__ import annotations

from a2wsgi import ASGIMiddleware

from app.main import app

application = ASGIMiddleware(app)  # type: ignore[arg-type]
