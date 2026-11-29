"""Carga: muita gente ao mesmo tempo. Rajada de cadastros, clientes navegando e
comprando, visitantes anônimos olhando a vitrine. Mede latência e erros.

Uso: python -m tests.simulacao.carga   (SIM_USUARIOS, SIM_VISITANTES, SIM_SEGUNDOS)
"""

from __future__ import annotations

import json
import os
import random
import statistics
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from tests.simulacao.comum import RESULTADOS, Sessao, cadastrar, cliente, ip_novo

USUARIOS = int(os.environ.get("SIM_USUARIOS", 40))
VISITANTES = int(os.environ.get("SIM_VISITANTES", 60))
SEGUNDOS = int(os.environ.get("SIM_SEGUNDOS", 45))

medidas: dict[str, list[tuple[int, float]]] = defaultdict(list)
trava = threading.Lock()


def medir(tipo: str, f) -> object:
    inicio = time.perf_counter()
    try:
        r = f()
        status = r.status_code
    except Exception:  # noqa: BLE001 - conta como erro de rede
        r, status = None, 0
    with trava:
        medidas[tipo].append((status, (time.perf_counter() - inicio) * 1000))
    return r


def p(valores: list[float], q: float) -> float:
    if not valores:
        return 0
    ordenados = sorted(valores)
    return ordenados[min(len(ordenados) - 1, int(q * len(ordenados)))]


def main() -> int:
    vitrine = cliente().get("/api/products").json()
    slugs = [x["slug"] for x in vitrine]

    # 1) Rajada de cadastros (cada um de um IP, como pessoas diferentes).
    inicio = time.perf_counter()
    with ThreadPoolExecutor(USUARIOS) as ex:
        sessoes: list[Sessao] = [
            s for s in ex.map(lambda _: medir_cadastro(), range(USUARIOS)) if s
        ]
    rajada = time.perf_counter() - inicio
    print(f"Cadastros: {len(sessoes)}/{USUARIOS} em {rajada:.1f}s", flush=True)

    fim = time.time() + SEGUNDOS

    def cliente_logado(s: Sessao) -> None:
        while time.time() < fim:
            sorte = random.random()
            if sorte < 0.35:
                medir("GET /api/products", lambda: s.http.get("/api/products"))
            elif sorte < 0.6:
                slug = random.choice(slugs)
                medir("GET /api/products/<slug>", lambda: s.http.get(f"/api/products/{slug}"))
            elif sorte < 0.7:
                medir(
                    "GET páginas",
                    lambda: s.http.get(
                        random.choice(["/", "/colecao.html", "/produto.html", "/conta/"])
                    ),
                )
            elif sorte < 0.78:
                medir("GET /api/auth/me/orders", lambda: s.get("/api/auth/me/orders"))
            elif sorte < 0.85:
                medir(
                    "POST /api/me/favorites",
                    lambda: s.post("/api/me/favorites", json={"slug": random.choice(slugs)}),
                )
            elif sorte < 0.9:
                medir("GET /api/me/clube", lambda: s.get("/api/me/clube"))
            else:
                comprar(s, slugs)
            time.sleep(random.uniform(0.1, 0.5))

    def visitante() -> None:
        http = cliente(ip_novo())
        time.sleep(random.uniform(0, SEGUNDOS / 2))
        for _ in range(random.randint(3, 8)):
            medir(
                "GET páginas",
                lambda: http.get(
                    random.choice(
                        ["/", "/colecao.html", "/static/css/base.css", "/static/js/api.js"]
                    )
                ),
            )
            medir("GET /api/products", lambda: http.get("/api/products"))
            time.sleep(random.uniform(0.2, 1.0))

    inicio = time.perf_counter()
    with ThreadPoolExecutor(len(sessoes) + VISITANTES) as ex:
        tarefas = [ex.submit(cliente_logado, s) for s in sessoes] + [
            ex.submit(visitante) for _ in range(VISITANTES)
        ]
        for t in tarefas:
            t.result()
    duracao = time.perf_counter() - inicio

    linhas = []
    total = erros = 0
    exemplos: set[str] = set()
    for tipo, lista in sorted(medidas.items()):
        tempos = [ms for st, ms in lista if st]
        ruins = [st for st, _ in lista if st == 0 or st >= 500]
        total += len(lista)
        erros += len(ruins)
        exemplos.update(f"{tipo}: {st}" for st in ruins)
        linhas.append(
            {
                "tipo": tipo,
                "n": len(lista),
                "erros": len(ruins),
                "p50": round(p(tempos, 0.5)),
                "p95": round(p(tempos, 0.95)),
                "max": round(max(tempos, default=0)),
            }
        )
        print(
            f"{tipo:<28} n={len(lista):<5} erros={len(ruins):<3} p50={p(tempos, 0.5):>6.0f}ms "
            f"p95={p(tempos, 0.95):>6.0f}ms max={max(tempos, default=0):>6.0f}ms"
        )
    resumo = {
        "usuarios": USUARIOS,
        "visitantes": VISITANTES,
        "segundos": SEGUNDOS,
        "requisicoes": total,
        "por_segundo": round(total / duracao),
        "erros": erros,
        "exemplos": sorted(exemplos)[:10],
        "cadastro_rajada_s": round(rajada, 1),
        "mediana_geral_ms": round(statistics.median([ms for v in medidas.values() for _, ms in v])),
        "linhas": linhas,
    }
    print(
        json.dumps({k: v for k, v in resumo.items() if k != "linhas"}, ensure_ascii=False, indent=2)
    )
    RESULTADOS.mkdir(exist_ok=True)
    (RESULTADOS / f"carga-{os.environ.get('SIM_RODADA', 'atual')}.json").write_text(
        json.dumps(resumo, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 1 if erros else 0


def medir_cadastro() -> Sessao | None:
    inicio = time.perf_counter()
    try:
        s = cadastrar()
        st = 201
    except Exception:  # noqa: BLE001
        s, st = None, 500
    with trava:
        medidas["POST /api/auth/register"].append((st, (time.perf_counter() - inicio) * 1000))
    return s


def comprar(s: Sessao, slugs: list[str]) -> None:
    produto = s.http.get(f"/api/products/{random.choice(slugs)}").json()
    variantes = [v for v in produto["variants"] if v["available"] > 0]
    if not variantes:
        return
    r = medir("POST /api/checkout", lambda: s.checkout([(random.choice(variantes)["sku"], 1)]))
    if r is None or r.status_code not in (200, 201):
        return
    numero = r.json()["number"]
    medir(
        "POST pagamento",
        lambda: s.post(
            f"/api/orders/{numero}/payments", json={"metodo": "card", "card_token": "tok_aprovado"}
        ),
    )
    medir("GET rastreio", lambda: s.get(f"/api/orders/{numero}/tracking"))


if __name__ == "__main__":
    raise SystemExit(main())
