"""Cria (ou promove) uma conta de administrador.

    python -m scripts.criar_admin email@dominio.com "Nome" "senha-com-10+"

Papel de administrador não entra pela API em lugar nenhum: quem decide é quem
tem acesso ao banco, e é por isso que isto é um script e não um endpoint.
Se a conta já existe, ela é promovida e a senha é trocada.
"""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import select

from app.domain.identity import Role, normalizar_email, validar_senha
from app.infra.db import SessionFactory, engine
from app.infra.models import User
from app.infra.security import construir_hasher


async def main(email: str, nome: str, senha: str) -> None:
    email = normalizar_email(email)
    validar_senha(senha)
    hasher = construir_hasher()
    async with SessionFactory() as session:
        usuario = await session.scalar(select(User).where(User.email == email))
        if usuario is None:
            usuario = User(
                email=email, name=nome, password_hash=hasher.hash(senha), role=Role.ADMIN
            )
            session.add(usuario)
            acao = "criada"
        else:
            usuario.role = Role.ADMIN
            usuario.password_hash = hasher.hash(senha)
            usuario.active = True
            acao = "promovida"
        await session.commit()
    await engine.dispose()
    print(f"Conta {email} {acao} como administradora.")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(__doc__)
        sys.exit(1)
    asyncio.run(main(*sys.argv[1:]))
