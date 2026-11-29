// Header, rodapé, mega-menu, gavetas (menu e sacola), busca e toasts.
// Um template só, injetado em toda página — nada de HTML repetido.
import { api, sessao } from "/static/js/api.js";
import { iniciarSessao } from "/static/js/auth.js";
import { carrinho } from "/static/js/carrinho.js";
import {
  alternarContraste, alternarMovimento, aplicarPreferencias, ligarScroll, movimentoReduzido, revelar,
} from "/static/js/movimento.js";
import { ICONES, esc, img, listarFamilias, produtos, reais } from "/static/js/util.js";

// ------------------------------------------------------------------ toasts
export function toast(texto, erro = false) {
  let caixa = document.querySelector(".toasts");
  if (!caixa) {
    caixa = Object.assign(document.createElement("div"), { className: "toasts" });
    caixa.setAttribute("role", "status");
    caixa.setAttribute("aria-live", "polite");
    document.body.append(caixa);
  }
  const t = Object.assign(document.createElement("div"), { className: `toast${erro ? " erro" : ""}`, textContent: texto });
  caixa.append(t);
  setTimeout(() => t.remove(), 4200);
}

// --------------------------------------------------------------- gavetas
let veu = null;
let gavetaAberta = null;
let focoAnterior = null;

function abrirGaveta(el, gatilho) {
  fecharGaveta();
  veu ??= Object.assign(document.createElement("div"), { className: "veu" });
  veu.onclick = fecharGaveta;
  document.body.append(veu, el);
  focoAnterior = gatilho || document.activeElement;
  requestAnimationFrame(() => { veu.classList.add("visivel"); el.classList.add("aberta"); });
  gavetaAberta = el;
  gatilho?.setAttribute("aria-expanded", "true");
  el.querySelector("button, a, input")?.focus();
  document.body.style.overflow = "hidden";
}

function fecharGaveta() {
  if (!gavetaAberta) return;
  const el = gavetaAberta;
  gavetaAberta = null;
  el.classList.remove("aberta");
  veu?.classList.remove("visivel");
  document.body.style.overflow = "";
  document.querySelectorAll('[aria-controls][aria-expanded="true"]').forEach((b) => b.setAttribute("aria-expanded", "false"));
  setTimeout(() => { el.remove(); veu?.remove(); }, movimentoReduzido() ? 0 : 400);
  focoAnterior?.focus?.();
}

addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  fecharGaveta();
  fecharBusca();
  fecharMega();
});

// ----------------------------------------------------------------- sacola
export function abrirSacola(gatilho) {
  const el = document.createElement("aside");
  el.className = "gaveta dir";
  el.id = "gaveta-sacola";
  el.setAttribute("aria-label", "Sacola");
  const itens = carrinho.itens();
  el.innerHTML = `
    <div class="gaveta-topo"><h2 style="font-size:28px">Sacola</h2><button class="fechar" type="button">Fechar</button></div>
    <div class="gaveta-corpo">${itens.length ? itens.map((i) => `
      <div class="mini-item">
        ${img(i.imagem, i.nome, { w: 72, h: 72, sizes: "72px" })}
        <div><a href="/produto.html?slug=${encodeURIComponent(i.slug)}" style="font:500 18px/1.2 var(--serifa)">${esc(i.nome)}</a>
          <small>${esc(i.cor)} · ${esc(i.medida)} · ${i.qtd} un.</small></div>
        <span class="preco">${reais(i.preco * i.qtd)}</span>
      </div>`).join("") : `
      <div class="vazio" style="padding-block:48px"><h2 style="font-size:30px">Sua sacola aguarda a próxima descida.</h2>
      <p>Explore as coleções e escolha o seu equipamento.</p><a class="link-cta" href="/colecao.html">Ver coleções</a></div>`}
    </div>
    ${itens.length ? `<div class="gaveta-pe">
      <div class="linha-total"><span>Subtotal</span><span class="preco">${reais(carrinho.subtotal())}</span></div>
      <a class="btn btn-bloco" href="/checkout.html">Finalizar compra</a>
      <a class="btn btn-sec btn-bloco" href="/carrinho.html">Ver sacola</a></div>` : ""}`;
  el.querySelector(".fechar").onclick = fecharGaveta;
  abrirGaveta(el, gatilho);
}

// ----------------------------------------------------------- menu mobile
async function abrirMenuMobile(gatilho) {
  const el = document.createElement("nav");
  el.className = "gaveta esq";
  el.id = "gaveta-menu";
  el.setAttribute("aria-label", "Menu");
  const fams = await listarFamilias(api).catch(() => []);
  el.innerHTML = `
    <div class="gaveta-topo"><span class="logo" style="font-size:22px">DROP</span><button class="fechar" type="button">Fechar</button></div>
    <div class="gaveta-corpo"><ul class="menu-mobile">
      <li><a href="/colecao.html">Todas as coleções</a></li>
      ${fams.map((f) => `<li><details><summary>${esc(f.name)}</summary><ul>
        <li><a href="/colecao.html?familia=${f.slug}">Ver tudo em ${esc(f.name)}</a></li>
        ${f.modalidades.map((m) => `<li><a href="/colecao.html?familia=${f.slug}&modalidade=${m.slug}">${esc(m.name)}</a></li>`).join("")}
      </ul></details></li>`).join("")}
      <li><a href="/conta/favoritos.html">Favoritos</a></li>
      <li><a href="/conta/">${sessao.logado ? "Minha conta" : "Entrar"}</a></li>
      ${sessao.admin ? '<li><a href="/painel/">Painel</a></li>' : ""}
    </ul></div>`;
  el.querySelector(".fechar").onclick = fecharGaveta;
  abrirGaveta(el, gatilho);
}

// -------------------------------------------------------------- mega-menu
let mega = null;
function fecharMega() {
  if (!mega || mega.hidden) return;
  mega.hidden = true;
  document.querySelector("[data-mega]")?.setAttribute("aria-expanded", "false");
  document.querySelector(".header")?.classList.remove("aberto");
}

async function alternarMega(botao) {
  const abrir = botao.getAttribute("aria-expanded") !== "true";
  if (!abrir) { fecharMega(); return; }
  if (!mega.dataset.pronto) {
    const fams = await listarFamilias(api).catch(() => []);
    const metade = Math.ceil(fams.length / 2);
    const coluna = (lista) => `<div>${lista.map((f) => `
      <h3><a href="/colecao.html?familia=${f.slug}">${esc(f.name)}</a></h3>
      <ul style="margin-bottom:24px">${f.modalidades.map((m) => `<li><a href="/colecao.html?familia=${f.slug}&modalidade=${m.slug}">${esc(m.name)}</a></li>`).join("")}</ul>`).join("")}</div>`;
    const destaque = fams.find((f) => f.slug === "expedicao") || fams[0];
    mega.innerHTML = `<div class="conteiner">${coluna(fams.slice(0, metade))}${coluna(fams.slice(metade))}
      <figure><a href="/colecao.html?familia=${destaque?.slug || ""}">${img(destaque?.banner_url, destaque?.name || "", { w: 1200, h: 514, sizes: "33vw" })}</a>
      <figcaption><span class="eyebrow" style="margin:0">Em destaque</span><br>${esc(destaque?.name || "")} — ${esc(destaque?.tagline || "")}</figcaption></figure></div>`;
    mega.dataset.pronto = "1";
  }
  mega.hidden = false;
  botao.setAttribute("aria-expanded", "true");
  document.querySelector(".header").classList.add("aberto");
}

// ------------------------------------------------------------------ busca
let busca = null;
function fecharBusca() {
  if (!busca?.classList.contains("aberta")) return;
  busca.classList.remove("aberta");
  document.querySelector("[data-abrir-busca]")?.setAttribute("aria-expanded", "false");
  document.querySelector("[data-abrir-busca]")?.focus();
}

function abrirBusca(gatilho) {
  if (!busca) {
    busca = document.createElement("div");
    busca.className = "busca";
    busca.id = "painel-busca";
    busca.setAttribute("role", "search");
    busca.innerHTML = `<div class="conteiner">
      <form action="/colecao.html"><label class="so-leitor" for="campo-busca">Buscar</label>
        <input id="campo-busca" name="busca" autocomplete="off" placeholder="O que você procura?" aria-controls="sugestoes">
        <button class="fechar" type="button">Fechar</button></form>
      <div class="sugestoes" id="sugestoes" aria-live="polite"></div></div>`;
    document.body.append(busca);
    busca.querySelector(".fechar").onclick = fecharBusca;
    const campo = busca.querySelector("input");
    const caixa = busca.querySelector("#sugestoes");
    const sem = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
    campo.addEventListener("input", async () => {
      const q = sem(campo.value.trim());
      if (q.length < 2) { caixa.innerHTML = ""; return; }
      const lista = await produtos(api).catch(() => []);
      const achados = lista.filter((p) => sem(`${p.name} ${p.material} ${p.family?.name || ""} ${p.modality?.name || ""}`).includes(q)).slice(0, 6);
      caixa.innerHTML = achados.length
        ? achados.map((p) => `<a href="/produto.html?slug=${p.slug}"><span>${esc(p.name)} <small class="texto-2">— ${esc(p.material)}</small></span><span class="preco">${reais(p.price_from)}</span></a>`).join("")
        : `<p class="texto-2">Nada encontrado para “${esc(campo.value)}”.</p>`;
    });
  }
  busca.classList.add("aberta");
  gatilho?.setAttribute("aria-expanded", "true");
  setTimeout(() => busca.querySelector("input").focus(), 50);
}

// ----------------------------------------------------------------- header
function header() {
  const n = carrinho.quantidade();
  return `
  <header class="header" id="topo">
    <div class="conteiner">
      <div class="header-esq">
        <button class="icone-btn so-mobile" type="button" data-abrir-menu aria-controls="gaveta-menu" aria-expanded="false" aria-label="Abrir menu">${ICONES.menu}</button>
        <nav class="nav-principal so-desktop" aria-label="Principal">
          <button type="button" data-mega aria-expanded="false" aria-controls="mega-menu">Coleções</button>
          <a href="/colecao.html?familia=expedicao">Expedição</a>
          <a href="/colecao.html?limitada=1">Edição limitada</a>
        </nav>
      </div>
      <a class="logo" href="/" aria-label="DROP — página inicial">DROP</a>
      <div class="header-dir">
        <button class="icone-btn" type="button" data-abrir-busca aria-controls="painel-busca" aria-expanded="false" aria-label="Buscar">${ICONES.busca}</button>
        <a class="icone-btn so-desktop" href="/conta/favoritos.html" aria-label="Favoritos">${ICONES.coracao.replace("<svg", '<svg fill="none" stroke="currentColor" stroke-width="1.4"')}</a>
        <a class="icone-btn" href="/conta/" aria-label="${sessao.logado ? `Minha conta (${esc(sessao.usuario.nome)})` : "Entrar"}">${ICONES.conta}</a>
        <button class="icone-btn" type="button" data-abrir-sacola aria-controls="gaveta-sacola" aria-expanded="false" aria-label="Sacola, ${n} ${n === 1 ? "item" : "itens"}">${ICONES.sacola}<span class="contador" ${n ? "" : "hidden"}>${n}</span></button>
      </div>
    </div>
    <div class="mega" id="mega-menu" hidden></div>
  </header>`;
}

/** Nome, CNPJ, endereço e SAC no rodapé (Decreto 7.962/2013, art. 2º). */
async function preencherEmpresa() {
  const cfg = await fetch("/api/config").then((r) => r.json()).catch(() => null);
  const e = cfg?.empresa;
  if (!e) return;
  const linha = document.querySelector("[data-empresa]");
  if (linha) linha.textContent = `${e.nome} · CNPJ ${e.cnpj} · ${e.endereco}`;
  const sac = document.querySelector("[data-sac]");
  if (sac) sac.innerHTML = `<a href="mailto:${esc(e.sac)}">Atendimento: ${esc(e.sac)}</a>`;
}

function rodape() {
  return `
  <footer class="rodape">
    <div class="conteiner">
      <div class="rodape-grade">
        <div><span class="logo">DROP</span>
          <p class="texto-2" style="max-width:34ch">Equipamento de alta performance para esportes radicais e de luxo. Desde a primeira descida.</p></div>
        <div><h3>Coleções</h3><ul>
          <li><a href="/colecao.html?familia=neve">Neve</a></li><li><a href="/colecao.html?familia=mar">Mar</a></li>
          <li><a href="/colecao.html?familia=ar">Ar</a></li><li><a href="/colecao.html?familia=expedicao">Expedição de Luxo</a></li></ul></div>
        <div><h3>Serviço DROP</h3><ul>
          <li><a href="/#servico">Ajuste sob medida</a></li><li><a href="/#servico">Garantia de 2 anos</a></li>
          <li><a href="/#servico">Entrega com seguro</a></li></ul></div>
        <div><h3>Sua conta</h3><ul>
          <li><a href="/conta/">Minha conta</a></li><li><a href="/conta/pedidos.html">Meus pedidos</a></li>
          <li><a href="/conta/enderecos.html">Meus endereços</a></li><li><a href="/conta/favoritos.html">Favoritos</a></li>
          <li><a href="/conta/clube.html">DROP Clube</a></li></ul></div>
        <div><h3>Ajuda</h3><ul>
          <li><a href="/trocas.html">Trocas e desistência</a></li>
          <li><a href="/privacidade.html">Privacidade e seus dados</a></li>
          <li data-sac></li></ul></div>
      </div>
      <p class="texto-2" data-empresa style="font-size:13px;margin-top:24px"></p>
      <div class="rodape-base">
        <span>© ${new Date().getFullYear()} DROP. Projeto acadêmico — pagamentos simulados.</span>
        <div class="preferencias" aria-label="Preferências de acessibilidade">
          <button type="button" data-pref="movimento" aria-pressed="${movimentoReduzido()}">Reduzir movimento</button>
          <button type="button" data-pref="contraste" aria-pressed="${document.documentElement.classList.contains("alto-contraste")}">Aumentar contraste</button>
        </div>
      </div>
    </div>
  </footer>`;
}

function desenharHeader() {
  const alvo = document.querySelector("[data-header]");
  if (!alvo) return;
  alvo.outerHTML = header();
  const h = document.querySelector(".header");
  h.setAttribute("data-header", "");
  mega = h.querySelector(".mega");
  h.querySelector("[data-abrir-menu]").onclick = (e) => abrirMenuMobile(e.currentTarget);
  h.querySelector("[data-abrir-sacola]").onclick = (e) => abrirSacola(e.currentTarget);
  h.querySelector("[data-abrir-busca]").onclick = (e) => abrirBusca(e.currentTarget);
  h.querySelector("[data-mega]").onclick = (e) => alternarMega(e.currentTarget);
  document.addEventListener("click", (e) => { if (!e.target.closest(".header")) fecharMega(); });

  if (document.body.classList.contains("tem-hero")) {
    const solido = () => h.classList.toggle("solido", scrollY > 40);
    addEventListener("scroll", solido, { passive: true });
    solido();
  }
}

function atualizarContador() {
  const n = carrinho.quantidade();
  const c = document.querySelector(".header .contador");
  if (!c) return;
  c.textContent = n;
  c.hidden = !n;
  c.parentElement.setAttribute("aria-label", `Sacola, ${n} ${n === 1 ? "item" : "itens"}`);
}

/**
 * Monta a página: preferências, sessão, header, rodapé e movimento.
 * Toda página chama isto primeiro.
 */
export async function iniciarPagina() {
  aplicarPreferencias();
  await iniciarSessao();
  desenharHeader();
  const r = document.querySelector("[data-rodape]");
  if (r) {
    r.outerHTML = rodape();
    preencherEmpresa();
    document.querySelectorAll("[data-pref]").forEach((b) => {
      b.onclick = () => b.setAttribute("aria-pressed", String(b.dataset.pref === "movimento" ? alternarMovimento() : alternarContraste()));
    });
  }
  carrinho.aoMudar(atualizarContador);
  sessao.aoMudar(() => { const velho = document.querySelector(".header"); if (velho) { velho.outerHTML = '<div data-header></div>'; desenharHeader(); } });
  revelar();
  ligarScroll();
}

export { revelar };
