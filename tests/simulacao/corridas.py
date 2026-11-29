"""Condições de corrida: várias pessoas (ou um clique duplo) fazendo a mesma coisa no
mesmo instante. Confere o estoque e os pedidos depois de cada rajada.

Uso: python -m tests.simulacao.corridas
"""

from __future__ import annotations

import threading
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from tests.simulacao.comum import (
    ADMIN,
    TESTE,
    Relatorio,
    Sessao,
    cadastrar,
    entrar,
    estoque_da_variante,
)

rel = Relatorio("corridas")


def ao_mesmo_tempo(funcoes: list) -> list:
    """Dispara todas juntas, soltas por uma barreira."""
    barreira = threading.Barrier(len(funcoes))

    def rodar(f):
        barreira.wait()
        try:
            return f()
        except Exception as erro:  # noqa: BLE001 - a simulação registra qualquer falha
            return erro

    with ThreadPoolExecutor(len(funcoes)) as ex:
        return list(ex.map(rodar, funcoes))


def variante_com(admin: Sessao, quantidade: int) -> str:
    dados = admin.get("/api/painel/estoque", params={"situacao": "todos"}).json()["itens"]
    for linha in dados:
        if linha["disponivel"] == quantidade and linha["ativa"]:
            return linha["sku"]
    # Ajusta uma variante para ter exatamente `quantidade` peças.
    linha = next(x for x in dados if x["disponivel"] > quantidade and x["ativa"])
    admin.post(
        f"/api/painel/variantes/{linha['sku']}/movimento",
        json={
            "tipo": "adjustment",
            "quantidade": quantidade - linha["disponivel"],
            "motivo": "simulação",
        },
    )
    return linha["sku"]


def ultima_peca(admin: Sessao) -> None:
    sku = variante_com(admin, 1)
    compradores = [cadastrar() for _ in range(10)]
    respostas = ao_mesmo_tempo([lambda s=s: s.checkout([(sku, 1)]) for s in compradores])
    codigos = Counter(getattr(r, "status_code", type(r).__name__) for r in respostas)
    est = estoque_da_variante(sku, admin)
    rel.registrar(
        "C01",
        "10 pessoas compram a última peça no mesmo instante: só uma leva",
        "OK" if codigos.get(201, 0) == 1 and est["disponivel"] >= 0 else "FALHA",
        f"respostas {dict(codigos)}, disponível {est['disponivel']}, reservado {est['reservado']}",
    )


def duplo_clique(admin: Sessao) -> None:
    s = cadastrar()
    sku = variante_com(admin, 5)
    chave = uuid.uuid4().hex
    respostas = ao_mesmo_tempo([lambda: s.checkout([(sku, 1)], chave=chave) for _ in range(8)])
    numeros = {
        r.json().get("number") for r in respostas if getattr(r, "status_code", 0) in (200, 201)
    }
    erros = [
        getattr(r, "status_code", repr(r))
        for r in respostas
        if getattr(r, "status_code", 0) not in (200, 201)
    ]
    est = estoque_da_variante(sku, admin)
    rel.registrar(
        "C02",
        "Duplo clique (8x a mesma Idempotency-Key) cria um pedido só",
        "OK" if len(numeros) == 1 and not erros and est["reservado"] == 1 else "FALHA",
        f"{len(numeros)} pedidos, erros {erros}, reservado {est['reservado']}",
    )


def pagamento_duplo(admin: Sessao) -> None:
    s = cadastrar()
    sku = variante_com(admin, 5)
    numero = s.checkout([(sku, 1)]).json()["number"]
    respostas = ao_mesmo_tempo(
        [
            lambda: s.post(
                f"/api/orders/{numero}/payments",
                json={"metodo": "card", "card_token": "tok_aprovado"},
            )
            for _ in range(6)
        ]
        + [
            lambda: s.post(f"/api/orders/{numero}/payments", json={"metodo": "pix"})
            for _ in range(2)
        ]
    )
    codigos = Counter(getattr(r, "status_code", type(r).__name__) for r in respostas)
    pedido = s.get(f"/api/orders/{numero}").json()
    aprovados = sum(1 for p in pedido["payments"] if p["status"] == "approved")
    est = estoque_da_variante(sku, admin)
    rel.registrar(
        "C03",
        "Pagar o mesmo pedido em 8 abas ao mesmo tempo cobra uma vez só",
        "OK"
        if aprovados == 1
        and 500 not in codigos
        and est["disponivel"] == 4
        and est["reservado"] == 0
        else "FALHA",
        f"respostas {dict(codigos)}, cobranças aprovadas {aprovados}, status {pedido['status']}, "
        f"disponível {est['disponivel']} (esperado 4), reservado {est['reservado']}",
    )


def pix_e_simulacao(admin: Sessao) -> None:
    s = cadastrar()
    sku = variante_com(admin, 5)
    numero = s.checkout([(sku, 1)]).json()["number"]
    s.post(f"/api/orders/{numero}/payments", json={"metodo": "pix"})
    respostas = ao_mesmo_tempo(
        [lambda: s.post(f"/api/orders/{numero}/simulate") for _ in range(5)]
        + [
            lambda: s.post(f"/api/orders/{numero}/simulate", params={"desfecho": "expired"})
            for _ in range(3)
        ]
    )
    codigos = Counter(getattr(r, "status_code", type(r).__name__) for r in respostas)
    est = estoque_da_variante(sku, admin)
    status = s.get(f"/api/orders/{numero}").json()["status"]
    coerente = (status == "paid" and est["disponivel"] == 4) or (
        status == "expired" and est["disponivel"] == 5
    )
    lancamentos = Counter(k for (k,) in _lancamentos(numero))
    # Uma reserva só pode terminar de um jeito: uma baixa (pago) OU uma devolução (vencido).
    coerente = (
        coerente
        and lancamentos["reserve"] == 1
        and lancamentos["commit"] + lancamentos["release"] == 1
    )
    rel.registrar(
        "C04",
        "Aprovação e expiração do Pix chegando juntas deixam pedido e estoque coerentes",
        "OK" if coerente and est["reservado"] == 0 and 500 not in codigos else "FALHA",
        f"respostas {dict(codigos)}, pedido {status}, lançamentos {dict(lancamentos)}, "
        f"disponível {est['disponivel']}, reservado {est['reservado']}",
    )


def _lancamentos(numero: str) -> list[tuple[str]]:
    import sqlite3
    from pathlib import Path

    with sqlite3.connect(Path(__file__).resolve().parents[2] / "sim.db") as conn:
        return conn.execute(
            "SELECT kind FROM stock_entries WHERE reference = ?", (numero,)
        ).fetchall()


def cadastro_duplo() -> None:
    from tests.simulacao.comum import cliente, ip_novo

    email = f"duplo-{uuid.uuid4().hex[:8]}@exemplo.com"
    respostas = ao_mesmo_tempo(
        [
            lambda: cliente(ip_novo()).post(
                "/api/auth/register",
                json={"nome": "Duplo", "email": email, "senha": "Senha-Forte-2026!"},
            )
            for _ in range(6)
        ]
    )
    codigos = Counter(getattr(r, "status_code", type(r).__name__) for r in respostas)
    rel.registrar(
        "C05",
        "Cadastrar o mesmo e-mail em 6 abas cria uma conta e responde 409 às outras",
        "OK" if codigos.get(201) == 1 and codigos.get(409) == 5 else "FALHA",
        f"{dict(codigos)}",
    )


def favoritos_e_enderecos() -> None:
    s = cadastrar()
    r1 = ao_mesmo_tempo(
        [
            lambda: s.post("/api/me/favorites", json={"slug": "garrafa-termo-artico"})
            for _ in range(6)
        ]
    )
    lista = s.get("/api/me/favorites").json()
    slugs = [f.get("slug") for f in (lista if isinstance(lista, list) else lista.get("itens", []))]
    codigos = Counter(getattr(r, "status_code", type(r).__name__) for r in r1)
    rel.registrar(
        "C06",
        "Favoritar o mesmo produto 6x ao mesmo tempo não duplica nem dá erro 500",
        "OK" if slugs.count("garrafa-termo-artico") == 1 and 500 not in codigos else "FALHA",
        f"respostas {dict(codigos)}, favoritos {slugs}",
    )

    corpo = {
        "rotulo": "Casa",
        "destinatario": "Fulano",
        "cep": "01310-100",
        "logradouro": "Av. Paulista",
        "numero": "1",
        "complemento": "",
        "bairro": "Bela Vista",
        "cidade": "São Paulo",
        "uf": "SP",
    }
    r2 = ao_mesmo_tempo(
        [lambda: s.post("/api/me/addresses", json={**corpo, "padrao": True}) for _ in range(6)]
    )
    ends = s.get("/api/me/addresses").json()
    ends = ends if isinstance(ends, list) else ends.get("itens", [])
    padroes = sum(1 for e in ends if e.get("padrao"))
    codigos = Counter(getattr(r, "status_code", type(r).__name__) for r in r2)
    rel.registrar(
        "C07",
        "Criar 6 endereços 'padrão' ao mesmo tempo deixa um padrão só",
        "OK" if padroes == 1 and 500 not in codigos else "FALHA",
        f"respostas {dict(codigos)}, {len(ends)} endereços, {padroes} marcados como padrão",
    )


def expiracao_dupla(admin: Sessao) -> None:
    """Pix vencido aberto em 8 abas ao mesmo tempo: a reserva volta uma vez só."""
    import sqlite3
    from pathlib import Path

    s = cadastrar()
    sku = variante_com(admin, 5)
    numero = s.checkout([(sku, 2)]).json()["number"]
    s.post(f"/api/orders/{numero}/payments", json={"metodo": "pix"})
    banco = Path(__file__).resolve().parents[2] / "sim.db"
    with sqlite3.connect(banco) as conn:  # faz o prazo do Pix vencer agora
        conn.execute(
            "UPDATE orders SET reserved_until = '2000-01-01 00:00:00' WHERE number = ?", (numero,)
        )
    respostas = ao_mesmo_tempo([lambda: s.get(f"/api/orders/{numero}") for _ in range(8)])
    codigos = Counter(getattr(r, "status_code", type(r).__name__) for r in respostas)
    est = estoque_da_variante(sku, admin)
    rel.registrar(
        "C09",
        "Pix vencido aberto em 8 abas devolve a reserva uma vez só",
        "OK"
        if est["disponivel"] == 5 and est["reservado"] == 0 and 500 not in codigos
        else "FALHA",
        f"respostas {dict(codigos)}, disponível {est['disponivel']} (esperado 5), "
        f"reservado {est['reservado']}",
    )


def abas_simultaneas() -> None:
    """4 abas abertas juntas renovam a sessão com o mesmo cookie de refresh."""
    from tests.simulacao.comum import cliente, ip_novo

    s = cadastrar()
    http = cliente(ip_novo())
    http.post("/api/auth/login", json={"email": s.email, "senha": "Senha-Forte-2026!"})
    cookie = http.cookies.get("drop_refresh")
    respostas = ao_mesmo_tempo(
        [
            lambda: cliente().post("/api/auth/refresh", cookies={"drop_refresh": cookie})
            for _ in range(4)
        ]
    )
    codigos = Counter(getattr(r, "status_code", type(r).__name__) for r in respostas)
    # A aba que ganhou recebeu um cookie novo: a sessão tem que continuar viva com ele.
    vencedora = next((r for r in respostas if getattr(r, "status_code", 0) == 200), None)
    depois = (
        cliente().post(
            "/api/auth/refresh", cookies={"drop_refresh": vencedora.cookies.get("drop_refresh")}
        )
        if vencedora
        else None
    )
    viva = depois is not None and depois.status_code == 200
    rel.registrar(
        "C10",
        "Abrir a loja em 4 abas ao mesmo tempo não desloga o cliente",
        "OK" if viva and codigos.get(200, 0) >= 1 else "FALHA",
        f"renovações {dict(codigos)}; sessão depois: {'viva' if viva else 'derrubada'}",
    )


def invariantes(admin: Sessao) -> None:
    itens = admin.get("/api/painel/estoque", params={"situacao": "todos"}).json()["itens"]
    ruins = [
        f"{i['sku']} disp {i['disponivel']} res {i['reservado']}"
        for i in itens
        if i["disponivel"] < 0 or i["reservado"] < 0
    ]
    rel.registrar(
        "C08",
        f"Invariante: nenhuma das {len(itens)} variantes com disponível ou reservado negativo",
        "FALHA" if ruins else "OK",
        ", ".join(ruins[:5]),
    )


def main() -> int:
    admin = entrar(*ADMIN)
    if not admin or not entrar(*TESTE):
        raise SystemExit("login inicial falhou")
    ultima_peca(admin)
    duplo_clique(admin)
    pagamento_duplo(admin)
    pix_e_simulacao(admin)
    cadastro_duplo()
    favoritos_e_enderecos()
    expiracao_dupla(admin)
    abas_simultaneas()
    invariantes(admin)
    return rel.fechar()


if __name__ == "__main__":
    raise SystemExit(main())
