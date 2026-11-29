"""Regressões achadas na simulação de 27/11/2026 (tests/simulacao/).

Cada teste aqui reproduz, em pequeno, um defeito que a simulação com muitos
usuários ao mesmo tempo encontrou, e confere a correção.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from flask.testing import FlaskClient

from app.api.routers.painel import _celula_segura
from app.domain.stock import StockEntryKind, compute_balance
from app.infra.db import sessao_avulsa
from app.infra.models import Product, RefreshTokenRow, StockEntryRow, Variant
from app.main import app
from scripts.seed import conferir_senha_do_admin
from tests.conftest import nova_conta

ENDERECO = {
    "nome": "Pessoa Teste",
    "email": "pessoa@teste.com",
    "cep": "01310-100",
    "logradouro": "Avenida Paulista",
    "numero": "1000",
    "complemento": "",
    "bairro": "Bela Vista",
    "cidade": "São Paulo",
    "uf": "SP",
}


def _variante(pecas: int) -> str:
    """Cria um produto com uma variante e `pecas` em estoque; devolve o SKU."""
    sufixo = uuid.uuid4().hex[:8]
    with sessao_avulsa() as s:
        produto = Product(slug=f"teste-{sufixo}", name=f"Teste {sufixo}", base_price_cents=10000)
        variante = Variant(sku=f"TST-{sufixo}", size="U", color="Preto")
        produto.variants.append(variante)
        s.add(produto)
        s.flush()
        s.add(StockEntryRow(variant_id=variante.id, kind=StockEntryKind.INBOUND, quantity=pecas))
        s.commit()
        return variante.sku


def _checkout(cliente: FlaskClient, auth: dict[str, str], itens: list[tuple[str, int]], chave=None):
    return cliente.post(
        "/api/checkout",
        json={**ENDERECO, "itens": [{"sku": s, "quantidade": q} for s, q in itens]},
        headers={**auth, "Idempotency-Key": chave or uuid.uuid4().hex},
    )


def _disponivel(sku: str) -> int:
    """Saldo disponível pelo mesmo cálculo do domínio (o ledger da variante)."""
    with sessao_avulsa() as s:
        variante = s.query(Variant).filter(Variant.sku == sku).one()
        return compute_balance(variante.to_domain_entries()).available


# --------------------------------------------------------------- estoque


def test_sku_repetido_em_varias_linhas_nao_vende_alem_do_estoque(cliente: FlaskClient) -> None:
    sku = _variante(1)
    r = _checkout(cliente, nova_conta(), [(sku, 1), (sku, 1), (sku, 1)])
    assert r.status_code == 409, r.get_data(as_text=True)
    assert _disponivel(sku) == 1


def test_sku_repetido_que_cabe_no_estoque_vira_uma_linha(cliente: FlaskClient) -> None:
    sku = _variante(5)
    r = _checkout(cliente, nova_conta(), [(sku, 2), (sku, 1)])
    assert r.status_code == 201
    itens = r.get_json()["items"]
    assert len(itens) == 1 and itens[0]["quantity"] == 3
    assert _disponivel(sku) == 2


def _ao_mesmo_tempo(funcoes):
    barreira = threading.Barrier(len(funcoes))
    saida: list = [None] * len(funcoes)

    def rodar(i, f):
        barreira.wait()
        with app.app_context():
            saida[i] = f()

    fios = [threading.Thread(target=rodar, args=(i, f)) for i, f in enumerate(funcoes)]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    return saida


def test_ultima_peca_disputada_por_varias_pessoas_vai_para_uma_so() -> None:
    sku = _variante(1)
    contas = [nova_conta() for _ in range(6)]
    respostas = _ao_mesmo_tempo(
        [lambda a=a: _checkout(app.test_client(), a, [(sku, 1)]).status_code for a in contas]
    )
    assert respostas.count(201) == 1, respostas
    assert _disponivel(sku) == 0


def test_duplo_clique_no_checkout_nao_da_erro(cliente: FlaskClient) -> None:
    sku = _variante(5)
    auth, chave = nova_conta(), uuid.uuid4().hex
    respostas = _ao_mesmo_tempo(
        [lambda: _checkout(app.test_client(), auth, [(sku, 1)], chave) for _ in range(5)]
    )
    assert sorted(r.status_code for r in respostas) == [200, 200, 200, 200, 201]
    assert len({r.get_json()["number"] for r in respostas}) == 1


def test_pagar_em_varias_abas_cobra_uma_vez() -> None:
    sku = _variante(5)
    auth = nova_conta()
    numero = _checkout(app.test_client(), auth, [(sku, 1)]).get_json()["number"]
    _ao_mesmo_tempo(
        [
            lambda: app.test_client().post(
                f"/api/orders/{numero}/payments",
                json={"metodo": "card", "card_token": "tok_aprovado"},
                headers=auth,
            )
            for _ in range(5)
        ]
    )
    pedido = app.test_client().get(f"/api/orders/{numero}", headers=auth).get_json()
    assert sum(p["status"] == "approved" for p in pedido["payments"]) == 1
    assert _disponivel(sku) == 4


# --------------------------------------------------------------- sessão


def _login(email: str, senha: str = "senha-forte-123"):
    c = app.test_client()
    r = c.post("/api/auth/login", json={"email": email, "senha": senha})
    return c, r


def test_varias_abas_renovando_juntas_nao_derrubam_a_sessao() -> None:
    auth = nova_conta()
    email = app.test_client().get("/api/auth/me", headers=auth).get_json()["email"]
    c, _ = _login(email)
    cookie = c.get_cookie("drop_refresh", path="/api/auth").value

    def renovar():
        outro = app.test_client()
        outro.set_cookie("drop_refresh", cookie, path="/api/auth")
        return outro.post("/api/auth/refresh")

    respostas = _ao_mesmo_tempo([renovar for _ in range(4)])
    assert all(r.status_code == 200 for r in respostas)
    # E a sessão segue viva com o cookie que o navegador guardou por último.
    novo = respostas[-1].headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
    seguinte = app.test_client()
    seguinte.set_cookie("drop_refresh", novo, path="/api/auth")
    assert seguinte.post("/api/auth/refresh").status_code == 200


def test_refresh_antigo_fora_da_janela_continua_derrubando_a_familia() -> None:
    auth = nova_conta()
    email = app.test_client().get("/api/auth/me", headers=auth).get_json()["email"]
    c, _ = _login(email)
    antigo = c.get_cookie("drop_refresh", path="/api/auth").value
    assert c.post("/api/auth/refresh").status_code == 200
    # Envelhece a rotação para fora da janela de tolerância.
    with sessao_avulsa() as s:
        s.query(RefreshTokenRow).filter(RefreshTokenRow.replaced_by != "").update(
            {"revoked_at": datetime.now(UTC) - timedelta(minutes=5)}
        )
        s.commit()
    ladrao = app.test_client()
    ladrao.set_cookie("drop_refresh", antigo, path="/api/auth")
    assert ladrao.post("/api/auth/refresh").status_code == 401
    assert c.post("/api/auth/refresh").status_code == 401  # a família caiu


def test_refresh_antigo_nao_ressuscita_sessao_depois_do_logout() -> None:
    auth = nova_conta()
    email = app.test_client().get("/api/auth/me", headers=auth).get_json()["email"]
    c, _ = _login(email)
    antigo = c.get_cookie("drop_refresh", path="/api/auth").value
    assert c.post("/api/auth/refresh").status_code == 200
    c.post("/api/auth/logout")
    volta = app.test_client()
    volta.set_cookie("drop_refresh", antigo, path="/api/auth")
    assert volta.post("/api/auth/refresh").status_code == 401


def test_login_certo_nao_zera_o_freio_do_ip() -> None:
    from app.api.deps import get_freio

    freio = get_freio()
    limite_original = freio.politica
    from app.domain.identity import PoliticaDeTentativas

    freio.politica = PoliticaDeTentativas(limite=3, janela=timedelta(minutes=5))
    try:
        auth = nova_conta()
        email = app.test_client().get("/api/auth/me", headers=auth).get_json()["email"]
        ip = {"REMOTE_ADDR": "10.77.0.1"}
        c = app.test_client()
        codigos = []
        for i in range(8):
            r = c.post(
                "/api/auth/login",
                json={"email": f"alvo{i}-{uuid.uuid4().hex[:4]}@teste.com", "senha": "chute"},
                environ_base=ip,
            )
            codigos.append(r.status_code)
            if i % 2:
                c.post("/api/auth/login", json={"email": email, "senha": "senha-forte-123"},
                       environ_base=ip)
        assert 429 in codigos
    finally:
        freio.politica = limite_original


# --------------------------------------------------------------- entrada


def test_cabecalhos_de_seguranca(cliente: FlaskClient) -> None:
    for url in ("/", "/api/products"):
        h = cliente.get(url).headers
        assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
        assert "'sha256-" in h["Content-Security-Policy"]
        assert h["X-Content-Type-Options"] == "nosniff"
        assert h["X-Frame-Options"] == "DENY"


def test_requisicao_gigante_e_recusada(cliente: FlaskClient) -> None:
    r = cliente.post("/api/auth/login", data=b"x" * (2 * 1024 * 1024),
                     content_type="application/json")
    assert r.status_code == 413


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ('=HYPERLINK("http://x")', '\'=HYPERLINK("http://x")'),
        ("+1+1", "'+1+1"),
        ("@SOMA(A1)", "'@SOMA(A1)"),
        ("Ana Souza", "Ana Souza"),
        (42, 42),
    ],
)
def test_celula_csv_neutraliza_formula(valor, esperado) -> None:
    assert _celula_segura(valor) == esperado


def test_seed_recusa_senha_de_exemplo_em_producao() -> None:
    conferir_senha_do_admin("drop-admin-2026", debug=True)  # desenvolvimento: aceita
    with pytest.raises(SystemExit):
        conferir_senha_do_admin("drop-admin-2026", debug=False)
    with pytest.raises(SystemExit):
        conferir_senha_do_admin("curta", debug=False)
    conferir_senha_do_admin("uma-senha-longa-e-forte", debug=False)
