"""Cada usuário só vê e altera os próprios dados.

A pessoa A tenta ler, editar e apagar o endereço e o pedido da pessoa B, e
recebe 404 — o mesmo que receberia para um id que não existe. Sem login, 401.
"""

from __future__ import annotations

import uuid

from httpx import AsyncClient

from app.domain.identity import Role
from app.infra.db import SessionFactory
from app.infra.models import Order, User
from tests.conftest import nova_conta

ENDERECO = {
    "rotulo": "Casa",
    "destinatario": "Pessoa B",
    "cep": "01001-000",
    "logradouro": "Praça da Sé",
    "numero": "1",
    "bairro": "Sé",
    "cidade": "São Paulo",
    "uf": "SP",
}


async def _id_da_conta(cliente: AsyncClient, auth: dict[str, str]) -> int:
    email = (await cliente.get("/api/auth/me", headers=auth)).json()["email"]
    async with SessionFactory() as s:
        usuario = (await s.execute(User.__table__.select().where(User.email == email))).one()
        return int(usuario.id)


async def _pedido_de(user_id: int) -> str:
    numero = f"DRP-T-{uuid.uuid4().hex[:8]}"
    async with SessionFactory() as s:
        s.add(
            Order(
                number=numero,
                idempotency_key=uuid.uuid4().hex,
                user_id=user_id,
                payer_name="Pessoa B",
                payer_email="b@teste.com",
            )
        )
        await s.commit()
    return numero


async def test_endereco_de_outro_usuario_da_404(cliente: AsyncClient) -> None:
    a, b = await nova_conta(cliente), await nova_conta(cliente)

    criado = await cliente.post("/api/me/addresses", json=ENDERECO, headers=b)
    assert criado.status_code == 201, criado.text
    id_b = criado.json()["id"]

    # A não enxerga o endereço de B na própria lista...
    assert (await cliente.get("/api/me/addresses", headers=a)).json() == []
    # ...nem consegue editar ou apagar pelo id.
    editar = await cliente.put(f"/api/me/addresses/{id_b}", json=ENDERECO, headers=a)
    assert editar.status_code == 404
    assert (await cliente.delete(f"/api/me/addresses/{id_b}", headers=a)).status_code == 404

    # E o endereço de B continua lá, intacto.
    lista_b = (await cliente.get("/api/me/addresses", headers=b)).json()
    assert [e["id"] for e in lista_b] == [id_b]


async def test_pedido_de_outro_usuario_da_404(cliente: AsyncClient) -> None:
    a, b = await nova_conta(cliente), await nova_conta(cliente)
    numero = await _pedido_de(await _id_da_conta(cliente, b))

    assert (await cliente.get(f"/api/orders/{numero}", headers=b)).status_code == 200

    for metodo, rota, corpo in [
        ("GET", f"/api/orders/{numero}", None),
        ("GET", f"/api/orders/{numero}/tracking", None),
        ("POST", f"/api/orders/{numero}/payments", {"metodo": "pix"}),
        ("POST", f"/api/orders/{numero}/simulate", None),
    ]:
        r = await cliente.request(metodo, rota, json=corpo, headers=a)
        assert r.status_code == 404, f"{metodo} {rota} -> {r.status_code}"


async def test_sem_login_da_401(cliente: AsyncClient) -> None:
    for metodo, rota in [
        ("GET", "/api/orders/DRP-QUALQUER"),
        ("GET", "/api/orders/DRP-QUALQUER/tracking"),
        ("POST", "/api/orders/DRP-QUALQUER/payments"),
        ("POST", "/api/orders/DRP-QUALQUER/simulate"),
        ("POST", "/api/checkout"),
        ("GET", "/api/me/addresses"),
        ("PUT", "/api/me/addresses/1"),
        ("DELETE", "/api/me/addresses/1"),
        ("GET", "/api/me/favorites"),
        ("GET", "/api/cep/01001000"),
        ("GET", "/api/auth/me/orders"),
    ]:
        r = await cliente.request(metodo, rota, json={})
        assert r.status_code == 401, f"{metodo} {rota} -> {r.status_code}"


async def test_admin_ve_pedido_de_qualquer_um(cliente: AsyncClient) -> None:
    b, adm = await nova_conta(cliente), await nova_conta(cliente)
    id_adm = await _id_da_conta(cliente, adm)
    async with SessionFactory() as s:
        usuario = await s.get(User, id_adm)
        assert usuario is not None
        usuario.role = Role.ADMIN
        await s.commit()
    numero = await _pedido_de(await _id_da_conta(cliente, b))
    assert (await cliente.get(f"/api/orders/{numero}", headers=adm)).status_code == 200


async def test_webhook_exige_segredo(cliente: AsyncClient) -> None:
    corpo = {"event_id": "e1", "provider_id": "p1", "status": "approved"}
    assert (await cliente.post("/api/webhooks/payments", json=corpo)).status_code == 401
    errado = {"X-Webhook-Secret": "chute"}
    r = await cliente.post("/api/webhooks/payments", json=corpo, headers=errado)
    assert r.status_code == 401
