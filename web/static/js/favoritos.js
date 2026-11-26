// Favoritos são dado da conta (GET/POST/DELETE /api/me/favorites).
// Sem login, o coração leva para Entrar e volta para a mesma página.
import { api, irParaEntrar, sessao } from "/static/js/api.js";
import { toast } from "/static/js/ui.js";

let slugs = null;

export async function favoritosDaConta() {
  if (!sessao.logado) return new Set();
  if (slugs) return slugs;
  try {
    const lista = await api("/api/me/favorites", { redirecionar: false });
    slugs = new Set(lista.map((p) => p.slug));
  } catch { slugs = new Set(); }
  return slugs;
}

/** Liga os corações de um contêiner (delegação de evento: serve conteúdo novo). */
export async function ligarFavoritos(raiz = document, aoRemover) {
  const marcados = await favoritosDaConta();
  raiz.querySelectorAll("[data-favorito]").forEach((b) => b.setAttribute("aria-pressed", String(marcados.has(b.dataset.favorito))));
  if (raiz.dataset?.favoritosLigados) return;
  if (raiz.dataset) raiz.dataset.favoritosLigados = "1";
  raiz.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-favorito]");
    if (!b) return;
    e.preventDefault();
    if (!sessao.logado) { irParaEntrar(); return; }
    const slug = b.dataset.favorito;
    const ligado = b.getAttribute("aria-pressed") === "true";
    b.setAttribute("aria-pressed", String(!ligado));
    try {
      if (ligado) {
        await api(`/api/me/favorites/${encodeURIComponent(slug)}`, { metodo: "DELETE" });
        marcados.delete(slug);
        toast("Removido dos favoritos.");
        aoRemover?.(slug, b);
      } else {
        await api("/api/me/favorites", { metodo: "POST", corpo: { slug } });
        marcados.add(slug);
        toast("Guardado nos seus favoritos.");
      }
    } catch (erro) {
      b.setAttribute("aria-pressed", String(ligado));
      toast(erro.message, true);
    }
  });
}
