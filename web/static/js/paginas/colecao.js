import { api } from "/static/js/api.js";
import { ligarFavoritos } from "/static/js/favoritos.js";
import { iniciarPagina, revelar } from "/static/js/ui.js";
import { cartaoProduto, esc, esqueletoCartoes, listarFamilias, param, produtos } from "/static/js/util.js";

await iniciarPagina();
document.body.classList.add("tem-banner");

const $ = (id) => document.getElementById(id);
const grade = $("grade");
grade.innerHTML = esqueletoCartoes(8);

const sem = (s) => String(s || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
let fams = [];
let lista = [];

function lerFiltros() {
  return {
    familia: $("f-familia").value,
    modalidade: $("f-modalidade").value,
    preco: $("f-preco").value,
    ordem: $("f-ordem").value,
    limitada: $("f-limitada").checked,
    busca: param("busca") || "",
  };
}

function opcoesModalidade(familiaSlug, atual) {
  const mods = familiaSlug
    ? fams.find((f) => f.slug === familiaSlug)?.modalidades || []
    : fams.flatMap((f) => f.modalidades);
  $("f-modalidade").innerHTML = '<option value="">Todas</option>' +
    mods.map((m) => `<option value="${m.slug}" ${m.slug === atual ? "selected" : ""}>${esc(m.name)}</option>`).join("");
}

function banner(f, busca) {
  const fam = fams.find((x) => x.slug === f);
  const b = $("banner");
  b.querySelector("img")?.remove();
  if (fam?.banner_url) {
    const el = new Image();
    Object.assign(el, { src: fam.banner_url, alt: "", width: 2100, height: 900 });
    if (fam.banner_url.endsWith(".webp")) { el.srcset = `${fam.banner_url.replace(".webp", "-600.webp")} 600w, ${fam.banner_url} 1200w`; el.sizes = "100vw"; }
    b.prepend(el);
  }
  $("t-colecao").textContent = busca ? `Busca: “${busca}”` : fam ? fam.name : "Todas as coleções";
  $("sub-colecao").textContent = busca ? "" : fam ? fam.summary : "Equipamento de alta performance para cada terreno.";
  document.title = `${fam ? fam.name : "Coleções"} — DROP`;
}

async function desenhar() {
  const f = lerFiltros();
  const url = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) if (v && v !== false) url.set(k, v === true ? "1" : v);
  history.replaceState(null, "", url.toString() ? `?${url}` : location.pathname);
  banner(f.familia, f.busca);

  let itens = lista.filter((p) =>
    (!f.familia || p.family?.slug === f.familia) &&
    (!f.modalidade || p.modality?.slug === f.modalidade) &&
    (!f.limitada || p.limited_edition) &&
    (!f.busca || sem(`${p.name} ${p.material} ${p.family?.name} ${p.modality?.name}`).includes(sem(f.busca))));
  if (f.preco) {
    const [min, max] = f.preco.split("-").map((x) => (x ? Number(x) : null));
    itens = itens.filter((p) => Number(p.price_from) >= (min ?? 0) && (max === null || Number(p.price_from) <= max));
  }
  if (f.ordem === "menor") itens.sort((a, b) => a.price_from - b.price_from);
  if (f.ordem === "maior") itens.sort((a, b) => b.price_from - a.price_from);
  if (f.ordem === "novidades") itens.sort((a, b) => new Date(b.created_at) - new Date(a.created_at));

  $("total").textContent = `${itens.length} ${itens.length === 1 ? "peça" : "peças"}`;
  grade.innerHTML = itens.length ? itens.map((p) => cartaoProduto(p)).join("") : `
    <div class="vazio" style="grid-column:1/-1"><h2>Nenhuma peça com esses filtros.</h2>
    <p>Tente outra modalidade ou faixa de preço.</p><a class="btn btn-sec" href="/colecao.html">Limpar filtros</a></div>`;
  await ligarFavoritos(grade);
  revelar(grade);
}

try {
  [fams, lista] = await Promise.all([listarFamilias(api), produtos(api)]);
  $("f-familia").innerHTML += fams.map((f) => `<option value="${f.slug}">${esc(f.name)}</option>`).join("");
  $("f-familia").value = param("familia") || "";
  opcoesModalidade($("f-familia").value, param("modalidade"));
  $("f-preco").value = param("preco") || "";
  $("f-ordem").value = param("ordem") || "";
  $("f-limitada").checked = param("limitada") === "1";
  $("f-familia").addEventListener("change", () => { opcoesModalidade($("f-familia").value, ""); desenhar(); });
  $("filtros").addEventListener("change", (e) => { if (e.target.id !== "f-familia") desenhar(); });
  $("filtros").addEventListener("submit", (e) => e.preventDefault());
  await desenhar();
} catch (erro) {
  grade.innerHTML = `<p class="aviso erro" style="grid-column:1/-1">${esc(erro.message)}</p>`;
}
