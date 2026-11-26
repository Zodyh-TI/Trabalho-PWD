// Utilidades sem estado: dinheiro, escape, imagens responsivas, cartão de produto.

const BRL = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
export const reais = (v) => BRL.format(Number(v));
export const FRETE_GRATIS = 899;

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

export const param = (nome) => new URLSearchParams(location.search).get(nome);

export const dataCurta = (iso) => new Date(iso).toLocaleDateString("pt-BR", { day: "2-digit", month: "short", year: "numeric" });
export const dataHora = (iso) => new Date(iso).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });

/** Cores das variantes → amostra visual do configurador. */
const CORES = {
  "carbono": "#1E1E1E", "grafite": "#3A3A3A", "carvão": "#111111", "preto": "#0D0D0D",
  "marfim": "#EFE9DC", "verde alpino": "#0F3B2E", "latão": "#B08D57", "caramelo": "#A86B3C",
  "havana": "#5A3A22", "areia": "#D8C7A3", "titânio": "#A7A9A6", "titânio escovado": "#B3B5B1",
  "aço cromado": "#C9CCCE", "aço e couro": "linear-gradient(135deg,#C9CCCE 50%,#7A5230 50%)",
  "marfim e ouro": "linear-gradient(135deg,#EFE9DC 55%,#C8A24F 55%)",
  "marfim e latão": "linear-gradient(135deg,#EFE9DC 55%,#B08D57 55%)",
  "lente âmbar": "#C98A2E", "lente espelhada": "linear-gradient(135deg,#9FB4C6,#E3E8EC)",
};
export const corAmostra = (nome) => CORES[String(nome).toLowerCase()] || "#CCC";

export const STATUS = {
  pending: "Aguardando pagamento", paid: "Pago", shipped: "Enviado",
  delivered: "Entregue", expired: "Expirado", canceled: "Cancelado",
};
export const pill = (s) => `<span class="pill ${esc(s)}">${esc(STATUS[s] || s)}</span>`;

/**
 * <img> responsivo. Foto real (.webp) ganha srcset 600w/1200w; o placeholder
 * (.svg) é vetorial e não precisa. width/height evitam salto de layout.
 */
export function img(url, alt, { classe = "", sizes = "(min-width:1024px) 25vw, 50vw", w = 1200, h = 1200, eager = false, extra = "" } = {}) {
  if (!url) return "";
  const srcset = url.endsWith(".webp") ? ` srcset="${esc(url.replace(/\.webp$/, "-600.webp"))} 600w, ${esc(url)} 1200w" sizes="${sizes}"` : "";
  return `<img class="${classe}" src="${esc(url)}"${srcset} alt="${esc(alt)}" width="${w}" height="${h}" ${eager ? 'fetchpriority="high"' : 'loading="lazy"'} decoding="async" ${extra}>`;
}

export const ICONES = {
  busca: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
  coracao: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.5s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7.6a4.3 4.3 0 0 1 7.5 2.7c0 5.6-7.5 10.2-7.5 10.2Z"/></svg>',
  conta: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4"><circle cx="12" cy="8.5" r="3.8"/><path d="M4.5 20.5c1.2-3.8 4-5.6 7.5-5.6s6.3 1.8 7.5 5.6"/></svg>',
  sacola: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4"><path d="M5 8h14l-1 12.5H6L5 8Z"/><path d="M9 8V6.5a3 3 0 0 1 6 0V8"/></svg>',
  menu: '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4"><path d="M3.5 7h17M3.5 12h17M3.5 17h17"/></svg>',
  ajuste: '<svg viewBox="0 0 48 48" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1"><path d="M8 40 40 8M14 34l4 4M20 28l4 4M26 22l4 4M32 16l4 4"/><circle cx="24" cy="24" r="21"/></svg>',
  garantia: '<svg viewBox="0 0 48 48" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1"><path d="M24 4 7 10v12c0 11 7.5 18.5 17 22 9.5-3.5 17-11 17-22V10L24 4Z"/><path d="m16 24 6 6 11-12"/></svg>',
  entrega: '<svg viewBox="0 0 48 48" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1"><path d="M4 12h26v22H4zM30 20h8l6 7v7H30"/><circle cx="12" cy="36" r="4"/><circle cx="36" cy="36" r="4"/></svg>',
};

/** O cartão de produto (vitrine, coleção, favoritos, "Combina com"). */
export function cartaoProduto(p, { favorito = false } = {}) {
  const href = `/produto.html?slug=${encodeURIComponent(p.slug)}`;
  const selo = !p.in_stock ? '<span class="selo esgotado">Esgotado</span>'
    : p.limited_edition ? '<span class="selo">Edição limitada</span>' : "";
  return `
    <article class="cartao revelar">
      ${selo}
      <button class="icone-btn coracao" type="button" data-favorito="${esc(p.slug)}" aria-pressed="${favorito}" aria-label="Favoritar ${esc(p.name)}">${ICONES.coracao}</button>
      <a class="cartao-foto" href="${href}" tabindex="-1" aria-hidden="true">
        ${img(p.cover?.url, p.cover?.alt || p.name)}
        ${p.hover ? img(p.hover.url, "", { classe: "foto-hover" }) : ""}
      </a>
      <div class="cartao-info">
        <a class="cartao-nome" href="${href}">${esc(p.name)}</a>
        <div class="cartao-linha">${esc(p.material || "")}</div>
        <div class="cartao-preco preco">${reais(p.price_from)}</div>
      </div>
    </article>`;
}

export const esqueletoCartoes = (n = 4) => Array.from({ length: n }, () => `
  <div aria-hidden="true"><div class="esqueleto" style="aspect-ratio:1"></div>
  <div class="esqueleto esqueleto-texto"></div><div class="esqueleto esqueleto-texto" style="width:40%"></div></div>`).join("");

/** Catálogo inteiro, com cache curto na aba (24 produtos: cabe folgado). */
let catalogo = null;
export async function produtos(api) {
  if (catalogo) return catalogo;
  try {
    const guardado = JSON.parse(sessionStorage.getItem("drop_catalogo") || "null");
    if (guardado && Date.now() - guardado.t < 60_000) return (catalogo = guardado.d);
  } catch { /* sem storage */ }
  catalogo = await api("/api/products");
  try { sessionStorage.setItem("drop_catalogo", JSON.stringify({ t: Date.now(), d: catalogo })); } catch { /* cheio */ }
  return catalogo;
}

let familias = null;
export async function listarFamilias(api) {
  familias ??= api("/api/families");
  return familias;
}
