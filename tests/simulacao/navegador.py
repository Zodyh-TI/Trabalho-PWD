"""Pessoas de verdade em navegadores de verdade, ao mesmo tempo.

- clientes (computador e celular) que entram, escolhem produto, põem na sacola, passam
  pelas 4 etapas do checkout, pagam (Pix simulado ou cartão) e abrem o rastreio,
  com cliques duplos, voltar e recarregar no meio;
- visitantes que só olham a vitrine, buscam, filtram e ligam a acessibilidade;
- uma cliente maliciosa com nome e endereço contendo HTML/JS (teste de XSS armazenado);
- administradores navegando pelo painel e baixando relatórios;
- um "macaco" clicando em tudo.

Coleta erros de console (inclusive bloqueios de CSP), exceções de página, respostas 5xx,
execução de XSS e páginas mais largas que a tela do celular.

Uso: python -m tests.simulacao.navegador   (SIM_SEGUNDOS, SIM_CLIENTES, SIM_VISITANTES)
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
from collections import Counter

from playwright.async_api import Browser, Page, async_playwright

from tests.simulacao.comum import ADMIN, BASE, RESULTADOS, cadastrar

SEGUNDOS = int(os.environ.get("SIM_SEGUNDOS", 150))
CLIENTES = int(os.environ.get("SIM_CLIENTES", 6))
VISITANTES = int(os.environ.get("SIM_VISITANTES", 14))
FIM = time.time() + SEGUNDOS
XSS = '<img src=x onerror="window.__xss=(window.__xss||0)+1">'

problemas: list[dict] = []
#: Páginas em que o agente vai confirmar de propósito (desistência da compra).
DIALOGO_ESPERADO: dict[int, bool] = {}
contagem: Counter = Counter()
PAGINAS = [
    "/",
    "/colecao.html",
    "/carrinho.html",
    "/conta/",
    "/conta/pedidos.html",
    "/conta/enderecos.html",
    "/conta/favoritos.html",
    "/conta/clube.html",
]


def problema(agente: str, tipo: str, url: str, detalhe: str) -> None:
    problemas.append({"agente": agente, "tipo": tipo, "url": url, "detalhe": detalhe[:300]})


def vigiar(page: Page, agente: str) -> None:
    def console(m) -> None:
        texto = m.text
        if m.type == "error" and "net::ERR_ABORTED" not in texto and "favicon" not in texto:
            problema(
                agente, "csp" if "Content Security Policy" in texto else "console", page.url, texto
            )

    page.on("console", console)
    page.on("pageerror", lambda e: problema(agente, "excecao", page.url, str(e)))
    page.on(
        "response",
        lambda r: r.status >= 500 and problema(agente, f"http {r.status}", r.url, r.request.method),
    )
    page.on(
        "dialog",
        lambda d: (
            asyncio.ensure_future(d.accept())
            if DIALOGO_ESPERADO.get(id(page))
            else (
                problema(agente, "dialogo inesperado", page.url, d.message),
                os.environ.get("SIM_DEBUG")
                and print("DIALOGO INESPERADO", agente, page.url, f"{time.time():.2f}", flush=True),
                asyncio.ensure_future(d.dismiss()),
            )
        ),
    )


async def largura(page: Page, agente: str) -> None:
    w = await page.evaluate("[document.documentElement.scrollWidth, innerWidth]")
    if w[0] > w[1] + 2:
        problema(
            agente, "pagina mais larga que a tela", page.url, f"{w[0]}px numa tela de {w[1]}px"
        )


async def novo(browser: Browser, celular: bool):
    ctx = await browser.new_context(
        base_url=BASE,
        locale="pt-BR",
        **(
            {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}
            if celular
            else {"viewport": {"width": 1366, "height": 860}}
        ),
    )
    return ctx, await ctx.new_page()


async def entrar(page: Page, email: str, senha: str) -> None:
    await page.goto("/entrar.html")
    await page.get_by_label("E-mail").fill(email)
    await page.get_by_label("Senha").fill(senha)
    await page.locator("#enviar").click()
    await page.wait_for_url(lambda u: "entrar.html" not in u, timeout=20_000)


async def comprar(page: Page, agente: str, slugs: list[str]) -> str:
    await page.goto(f"/produto.html?slug={random.choice(slugs)}")
    await page.locator("#adicionar").wait_for(timeout=10_000)
    medidas = page.locator("#medidas button:not([disabled])")
    if await medidas.count():
        await medidas.nth(random.randrange(await medidas.count())).click()
    if not await page.locator("#adicionar").is_enabled():
        return "produto esgotado"
    await page.locator("#adicionar").dblclick()  # gente apressada
    await page.wait_for_timeout(500)
    await page.goto("/checkout.html")
    await page.get_by_role("button", name="Continuar").click(timeout=10_000)
    await page.wait_for_timeout(300)
    novo = page.locator("#n-cep")
    if await novo.count():
        await novo.fill("01310-100")
        await page.locator("#n-numero").fill(str(random.randint(1, 999)))
        await page.wait_for_timeout(2500)  # CEP pela BrasilAPI
        for campo, valor in (
            ("logradouro", "Avenida Paulista"),
            ("bairro", "Bela Vista"),
            ("cidade", "São Paulo"),
        ):
            if not await page.locator(f"#n-{campo}").input_value():
                await page.locator(f"#n-{campo}").fill(valor)
        if not await page.locator("#n-uf").input_value():
            await page.locator("#n-uf").fill("SP")
    await page.get_by_role("button", name="Continuar").click()
    metodo = random.choice(["pix", "card"])
    await page.locator(f"input[name=metodo][value={metodo}]").check(timeout=10_000)
    await page.get_by_role("button", name="Revisar pedido").click()
    await page.locator("#confirmar").dblclick(timeout=10_000)  # clique duplo no pagamento
    await page.wait_for_url("**/pedido.html?n=*", timeout=30_000)
    if metodo == "pix":
        botao = page.locator("#simular")
        await botao.wait_for(timeout=15_000)
        await botao.dblclick()
        await page.wait_for_timeout(2500)
    await page.reload()
    await page.wait_for_timeout(1500)
    if random.random() < 0.25:
        botao = page.locator("#desistir")
        await botao.wait_for(timeout=10_000)
        DIALOGO_ESPERADO[id(page)] = True
        if os.environ.get("SIM_DEBUG"):
            print("DESISTIR clique", agente, page.url, f"{time.time():.2f}", flush=True)
        try:
            await botao.click()
            await page.get_by_text("Protocolo").first.wait_for(timeout=10_000)
        finally:
            DIALOGO_ESPERADO.pop(id(page), None)
            if os.environ.get("SIM_DEBUG"):
                print("DESISTIR fim", agente, f"{time.time():.2f}", flush=True)
        return f"compra concluída e desistência registrada ({metodo})"
    return f"compra concluída ({metodo})"


async def agente_cliente(
    browser: Browser, i: int, slugs: list[str], malicioso: bool = False
) -> None:
    nome = f"cliente{i}{'-xss' if malicioso else ''}{'-celular' if i % 2 else ''}"
    conta = cadastrar(nome=f"{XSS} Malicia" if malicioso else f"Cliente {i}")
    if malicioso:
        conta.post(
            "/api/me/addresses",
            json={
                "rotulo": XSS,
                "destinatario": XSS,
                "cep": "01310-100",
                "logradouro": XSS,
                "numero": "1",
                "complemento": XSS,
                "bairro": "Bela Vista",
                "cidade": "São Paulo",
                "uf": "SP",
                "padrao": True,
            },
        )
    ctx, page = await novo(browser, celular=bool(i % 2))
    vigiar(page, nome)
    try:
        await entrar(page, conta.email, "Senha-Forte-2026!")
        while time.time() < FIM:
            try:
                sorte = random.random()
                if sorte < 0.45:
                    contagem[await comprar(page, nome, slugs)] += 1
                elif sorte < 0.75:
                    await page.goto(random.choice(PAGINAS))
                    await page.wait_for_timeout(800)
                    await largura(page, nome)
                    contagem["abrir página da conta/vitrine"] += 1
                else:
                    await macaco(page)
                    contagem["clique ao acaso"] += 1
                if await page.evaluate("window.__xss || 0"):
                    problema(nome, "XSS EXECUTOU", page.url, "script injetado rodou")
            except Exception as erro:  # noqa: BLE001 - passo interrompido, segue
                contagem["passo interrompido"] += 1
                if os.environ.get("SIM_DEBUG"):
                    print(nome, type(erro).__name__, str(erro).splitlines()[0])
            await page.wait_for_timeout(random.randint(300, 1200))
    except Exception as erro:  # noqa: BLE001
        problema(nome, "agente parou", page.url, str(erro).splitlines()[0])
    finally:
        await ctx.close()


async def macaco(page: Page) -> None:
    alvos = page.locator("main button:visible, main a:visible, main [role=tab]:visible")
    n = await alvos.count()
    if not n:
        return
    for _ in range(4):
        # O mesmo elemento para conferir e clicar: com `nth()` a página podia se
        # redesenhar entre um e outro (o pedido atualiza sozinho) e o clique
        # caía noutro botão.
        alvo = await alvos.nth(random.randrange(n)).element_handle(timeout=2000)
        if alvo is None:
            continue
        # inner_text devolve o texto como aparece na tela: os botões são em
        # maiúsculas por CSS ("DESISTIR DA COMPRA"), então compara em minúsculas.
        texto = (await alvo.inner_text()).strip().lower()
        if any(
            p in texto for p in ("sair", "apagar", "excluir", "remover", "desistir", "cancelar")
        ):
            continue
        await alvo.click(timeout=3000)
        await page.wait_for_timeout(600)
        if random.random() < 0.3:
            await random.choice([page.go_back, page.reload])()
        return


async def agente_visitante(browser: Browser, i: int) -> None:
    await asyncio.sleep(random.uniform(0, min(SEGUNDOS / 2, 40)))
    nome = f"visitante{i}"
    ctx, page = await novo(browser, celular=i % 3 != 0)
    vigiar(page, nome)
    try:
        for _ in range(random.randint(4, 9)):
            try:
                acao = random.random()
                if acao < 0.4:
                    await page.goto(
                        random.choice(
                            ["/", "/colecao.html", "/colecao.html?familia=neve", "/carrinho.html"]
                        )
                    )
                    await page.wait_for_timeout(1000)
                    await largura(page, nome)
                    contagem["visitante abriu vitrine"] += 1
                elif acao < 0.6:
                    busca = page.locator("input[type=search]").first
                    await page.goto("/")
                    if await busca.count():
                        await busca.fill(
                            random.choice(["neve", "<script>", "prancha", "'or 1=1", "ç" * 50]),
                            timeout=3000,
                        )
                        await page.wait_for_timeout(700)
                    contagem["visitante buscou"] += 1
                elif acao < 0.75:
                    await page.goto("/")
                    for rotulo in ("Reduzir movimento", "Aumentar contraste"):
                        b = page.get_by_role("button", name=rotulo)
                        if await b.count():
                            await b.first.click(timeout=3000)
                    contagem["visitante ligou acessibilidade"] += 1
                else:
                    await macaco(page)
                    contagem["visitante clicou ao acaso"] += 1
            except Exception:  # noqa: BLE001
                contagem["passo interrompido"] += 1
    finally:
        await ctx.close()


async def agente_admin(browser: Browser, i: int) -> None:
    nome = f"admin{i}"
    ctx, page = await novo(browser, celular=i == 1)
    vigiar(page, nome)
    try:
        await entrar(page, *ADMIN)
        await page.goto("/painel/")
        while time.time() < FIM:
            try:
                rotas = page.locator("[data-rota]")
                n = await rotas.count()
                if n:
                    await rotas.nth(random.randrange(n)).click(timeout=5000)
                    await page.wait_for_timeout(1500)
                    contagem["admin trocou de tela no painel"] += 1
                linhas = page.locator("main tbody tr")
                if await linhas.count() and random.random() < 0.5:
                    await linhas.nth(random.randrange(await linhas.count())).click(timeout=3000)
                    await page.wait_for_timeout(800)
                    await page.keyboard.press("Escape")
                    contagem["admin abriu detalhe"] += 1
                if await page.evaluate("window.__xss || 0"):
                    problema(
                        nome,
                        "XSS EXECUTOU NO PAINEL",
                        page.url,
                        "script de cliente rodou na sessão do admin",
                    )
            except Exception:  # noqa: BLE001
                contagem["passo interrompido"] += 1
            await page.wait_for_timeout(random.randint(500, 1500))
    except Exception as erro:  # noqa: BLE001
        problema(nome, "agente parou", page.url, str(erro).splitlines()[0])
    finally:
        await ctx.close()


async def main_async() -> int:
    import httpx

    slugs = [p["slug"] for p in httpx.get(f"{BASE}/api/products").json()]
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        inicio = time.time()
        await asyncio.gather(
            *(agente_cliente(browser, i, slugs) for i in range(CLIENTES)),
            agente_cliente(browser, 99, slugs, malicioso=True),
            *(agente_visitante(browser, i) for i in range(VISITANTES)),
            *(agente_admin(browser, i) for i in range(2)),
        )
        await browser.close()
    grupos: dict[str, dict] = {}
    for p in problemas:
        chave = f"{p['tipo']}|{p['detalhe'][:100]}"
        grupos.setdefault(chave, {"vezes": 0, **p})["vezes"] += 1
    resumo = {
        "segundos": round(time.time() - inicio),
        "clientes": CLIENTES + 1,
        "visitantes": VISITANTES,
        "admins": 2,
        "acoes": sum(contagem.values()),
        "problemas": len(problemas),
        "grupos": list(grupos.values()),
        "contagem": dict(contagem.most_common()),
    }
    print(json.dumps(resumo, ensure_ascii=False, indent=2))
    RESULTADOS.mkdir(exist_ok=True)
    (RESULTADOS / f"navegador-{os.environ.get('SIM_RODADA', 'atual')}.json").write_text(
        json.dumps(resumo, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 1 if problemas else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
