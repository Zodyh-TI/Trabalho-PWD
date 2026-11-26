// Guardas de página. A proteção de verdade é a do servidor (401/403/404);
// isto é só UX: não mostrar uma tela que vai falhar, nem "piscar" conteúdo.
import { irParaEntrar, renovar, sessao } from "/static/js/api.js";

/** Reconstrói a sessão (se houver cookie de refresh). Chame uma vez por página. */
export async function iniciarSessao() {
  if (!sessao.logado) await renovar();
  return sessao.usuario;
}

/** Página só para quem entrou: sem login, vai para entrar.html?volta=... */
export async function exigirLogin() {
  const u = await iniciarSessao();
  if (!u) { irParaEntrar(); return null; }
  document.body.classList.add("liberada");
  return u;
}

/** Página só para admin. Cliente comum vê "área restrita" (sem dados). */
export async function exigirAdmin(alvoRestrito) {
  const u = await iniciarSessao();
  if (!u) { irParaEntrar(); return null; }
  document.body.classList.add("liberada");
  if (u.papel !== "admin") {
    if (alvoRestrito) {
      alvoRestrito.innerHTML = `
        <section class="vazio conteiner">
          <span class="eyebrow">Área restrita</span>
          <h1 style="font-size:clamp(36px,5vw,64px);margin-bottom:16px">Esta área é da administração.</h1>
          <p>Você está conectado como ${u.email.replace(/[<>&"]/g, "")}, que não tem acesso ao painel.</p>
          <a class="btn" href="/">Voltar à loja</a>
        </section>`;
    }
    return null;
  }
  return u;
}

/** Interrompe o script da página sem erro no console (ex.: depois de redirecionar). */
export const parar = () => new Promise(() => {});
