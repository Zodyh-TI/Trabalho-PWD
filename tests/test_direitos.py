"""Desistência da compra, direitos LGPD e limites contra abuso no checkout.

Tudo simulado: o "estorno" é o gateway falso marcando a cobrança como estornada.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from flask.testing import FlaskClient

from app.infra.db import sessao_avulsa
from app.infra.models import Order, Shipment
from app.main import app
from app.services.checkout import MAX_PEDIDOS_PENDENTES, MAX_RECUSAS_POR_PEDIDO
from tests.conftest import nova_conta
from tests.test_robustez import _checkout, _disponivel, _variante


def _pedido_pago(auth: dict[str, str], sku: str) -> str:
    c = app.test_client()
    numero = _checkout(c, auth, [(sku, 1)]).get_json()["number"]
    r = c.post(
        f"/api/orders/{numero}/payments",
        json={"metodo": "card", "card_token": "tok_aprovado"},
        headers=auth,
    )
    assert r.get_json()["status"] == "paid"
    return numero


# ------------------------------------------------------------- desistência


def test_cancelar_pedido_pendente_devolve_o_estoque(cliente: FlaskClient) -> None:
    sku, auth = _variante(2), nova_conta()
    numero = _checkout(cliente, auth, [(sku, 2)]).get_json()["number"]
    cliente.post(f"/api/orders/{numero}/payments", json={"metodo": "pix"}, headers=auth)
    assert _disponivel(sku) == 0

    r = cliente.post(f"/api/orders/{numero}/desistir", headers=auth)
    assert r.status_code == 200, r.get_data(as_text=True)
    corpo = r.get_json()
    assert corpo["protocolo"].startswith("DES-")
    assert corpo["pedido"]["status"] == "canceled"
    assert corpo["pedido"]["payments"][0]["status"] == "expired"
    assert _disponivel(sku) == 2


def test_desistir_de_compra_paga_estorna_e_tira_os_pontos(cliente: FlaskClient) -> None:
    sku, auth = _variante(3), nova_conta()
    numero = _pedido_pago(auth, sku)
    pedido = cliente.get(f"/api/orders/{numero}", headers=auth).get_json()
    assert pedido["pode_desistir"] is True and pedido["desistir_ate"]
    assert cliente.get("/api/me/clube", headers=auth).get_json()["pontos"] > 0

    r = cliente.post(f"/api/orders/{numero}/desistir", headers=auth)
    assert r.status_code == 200
    assert r.get_json()["pedido"]["status"] == "canceled"
    assert r.get_json()["pedido"]["payments"][0]["status"] == "refunded"
    assert cliente.get("/api/me/clube", headers=auth).get_json()["pontos_compras"] == 0
    # Uma vez só.
    assert cliente.post(f"/api/orders/{numero}/desistir", headers=auth).status_code == 409


def test_desistencia_depois_de_7_dias_da_entrega_e_recusada(cliente: FlaskClient) -> None:
    sku, auth = _variante(3), nova_conta()
    numero = _pedido_pago(auth, sku)
    with sessao_avulsa() as s:
        pedido = s.query(Order).filter(Order.number == numero).one()
        remessa = s.query(Shipment).filter(Shipment.order_id == pedido.id).one()
        remessa.started_at = datetime.now(UTC) - timedelta(days=30)
        s.commit()
    assert cliente.get(f"/api/orders/{numero}", headers=auth).get_json()["pode_desistir"] is False
    r = cliente.post(f"/api/orders/{numero}/desistir", headers=auth)
    assert r.status_code == 409
    assert "7 dias" in r.get_json()["detail"]


def test_ninguem_desiste_do_pedido_dos_outros(cliente: FlaskClient) -> None:
    sku, dono, outro = _variante(2), nova_conta(), nova_conta()
    numero = _pedido_pago(dono, sku)
    assert cliente.post(f"/api/orders/{numero}/desistir", headers=outro).status_code == 404
    assert cliente.post(f"/api/orders/{numero}/desistir").status_code == 401


# ------------------------------------------------------- limites de abuso


def test_limite_de_pedidos_aguardando_pagamento(cliente: FlaskClient) -> None:
    sku, auth = _variante(20), nova_conta()
    for _ in range(MAX_PEDIDOS_PENDENTES):
        assert _checkout(cliente, auth, [(sku, 1)]).status_code == 201
    r = _checkout(cliente, auth, [(sku, 1)])
    assert r.status_code == 409
    assert "aguardando pagamento" in r.get_json()["detail"]
    # Pagar ou cancelar um libera a vaga.
    numero = cliente.get("/api/auth/me/orders", headers=auth).get_json()[0]["number"]
    cliente.post(f"/api/orders/{numero}/desistir", headers=auth)
    assert _checkout(cliente, auth, [(sku, 1)]).status_code == 201


def test_cartoes_recusados_demais_travam_o_pedido(cliente: FlaskClient) -> None:
    sku, auth = _variante(3), nova_conta()
    numero = _checkout(cliente, auth, [(sku, 1)]).get_json()["number"]
    pagar = {"metodo": "card", "card_token": "tok_recusado"}
    for _ in range(MAX_RECUSAS_POR_PEDIDO):
        r = cliente.post(f"/api/orders/{numero}/payments", json=pagar, headers=auth)
        assert r.status_code == 200
    r = cliente.post(f"/api/orders/{numero}/payments", json=pagar, headers=auth)
    assert r.status_code == 429
    # O Pix continua disponível.
    pix = cliente.post(f"/api/orders/{numero}/payments", json={"metodo": "pix"}, headers=auth)
    assert pix.status_code == 200


# ------------------------------------------------------------------- LGPD


def _email(auth: dict[str, str]) -> str:
    return app.test_client().get("/api/auth/me", headers=auth).get_json()["email"]


def test_baixar_meus_dados_traz_conta_enderecos_e_pedidos(cliente: FlaskClient) -> None:
    sku, auth = _variante(2), nova_conta()
    numero = _pedido_pago(auth, sku)
    r = cliente.get("/api/me/dados", headers=auth)
    assert r.status_code == 200
    assert "attachment" in r.headers["Content-Disposition"]
    dados = r.get_json()
    assert dados["conta"]["email"] == _email(auth)
    assert [p["numero"] for p in dados["pedidos"]] == [numero]
    assert "password_hash" not in r.get_data(as_text=True)
    assert cliente.get("/api/me/dados").status_code == 401


def test_excluir_conta(cliente: FlaskClient) -> None:
    sku, auth = _variante(3), nova_conta()
    email = _email(auth)
    pendente = _checkout(cliente, auth, [(sku, 1)]).get_json()["number"]
    pago = _pedido_pago(auth, sku)

    assert (
        cliente.delete("/api/me/conta", json={"senha": "errada"}, headers=auth).status_code == 401
    )
    r = cliente.delete("/api/me/conta", json={"senha": "senha-forte-123"}, headers=auth)
    assert r.status_code == 204

    # Não entra mais, nem com o token que tinha; o e-mail ficou livre.
    login = app.test_client().post(
        "/api/auth/login", json={"email": email, "senha": "senha-forte-123"}
    )
    assert login.status_code == 401
    assert cliente.get("/api/auth/me", headers=auth).status_code == 401
    novo = app.test_client().post(
        "/api/auth/register", json={"email": email, "nome": "De Novo", "senha": "senha-forte-123"}
    )
    assert novo.status_code == 201
    # Pendente cancelado (estoque de volta); pago guardado por obrigação fiscal.
    with sessao_avulsa() as s:
        status = {
            o.number: o.status.value
            for o in s.query(Order).filter(Order.number.in_([pendente, pago]))
        }
    assert status == {pendente: "canceled", pago: "paid"}
    assert _disponivel(sku) == 2


def test_rodape_tem_identificacao_da_loja(cliente: FlaskClient) -> None:
    empresa = cliente.get("/api/config").get_json()["empresa"]
    assert empresa["cnpj"] and empresa["endereco"] and empresa["sac"]
    for pagina in ("/trocas.html", "/privacidade.html"):
        assert cliente.get(pagina).status_code == 200


def test_numero_de_protocolo_e_unico_por_pedido() -> None:
    a, b = _variante(2), _variante(2)
    auth = nova_conta()
    c = app.test_client()
    p1 = _checkout(c, auth, [(a, 1)], chave=uuid.uuid4().hex).get_json()["number"]
    p2 = _checkout(c, auth, [(b, 1)], chave=uuid.uuid4().hex).get_json()["number"]
    r1 = c.post(f"/api/orders/{p1}/desistir", headers=auth).get_json()["protocolo"]
    r2 = c.post(f"/api/orders/{p2}/desistir", headers=auth).get_json()["protocolo"]
    assert r1 != r2
