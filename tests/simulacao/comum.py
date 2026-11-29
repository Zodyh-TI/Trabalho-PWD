"""Utilitários da simulação: login, cadastro, checkout e um registro de resultados.

Roda contra um servidor local isolado (ver tests/simulacao/README.md), nunca contra o
site publicado.
"""

from __future__ import annotations

import json
import os
import random
import string
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx

BASE = os.environ.get("SIM_URL", "http://127.0.0.1:8100")
RAIZ = Path(__file__).resolve().parent
RESULTADOS = RAIZ / "resultados"

ADMIN = (os.environ.get("ADMIN_EMAIL", "admin@drop.com"), os.environ.get("ADMIN_SENHA", ""))
TESTE = ("teste@drop.com", "Teste@2025")
OUTRO = ("outro@drop.com", "Outro@2025")

ENDERECO = {
    "cep": "01310-100",
    "logradouro": "Avenida Paulista",
    "numero": "1000",
    "complemento": "",
    "bairro": "Bela Vista",
    "cidade": "São Paulo",
    "uf": "SP",
}


def ip_novo() -> str:
    """Endereço de loopback próprio (127.x.y.z): o servidor vê outro cliente.

    Serve para um teste de força bruta não herdar o bloqueio de IP de outro.
    """
    return f"127.{random.randint(1, 250)}.{random.randint(1, 250)}.{random.randint(2, 250)}"


def cliente(ip: str | None = None, **kw) -> httpx.Client:
    if ip:
        kw["transport"] = httpx.HTTPTransport(local_address=ip)
    return httpx.Client(base_url=BASE, timeout=60, **kw)


@dataclass
class Sessao:
    email: str
    token: str
    http: httpx.Client = field(repr=False)

    @property
    def h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def get(self, url: str, **kw) -> httpx.Response:
        return self.http.get(url, headers={**self.h, **kw.pop("headers", {})}, **kw)

    def post(self, url: str, **kw) -> httpx.Response:
        return self.http.post(url, headers={**self.h, **kw.pop("headers", {})}, **kw)

    def checkout(
        self, itens: list[tuple[str, int]], chave: str | None = None, **extra
    ) -> httpx.Response:
        corpo = {
            "nome": "Cliente Simulado",
            "email": self.email,
            **ENDERECO,
            "itens": [{"sku": s, "quantidade": q} for s, q in itens],
            **extra,
        }
        return self.post(
            "/api/checkout", json=corpo, headers={"Idempotency-Key": chave or uuid.uuid4().hex}
        )


def entrar(email: str, senha: str, http: httpx.Client | None = None) -> Sessao | None:
    http = http or cliente()
    r = http.post("/api/auth/login", json={"email": email, "senha": senha})
    if r.status_code != 200:
        return None
    return Sessao(email, r.json()["access_token"], http)


def cadastrar(
    nome: str | None = None,
    email: str | None = None,
    senha: str = "Senha-Forte-2026!",
    ip: str | None = None,
) -> Sessao:
    http = cliente(ip or ip_novo())
    sufixo = "".join(random.choices(string.ascii_lowercase + string.digits, k=10))
    email = email or f"sim-{sufixo}@exemplo.com"
    r = http.post(
        "/api/auth/register",
        json={"nome": nome or "Pessoa Simulada", "email": email, "senha": senha},
    )
    if r.status_code != 201:
        raise RuntimeError(f"cadastro falhou: {r.status_code} {r.text[:200]}")
    return Sessao(email, r.json()["access_token"], http)


def estoque_da_variante(sku: str, admin: Sessao) -> dict:
    """Linha do painel de estoque da variante (disponível, reservado, físico)."""
    r = admin.get("/api/painel/estoque", params={"busca": sku})
    dados = r.json()
    linhas = dados.get("itens", dados) if isinstance(dados, dict) else dados
    for linha in linhas:
        if linha.get("sku") == sku:
            return linha
    raise RuntimeError(f"SKU {sku} fora do painel de estoque: {str(dados)[:200]}")


class Relatorio:
    def __init__(self, nome: str) -> None:
        self.nome = nome
        self.itens: list[dict] = []

    def registrar(self, codigo: str, titulo: str, situacao: str, detalhe: str = "") -> None:
        self.itens.append(
            {"id": codigo, "titulo": titulo, "situacao": situacao, "detalhe": detalhe}
        )
        print(
            f"[{situacao:<5}] {codigo} {titulo}" + (f" -- {detalhe}" if detalhe else ""), flush=True
        )

    def fechar(self) -> int:
        falhas = sum(1 for i in self.itens if i["situacao"] == "FALHA")
        avisos = sum(1 for i in self.itens if i["situacao"] == "AVISO")
        print(f"\n{len(self.itens)} verificações, {falhas} falhas, {avisos} avisos")
        RESULTADOS.mkdir(exist_ok=True)
        rodada = os.environ.get("SIM_RODADA", "atual")
        (RESULTADOS / f"{self.nome}-{rodada}.json").write_text(
            json.dumps(self.itens, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return 1 if falhas else 0
