// Lógica comum de Entrar e Criar conta: validação inline, mensagens claras
// (inclusive o bloqueio por excesso de tentativas) e volta para onde estava.
import { api, sessao } from "/static/js/api.js";
import { iniciarPagina } from "/static/js/ui.js";
import { esc, param } from "/static/js/util.js";

/** Só aceita voltar para um caminho do próprio site. */
export function destino() {
  const v = param("volta");
  return v && v.startsWith("/") && !v.startsWith("//") ? v : "/conta/";
}

export async function montarAcesso({ rota, campos, validar }) {
  await iniciarPagina();
  if (sessao.logado) { location.replace(destino()); return; }

  const $ = (id) => document.getElementById(id);
  const volta = param("volta");
  const troca = $("link-cadastro") || $("link-entrar");
  if (volta && troca) troca.href += `?volta=${encodeURIComponent(volta)}`;

  const marcar = (id, msg) => {
    $(id).closest(".campo").classList.toggle("invalido", !!msg);
    $(id).setAttribute("aria-invalid", String(!!msg));
    $(`${id}-ajuda`).textContent = msg || $(`${id}-ajuda`).dataset.padrao || "";
    return !msg;
  };
  campos.forEach((c) => { $(`${c}-ajuda`).dataset.padrao = $(`${c}-ajuda`).textContent; });
  campos.forEach((c) => $(c).addEventListener("blur", () => marcar(c, validar(c, $(c).value.trim()))));
  $(campos[0]).focus();

  $("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("mensagem").innerHTML = "";
    const dados = Object.fromEntries(campos.map((c) => [c, c === "senha" ? $(c).value : $(c).value.trim()]));
    const ok = campos.map((c) => marcar(c, validar(c, dados[c]))).every(Boolean);
    if (!ok) { document.querySelector(".invalido input")?.focus(); return; }

    const botao = $("enviar");
    const texto = botao.textContent;
    botao.disabled = true;
    botao.classList.add("carregando");
    try {
      const resp = await api(rota, { metodo: "POST", corpo: dados, redirecionar: false });
      sessao.entrar(resp);
      location.href = destino();
    } catch (erro) {
      const msg = erro.status === 429 ? `Muitas tentativas seguidas. Por segurança, espere um pouco: ${erro.message}.`
        : erro.status === 401 ? "E-mail ou senha incorretos."
          : erro.status === 409 ? "Já existe uma conta com este e-mail. Entre em vez de criar outra."
            : erro.message;
      $("mensagem").innerHTML = `<p class="aviso erro">${esc(msg)}</p>`;
      botao.disabled = false;
      botao.classList.remove("carregando");
      botao.textContent = texto;
    }
  });
}

export const EMAIL_OK = (v) => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v);
