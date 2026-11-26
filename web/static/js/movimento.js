// Movimento sutil: revelação ao rolar, parallax leve, linha de latão que se
// desenha. Tudo desliga com "Reduzir movimento" ou prefers-reduced-motion.

const CHAVE_MOV = "drop_reduzir_movimento";
const CHAVE_CONTRASTE = "drop_alto_contraste";
const html = document.documentElement;

const lerPref = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
const gravarPref = (k, v) => { try { localStorage.setItem(k, v); } catch { /* modo privado */ } };

/** Aplica as preferências salvas antes de qualquer animação. */
export function aplicarPreferencias() {
  const salvo = lerPref(CHAVE_MOV);
  const sistema = matchMedia("(prefers-reduced-motion: reduce)").matches;
  html.classList.toggle("sem-movimento", salvo === null ? sistema : salvo === "1");
  html.classList.toggle("alto-contraste", lerPref(CHAVE_CONTRASTE) === "1");
}

export const movimentoReduzido = () => html.classList.contains("sem-movimento");

export function alternarMovimento() {
  const novo = !movimentoReduzido();
  html.classList.toggle("sem-movimento", novo);
  gravarPref(CHAVE_MOV, novo ? "1" : "0");
  return novo;
}

export function alternarContraste() {
  const novo = !html.classList.contains("alto-contraste");
  html.classList.toggle("alto-contraste", novo);
  gravarPref(CHAVE_CONTRASTE, novo ? "1" : "0");
  return novo;
}

let observador = null;
/** Revela `.revelar` ao entrar na tela (fade + 24px, 600ms). */
export function revelar(raiz = document) {
  const alvos = raiz.querySelectorAll(".revelar:not(.visto)");
  if (movimentoReduzido() || !("IntersectionObserver" in window)) {
    alvos.forEach((el) => el.classList.add("visto"));
    return;
  }
  observador ??= new IntersectionObserver((entradas) => {
    entradas.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add("visto"); observador.unobserve(e.target); }
    });
  }, { rootMargin: "0px 0px -8% 0px", threshold: .08 });
  alvos.forEach((el) => observador.observe(el));
}

/** Parallax leve (máx. 8%) e linhas de latão ligadas ao scroll. */
export function ligarScroll() {
  const parallax = [...document.querySelectorAll("[data-parallax]")];
  const linhas = [...document.querySelectorAll(".linha-latao path")].map((p) => {
    const len = p.getTotalLength();
    p.style.strokeDasharray = `${len}`;
    p.style.strokeDashoffset = movimentoReduzido() ? "0" : `${len}`;
    return { p, len };
  });
  if (!parallax.length && !linhas.length) return;

  let pendente = false;
  const quadro = () => {
    pendente = false;
    const vh = innerHeight;
    if (movimentoReduzido()) {
      parallax.forEach((el) => { el.style.transform = ""; });
      linhas.forEach(({ p }) => { p.style.strokeDashoffset = "0"; });
      return;
    }
    parallax.forEach((el) => {
      const r = el.parentElement.getBoundingClientRect();
      if (r.bottom < 0 || r.top > vh) return;
      const progresso = (r.top + r.height / 2 - vh / 2) / vh; // -1..1
      el.style.transform = `translate3d(0, ${(progresso * -8).toFixed(2)}%, 0) scale(1.1)`;
    });
    linhas.forEach(({ p, len }) => {
      const r = p.ownerSVGElement.getBoundingClientRect();
      const f = Math.min(1, Math.max(0, (vh - r.top) / (vh * .6)));
      p.style.strokeDashoffset = String(len * (1 - f));
    });
  };
  addEventListener("scroll", () => { if (!pendente) { pendente = true; requestAnimationFrame(quadro); } }, { passive: true });
  addEventListener("resize", quadro);
  quadro();
}

/** Título do hero: revelação por máscara, palavra a palavra. */
export function tituloPorPalavras(el) {
  const palavras = el.textContent.trim().split(/\s+/);
  el.setAttribute("aria-label", el.textContent.trim());
  el.innerHTML = palavras.map((p, i) =>
    `<span class="mascara" aria-hidden="true"><span style="--i:${i}">${p}</span></span>`).join(" ");
  requestAnimationFrame(() => el.classList.add("entrou"));
}
