// Moldura das páginas de "Minha conta": exige login e desenha o menu lateral.
import { sessao } from "/static/js/api.js";
import { exigirLogin, parar } from "/static/js/auth.js";
import { iniciarPagina } from "/static/js/ui.js";

const ITENS = [
  ["/conta/", "Visão geral"],
  ["/conta/pedidos.html", "Meus pedidos"],
  ["/conta/enderecos.html", "Meus endereços"],
  ["/conta/favoritos.html", "Favoritos"],
  ["/conta/clube.html", "DROP Clube"],
];

export async function montarConta() {
  await iniciarPagina();
  const usuario = await exigirLogin();
  if (!usuario) await parar();
  const menu = document.querySelector("[data-menu-conta]");
  const aqui = location.pathname.replace(/index\.html$/, "");
  menu.innerHTML = `<div class="menu-conta">
    ${ITENS.map(([href, t]) => `<a href="${href}" ${href === aqui ? 'aria-current="page"' : ""}>${t}</a>`).join("")}
    ${sessao.admin ? '<a href="/painel/">Painel administrativo</a>' : ""}
    <button class="btn btn-sec" type="button" id="sair">Sair</button></div>`;
  document.getElementById("sair").onclick = async () => { await sessao.sair(); location.href = "/"; };
  return { usuario, alvo: document.getElementById("conteudo-conta") };
}
