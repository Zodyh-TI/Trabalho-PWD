import { api, sessao } from "/static/js/api.js";
import { montarConta } from "/static/js/conta.js";
import { toast } from "/static/js/ui.js";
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
    <a class="link-cta" href="/pedido.html?n=${encodeURIComponent(ultimo.number)}">Acompanhar</a>` : ""}
  <hr class="fio" style="margin-block:48px 32px">
  <section aria-labelledby="titulo-dados">
    <span class="eyebrow">Privacidade</span><h2 id="titulo-dados" style="font-size:32px">Seus dados</h2>
    <p class="texto-2" style="max-width:60ch">Baixe tudo o que a DROP guarda sobre você ou exclua a sua conta (LGPD, art. 18). <a href="/privacidade.html" style="text-decoration:underline">Como tratamos os seus dados</a>.</p>
    <div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:16px">
      <button class="btn btn-sec" type="button" id="baixar-dados">Baixar meus dados</button>
      <button class="btn btn-sec" type="button" id="abrir-exclusao">Excluir minha conta</button>
    </div>
    <form id="form-exclusao" class="oculto" style="margin-top:24px;max-width:420px" novalidate>
      <p class="aviso erro">A exclusão apaga endereços e favoritos, cancela pedidos aguardando pagamento e encerra todas as sessões. Pedidos pagos continuam guardados por obrigação fiscal. Não dá para desfazer.</p>
      <div class="campo"><label for="senha-exclusao">Confirme com a sua senha</label><input id="senha-exclusao" type="password" autocomplete="current-password" required></div>
      <button class="btn" type="submit" id="confirmar-exclusao">Excluir minha conta definitivamente</button>
    </form>
  </section>`;

document.getElementById("baixar-dados").addEventListener("click", async (e) => {
  e.target.disabled = true;
  try {
    const dados = await api("/api/me/dados");
    const url = URL.createObjectURL(new Blob([JSON.stringify(dados, null, 2)], { type: "application/json" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: "meus-dados-drop.json" });
    a.click();
    URL.revokeObjectURL(url);
    toast("Arquivo com os seus dados baixado.");
  } catch (erro) { toast(erro.message, true); } finally { e.target.disabled = false; }
});

document.getElementById("abrir-exclusao").addEventListener("click", () => {
  const f = document.getElementById("form-exclusao");
  f.classList.toggle("oculto");
  if (!f.classList.contains("oculto")) document.getElementById("senha-exclusao").focus();
});

document.getElementById("form-exclusao").addEventListener("submit", async (e) => {
  e.preventDefault();
  const senha = document.getElementById("senha-exclusao").value;
  if (!senha) { toast("Digite a sua senha para confirmar.", true); return; }
  const botao = document.getElementById("confirmar-exclusao");
  botao.disabled = true;
  try {
    await api("/api/me/conta", { metodo: "DELETE", corpo: { senha }, redirecionar: false });
    await sessao.sair();
    location.href = "/?conta=excluida";
  } catch (erro) {
    toast(erro.status === 401 ? "Senha incorreta." : erro.message, true);
    botao.disabled = false;
  }
});
