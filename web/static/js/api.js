// DROP — um único fetch para a API: access token, renovação e 401.
//
// O access mora só em memória (nunca em localStorage: um XSS levaria a chave).
// O refresh vive num cookie HttpOnly que o JavaScript não lê; ao abrir a
// página, POST /api/auth/refresh reconstrói a sessão a partir dele.

let access = null;
let usuario = null;
const MARCA = "drop_tem_sessao"; // só evita um /refresh inútil para quem nunca entrou
const ouvintes = new Set();

const marcar = (sim) => { try { sim ? localStorage.setItem(MARCA, "1") : localStorage.removeItem(MARCA); } catch { /* modo privado */ } };
const marcado = () => { try { return localStorage.getItem(MARCA) === "1"; } catch { return false; } };
const avisar = () => ouvintes.forEach((f) => f(usuario));

export const sessao = {
  get usuario() { return usuario; },
  get logado() { return !!access; },
  get admin() { return usuario?.papel === "admin"; },
  aoMudar(f) { ouvintes.add(f); return () => ouvintes.delete(f); },
  entrar(resp) {
    access = resp.access_token;
    usuario = resp.usuario;
    marcar(true);
    avisar();
  },
  async sair() {
    try { await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }); } catch { /* offline */ }
    access = null; usuario = null;
    marcar(false);
    avisar();
  },
};

let renovando = null;
/** Tenta reconstruir a sessão pelo cookie de refresh. Uma chamada por vez. */
export function renovar() {
  if (!marcado()) return Promise.resolve(false);
  renovando ??= fetch("/api/auth/refresh", { method: "POST", credentials: "same-origin" })
    .then(async (r) => {
      if (!r.ok) { marcar(false); access = null; usuario = null; return false; }
      const dados = await r.json();
      access = dados.access_token; usuario = dados.usuario;
      return true;
    })
    .catch(() => false)
    .finally(() => { setTimeout(() => { renovando = null; }, 0); avisar(); });
  return renovando;
}

export class ErroApi extends Error {
  constructor(status, mensagem) { super(mensagem); this.status = status; }
}

function mensagemDe(corpo, status) {
  const d = corpo?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d.length) {
    return d.map((e) => {
      const campo = e.loc?.slice(-1)[0];
      return campo ? `${campo}: ${e.msg}` : e.msg;
    }).join(" · ");
  }
  if (status >= 500) return "Algo saiu do lugar do nosso lado. Tente de novo em instantes.";
  return `Erro ${status}`;
}

export function irParaEntrar() {
  const volta = location.pathname + location.search;
  location.href = `/entrar.html?volta=${encodeURIComponent(volta)}`;
}

/**
 * Chamada à API.
 * - Manda o access token, se houver.
 * - Em 401 tenta renovar uma vez e repete a chamada.
 * - Se ainda assim for 401, redireciona para entrar.html?volta=... (a menos
 *   que `redirecionar: false`, usado pelas telas de login).
 */
export async function api(caminho, { metodo = "GET", corpo, cabecalhos = {}, redirecionar = true, _repetida = false } = {}) {
  const h = { ...cabecalhos };
  if (corpo !== undefined) h["Content-Type"] = "application/json";
  if (access) h.Authorization = `Bearer ${access}`;

  let r;
  try {
    r = await fetch(caminho, {
      method: metodo, headers: h, credentials: "same-origin",
      body: corpo === undefined ? undefined : JSON.stringify(corpo),
    });
  } catch {
    throw new ErroApi(0, "Sem conexão. Confira a internet e tente de novo.");
  }

  if (r.status === 401 && !_repetida && redirecionar) {
    access = null;
    if (await renovar()) return api(caminho, { metodo, corpo, cabecalhos, redirecionar, _repetida: true });
    irParaEntrar();
    throw new ErroApi(401, "Entre na sua conta para continuar.");
  }
  if (r.status === 204) return null;
  const tipo = r.headers.get("content-type") || "";
  const dados = tipo.includes("application/json") ? await r.json().catch(() => null) : await r.text();
  if (!r.ok) throw new ErroApi(r.status, mensagemDe(dados, r.status));
  return dados;
}

/** Baixa um arquivo autenticado (CSV do painel) sem expor o token na URL. */
export async function baixar(caminho, nomeArquivo) {
  const h = access ? { Authorization: `Bearer ${access}` } : {};
  let r = await fetch(caminho, { headers: h, credentials: "same-origin" });
  if (r.status === 401 && (await renovar())) {
    r = await fetch(caminho, { headers: { Authorization: `Bearer ${access}` }, credentials: "same-origin" });
  }
  if (!r.ok) throw new ErroApi(r.status, `Erro ${r.status} ao baixar`);
  const blob = await r.blob();
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: nomeArquivo });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
