"""Cada usuário só vê e altera os próprios dados.

A pessoa A tenta ler, editar e apagar o endereço e o pedido da pessoa B, e
recebe 404 — o mesmo que receberia para um id que não existe. Sem login, 401.
"""

from __future__ import annotations

import uuid

from flask.testing import FlaskClient

from app.domain.identity import Role
from app.infra.db import sessao_avulsa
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


def _id_da_conta(cliente: FlaskClient, auth: dict[str, str]) -> int:
    email = (cliente.get("/api/auth/me", headers=auth)).get_json()["email"]
    with sessao_avulsa() as s:
        usuario = (s.execute(User.__table__.select().where(User.email == email))).one()
        return int(usuario.id)


def _pedido_de(user_id: int) -> str:
    numero = f"DRP-T-{uuid.uuid4().hex[:8]}"
    with sessao_avulsa() as s:
        s.add(
            Order(
                number=numero,
                idempotency_key=uuid.uuid4().hex,
                user_id=user_id,
                payer_name="Pessoa B",
                payer_email="b@teste.com",
            )
        )
        s.commit()
    return numero


def test_endereco_de_outro_usuario_da_404(cliente: FlaskClient) -> None:
    a, b = nova_conta(), nova_conta()

    criado = cliente.post("/api/me/addresses", json=ENDERECO, headers=b)
    assert criado.status_code == 201, criado.get_data(as_text=True)
    id_b = criado.get_json()["id"]

    # A não enxerga o endereço de B na própria lista...
    assert (cliente.get("/api/me/addresses", headers=a)).get_json() == []
    # ...nem consegue editar ou apagar pelo id.
    editar = cliente.put(f"/api/me/addresses/{id_b}", json=ENDERECO, headers=a)
    assert editar.status_code == 404
    assert (cliente.delete(f"/api/me/addresses/{id_b}", headers=a)).status_code == 404

    # E o endereço de B continua lá, intacto.
    lista_b = (cliente.get("/api/me/addresses", headers=b)).get_json()
    assert [e["id"] for e in lista_b] == [id_b]


def test_pedido_de_outro_usuario_da_404(cliente: FlaskClient) -> None:
    a, b = nova_conta(), nova_conta()
    numero = _pedido_de(_id_da_conta(cliente, b))

    assert (cliente.get(f"/api/orders/{numero}", headers=b)).status_code == 200

    for metodo, rota, corpo in [
        ("GET", f"/api/orders/{numero}", None),
        ("GET", f"/api/orders/{numero}/tracking", None),
        ("POST", f"/api/orders/{numero}/payments", {"metodo": "pix"}),
        ("POST", f"/api/orders/{numero}/simulate", None),
    ]:
        r = cliente.open(rota, method=metodo, json=corpo, headers=a)
        assert r.status_code == 404, f"{metodo} {rota} -> {r.status_code}"


def test_sem_login_da_401(cliente: FlaskClient) -> None:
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
        r = cliente.open(rota, method=metodo, json={})
        assert r.status_code == 401, f"{metodo} {rota} -> {r.status_code}"


def test_admin_ve_pedido_de_qualquer_um(cliente: FlaskClient) -> None:
    b, adm = nova_conta(), nova_conta()
    id_adm = _id_da_conta(cliente, adm)
    with sessao_avulsa() as s:
        usuario = s.get(User, id_adm)
        assert usuario is not None
        usuario.role = Role.ADMIN
        s.commit()
    numero = _pedido_de(_id_da_conta(cliente, b))
    assert (cliente.get(f"/api/orders/{numero}", headers=adm)).status_code == 200


def test_webhook_exige_segredo(cliente: FlaskClient) -> None:
    corpo = {"event_id": "e1", "provider_id": "p1", "status": "approved"}
    assert (cliente.post("/api/webhooks/payments", json=corpo)).status_code == 401
    errado = {"X-Webhook-Secret": "chute"}
    r = cliente.post("/api/webhooks/payments", json=corpo, headers=errado)
    assert r.status_code == 401
