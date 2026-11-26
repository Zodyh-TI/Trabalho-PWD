import { api } from "/static/js/api.js";
import { parar } from "/static/js/auth.js";
import { carrinho } from "/static/js/carrinho.js";
import { ligarFavoritos } from "/static/js/favoritos.js";
import { abrirSacola, iniciarPagina, revelar, toast } from "/static/js/ui.js";
import { ICONES, cartaoProduto, corAmostra, esc, img, param, produtos, reais } from "/static/js/util.js";

await iniciarPagina();

const $ = (id) => document.getElementById(id);
const slug = param("slug");
const raiz = $("produto");

let p;
try {
  if (!slug) throw new Error("Produto não informado.");
  p = await api(`/api/products/${encodeURIComponent(slug)}`);
} catch (erro) {
  raiz.innerHTML = `<div class="vazio" style="grid-column:1/-1"><span class="eyebrow">Produto</span>
    <h2>Esta peça não está mais na vitrine.</h2><p>${esc(erro.message)}</p><a class="btn" href="/colecao.html">Ver coleções</a></div>`;
  await parar();
}

document.title = `${p.name} — DROP`;
document.querySelector('meta[name="description"]')?.setAttribute("content", `${p.name}: ${p.material}.`);
$("migalhas").innerHTML = `<a href="/">Início</a> / ${p.family ? `<a href="/colecao.html?familia=${p.family.slug}">${esc(p.family.name)}</a> / ` : ""}<span aria-current="page">${esc(p.name)}</span>`;

const cores = [...new Set(p.variants.map((v) => v.color))];
const medidas = [...new Set(p.variants.map((v) => v.size))];
const primeira = p.variants.find((v) => v.in_stock) || p.variants[0];
let cor = primeira?.color;
let medida = primeira?.size;
let fotoAtual = 0;

const variante = () => p.variants.find((v) => v.color === cor && v.size === medida);
const paragrafos = p.description.split(/\n\n+/).map((t) => `<p>${esc(t)}</p>`).join("");
const ROTULOS = { flat: "Estúdio", action: "Em uso", detail: "Detalhe" };

raiz.innerHTML = `
  <div class="produto-galeria">
    <button class="galeria-principal" type="button" id="principal" aria-label="Ampliar foto">${img(p.images[0]?.url, p.images[0]?.alt || p.name, { eager: true, sizes: "(min-width:1024px) 55vw, 100vw" })}</button>
    <div class="miniaturas" role="group" aria-label="Fotos do produto">
      ${p.images.map((f, i) => `<button type="button" data-foto="${i}" aria-current="${i === 0}" aria-label="Foto ${i + 1}: ${ROTULOS[f.kind] || ""}">${img(f.url, "", { sizes: "15vw" })}</button>`).join("")}
    </div>
  </div>
  <div class="produto-info">
    <span class="eyebrow">${esc(p.family?.name || "")}${p.modality ? ` · ${esc(p.modality.name)}` : ""}${p.limited_edition ? ' · <span style="color:var(--alerta)">Edição limitada</span>' : ""}</span>
    <h1>${esc(p.name)}</h1>
    <p class="linha">${esc(p.material)}</p>
    <div class="preco preco-grande" id="preco">${reais(p.price_from)}</div>
    <p class="texto-2" style="font-size:14px;margin-top:4px">Pix ou cartão · frete grátis acima de R$ 899</p>
    <div class="config">
      ${cores.length > 1 || cores[0] !== "Único" ? `<fieldset><legend>Acabamento <b id="cor-nome">${esc(cor)}</b></legend>
        <div class="swatches" role="radiogroup" aria-label="Acabamento">${cores.map((c) => `
          <button type="button" class="swatch" role="radio" data-cor="${esc(c)}" aria-checked="${c === cor}" aria-label="${esc(c)}"><i style="background:${corAmostra(c)}"></i></button>`).join("")}</div></fieldset>` : ""}
      ${medidas.length > 1 || medidas[0] !== "Único" ? `<fieldset><legend>Medida <b id="medida-nome">${esc(medida)}</b></legend>
        <div class="medidas" role="radiogroup" aria-label="Medida" id="medidas"></div></fieldset>` : ""}
      <p class="estoque" id="estoque" aria-live="polite"></p>
      <div class="acoes-produto">
        <button class="btn" type="button" id="adicionar">Adicionar à sacola</button>
        <button class="btn btn-sec coracao" type="button" data-favorito="${esc(p.slug)}" aria-pressed="false" aria-label="Favoritar ${esc(p.name)}" style="padding:0 18px">${ICONES.coracao.replace("<svg", '<svg width="20" height="20"')}</button>
      </div>
    </div>
    <div class="descricao">${paragrafos}</div>
    <div class="acordeao" id="acordeao">
      ${[["Especificações", `<table class="specs"><tbody>${p.specs.map(([k, v]) => `<tr><th scope="row">${esc(k)}</th><td>${esc(v)}</td></tr>`).join("")}</tbody></table>`],
        ["Materiais", `<p>${esc(p.material)}. ${p.images.find((i) => i.kind === "detail")?.alt ? esc(p.images.find((i) => i.kind === "detail").alt) + "." : ""}</p><p>Cada peça passa por inspeção individual no ateliê antes do envio.</p>`],
        ["Entrega e devolução", "<p>Envio segurado a partir de Zurique, com rastreio em tempo real. Frete grátis acima de R$ 899.</p><p>Você tem 30 dias para devolver ou trocar, com a peça sem uso e na embalagem original.</p>"],
      ].map(([t, c], i) => `<div><h3 style="font:inherit;margin:0"><button type="button" aria-expanded="false" aria-controls="ac-${i}" id="ac-b-${i}">${t}</button></h3>
        <div class="painel-acordeao" id="ac-${i}" role="region" aria-labelledby="ac-b-${i}" hidden>${c}</div></div>`).join("")}
    </div>
  </div>`;

function mostrarFoto(i) {
  fotoAtual = i;
  const f = p.images[i];
  $("principal").innerHTML = img(f.url, f.alt || p.name, { eager: true, sizes: "(min-width:1024px) 55vw, 100vw" });
  raiz.querySelectorAll("[data-foto]").forEach((b) => b.setAttribute("aria-current", String(Number(b.dataset.foto) === i)));
}

function atualizar() {
  const m = $("medidas");
  if (m) {
    m.innerHTML = medidas.map((s) => {
      const v = p.variants.find((x) => x.color === cor && x.size === s);
      const ok = v?.in_stock;
      return `<button type="button" class="medida ${ok ? "" : "indisponivel"}" role="radio" data-medida="${esc(s)}" aria-checked="${s === medida}" aria-label="${esc(s)}${ok ? "" : " (esgotado)"}">${esc(s)}</button>`;
    }).join("");
    $("medida-nome").textContent = medida;
  }
  if ($("cor-nome")) $("cor-nome").textContent = cor;
  raiz.querySelectorAll("[data-cor]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.cor === cor)));

  const v = variante();
  const est = $("estoque");
  const botao = $("adicionar");
  $("preco").textContent = reais(v ? v.price : p.price_from);
  if (!v || !v.in_stock) {
    est.className = "estoque"; est.textContent = "Esgotado nesta combinação.";
    botao.disabled = true;
  } else if (v.available <= 2) {
    est.className = "estoque pouco"; est.textContent = v.available === 1 ? "Última peça." : `Últimas ${v.available} peças.`;
    botao.disabled = false;
  } else {
    est.className = "estoque ok"; est.textContent = "Em estoque · envio em até 2 dias úteis.";
    botao.disabled = false;
  }
}

raiz.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.cor) { cor = b.dataset.cor; mostrarFoto(0); atualizar(); }
  else if (b.dataset.medida) { medida = b.dataset.medida; atualizar(); }
  else if (b.dataset.foto) mostrarFoto(Number(b.dataset.foto));
  else if (b.id === "principal") {
    const f = p.images[fotoAtual];
    $("zoom-img").src = f.url; $("zoom-img").alt = f.alt || p.name;
    $("zoom").showModal();
  } else if (b.id === "adicionar") {
    const v = variante();
    if (!v?.in_stock) return;
    const ja = carrinho.itens().find((i) => i.sku === v.sku)?.qtd || 0;
    if (ja >= v.available) { toast(`Só temos ${v.available} ${v.available === 1 ? "peça" : "peças"} nesta combinação.`, true); return; }
    carrinho.adicionar({ sku: v.sku, slug: p.slug, nome: p.name, cor: v.color, medida: v.size, preco: Number(v.price), imagem: p.images[0]?.url });
    toast(`${p.name} foi para a sacola.`);
    abrirSacola(b);
  } else if (b.getAttribute("aria-controls")?.startsWith("ac-")) {
    const aberto = b.getAttribute("aria-expanded") === "true";
    b.setAttribute("aria-expanded", String(!aberto));
    $(b.getAttribute("aria-controls")).hidden = aberto;
  }
});
$("fechar-zoom").onclick = () => $("zoom").close();
$("zoom").addEventListener("click", (e) => { if (e.target === $("zoom")) $("zoom").close(); });

atualizar();
await ligarFavoritos(raiz);

// Combina com: 3 peças da mesma família, depois de outras.
const todos = await produtos(api).catch(() => []);
const outros = todos.filter((x) => x.slug !== p.slug && x.in_stock);
const combina = [...outros.filter((x) => x.family?.slug === p.family?.slug), ...outros.filter((x) => x.family?.slug !== p.family?.slug)].slice(0, 3);
if (combina.length) {
  $("combina").innerHTML = combina.map((x) => cartaoProduto(x)).join("");
  $("combina-secao").classList.remove("oculto");
  await ligarFavoritos($("combina"));
  revelar($("combina"));
}
