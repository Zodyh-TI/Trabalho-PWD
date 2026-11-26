import { api } from "/static/js/api.js";
import { montarConta } from "/static/js/conta.js";
import { dataCurta, esc, pill, reais } from "/static/js/util.js";

const { usuario, alvo } = await montarConta();
document.getElementById("ola").textContent = `Olá, ${usuario.nome.split(" ")[0]}.`;

const [pedidos, enderecos, favoritos, clube] = await Promise.all([
  api("/api/auth/me/orders").catch(() => []),
  api("/api/me/addresses").catch(() => []),
  api("/api/me/favorites").catch(() => []),
  api("/api/me/clube").catch(() => null),
]);
const ultimo = pedidos[0];

alvo.innerHTML = `
  <p class="texto-2" style="margin-bottom:32px">${esc(usuario.email)} · cliente desde ${dataCurta(usuario.criado_em)}</p>
  ${clube ? `<a class="atalho verde" href="/conta/clube.html" style="display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:16px;border-color:transparent;background:var(--verde-alpino)">
    <span><span class="eyebrow" style="color:var(--latao-claro)">DROP Clube · nível</span><h3 style="font-size:36px">${esc(clube.nivel.nome)}</h3>
    <p>${clube.proximo ? `Faltam ${clube.faltam.toLocaleString("pt-BR")} pontos para ${esc(clube.proximo.nome)}` : "Topo alcançado"}</p></span>
    <span style="font:300 48px/1 var(--serifa);color:var(--latao-claro)">${clube.pontos.toLocaleString("pt-BR")} <small style="font:600 11px var(--sans);letter-spacing:.18em">PONTOS</small></span></a>` : ""}
  <div class="atalhos">
    <a class="atalho" href="/conta/pedidos.html"><span class="eyebrow">Pedidos</span><h3>${pedidos.length}</h3><p>${ultimo ? `Último: ${esc(ultimo.number)}` : "Nenhum pedido ainda."}</p></a>
    <a class="atalho" href="/conta/enderecos.html"><span class="eyebrow">Endereços</span><h3>${enderecos.length}</h3><p>Com CEP preenchido automaticamente.</p></a>
    <a class="atalho" href="/conta/favoritos.html"><span class="eyebrow">Favoritos</span><h3>${favoritos.length}</h3><p>As peças que você guardou.</p></a>
  </div>
  ${ultimo ? `<hr class="fio" style="margin-block:48px 32px"><span class="eyebrow">Pedido mais recente</span>
    <p style="display:flex;gap:16px;align-items:center;flex-wrap:wrap"><a href="/pedido.html?n=${encodeURIComponent(ultimo.number)}" style="font:500 26px/1.2 var(--serifa)">${esc(ultimo.number)}</a>
    ${pill(ultimo.status)} <span class="preco">${reais(ultimo.total)}</span> <span class="texto-2">${dataCurta(ultimo.created_at)}</span></p>
    <a class="link-cta" href="/pedido.html?n=${encodeURIComponent(ultimo.number)}">Acompanhar</a>` : ""}`;
