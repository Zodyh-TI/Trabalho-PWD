import { api } from "/static/js/api.js";
import { ligarFavoritos } from "/static/js/favoritos.js";
import { movimentoReduzido, tituloPorPalavras } from "/static/js/movimento.js";
import { iniciarPagina, revelar } from "/static/js/ui.js";
import { ICONES, cartaoProduto, esc, esqueletoCartoes, img, listarFamilias, produtos, reais } from "/static/js/util.js";

await iniciarPagina();
tituloPorPalavras(document.getElementById("hero-titulo"));

// Vídeo do hero: só no desktop e sem "reduzir movimento". No celular fica o
// pôster — economiza dados e bateria, e o Lighthouse agradece.
const midia = document.getElementById("hero-midia");
if (!movimentoReduzido() && matchMedia("(min-width: 768px)").matches) {
  const v = document.createElement("video");
  Object.assign(v, { muted: true, loop: true, autoplay: true, playsInline: true, preload: "metadata" });
  v.setAttribute("aria-hidden", "true");
  v.poster = "/static/img/marca/hero-snowboard-poster.webp";
  v.src = "/static/media/hero-snowboard.mp4";
  v.addEventListener("canplay", () => midia.querySelector("img")?.remove(), { once: true });
  midia.append(v);
}

// Serviço DROP
document.getElementById("servicos").innerHTML = [
  [ICONES.ajuste, "Ajuste sob medida", "Prancha, sela ou macacão: nossos técnicos ajustam o equipamento ao seu corpo e ao seu estilo."],
  [ICONES.garantia, "Garantia de 2 anos", "Cobertura total contra defeitos de fabricação, com reparo no ateliê ou troca."],
  [ICONES.entrega, "Entrega com seguro", "Transporte rastreado de Zurique até a sua porta, segurado pelo valor integral."],
].map(([icone, t, d]) => `<div class="revelar">${icone}<h3>${t}</h3><p>${d}</p></div>`).join("");

// Famílias
const gFam = document.getElementById("familias");
gFam.innerHTML = Array.from({ length: 6 }, () => '<div class="esqueleto" style="aspect-ratio:1"></div>').join("");
const gNov = document.getElementById("novidades");
gNov.innerHTML = esqueletoCartoes(4);

try {
  const [fams, lista] = await Promise.all([listarFamilias(api), produtos(api)]);
  gFam.innerHTML = fams.map((f) => `
    <a class="tile revelar" href="/colecao.html?familia=${f.slug}">
      ${img(f.image_url, `${f.name}: ${f.tagline}`, { sizes: "(min-width:1024px) 33vw, 50vw" })}
      <span>${esc(f.name)}</span>
    </a>`).join("");

  const novidades = [...lista].sort((a, b) => new Date(b.created_at) - new Date(a.created_at)).slice(0, 4);
  gNov.innerHTML = novidades.map((p) => cartaoProduto(p)).join("");
  await ligarFavoritos(gNov);

  const destaque = lista.find((p) => p.limited_edition && p.in_stock) || lista[0];
  if (destaque) {
    const detalhe = await api(`/api/products/${encodeURIComponent(destaque.slug)}`);
    const foto = detalhe.images.find((i) => i.kind === "action") || detalhe.images[0];
    document.getElementById("edicao").innerHTML = `
      <div class="destaque-foto revelar">${img(foto?.url, foto?.alt || destaque.name, { sizes: "(min-width:1024px) 55vw, 100vw", extra: "data-parallax" })}</div>
      <div class="revelar">
        <span class="eyebrow">Edição limitada · ${esc(detalhe.family?.name || "")}</span>
        <h2 id="t-edicao">${esc(detalhe.name)}</h2>
        <p style="max-width:46ch">${esc(detalhe.description.split("\n\n")[0])}</p>
        <span class="preco">${reais(detalhe.price_from)}</span>
        <a class="btn" href="/produto.html?slug=${encodeURIComponent(destaque.slug)}">Configurar</a>
      </div>`;
  }
} catch (erro) {
  gNov.innerHTML = `<p class="aviso erro">${esc(erro.message)}</p>`;
}
revelar();
