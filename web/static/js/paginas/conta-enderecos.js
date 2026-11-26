// "Meus endereços": CRUD em /api/me/addresses, com CEP pela API externa.
import { ErroApi, api } from "/static/js/api.js";
import { montarConta } from "/static/js/conta.js";
import { toast } from "/static/js/ui.js";
import { esc } from "/static/js/util.js";

const { usuario, alvo } = await montarConta();
const UFS = "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split(" ");
let enderecos = [];
let editando = null; // null = lista; {} = novo; {id,...} = edição

const $ = (id) => document.getElementById(id);

function lista() {
  alvo.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:16px;margin-bottom:24px;flex-wrap:wrap">
      <p class="texto-2" style="margin:0">${enderecos.length ? "Escolha o padrão para agilizar o checkout." : ""}</p>
      <button class="btn" type="button" id="novo">Novo endereço</button>
    </div>
    ${enderecos.length ? `<div class="cartoes-endereco">${enderecos.map((e) => `
      <article class="endereco">
        <span class="eyebrow" style="margin-bottom:8px">${e.padrao ? "Padrão" : "Endereço"}</span>
        <h3>${esc(e.rotulo || e.destinatario)}</h3>
        <p>${esc(e.destinatario)}<br>${esc(e.logradouro)}, ${esc(e.numero)}${e.complemento ? ` — ${esc(e.complemento)}` : ""}<br>${esc(e.bairro)} · ${esc(e.cidade)}/${esc(e.uf)} · ${esc(e.cep)}</p>
        <div class="acoes">
          <button class="btn-texto" type="button" data-editar="${e.id}">Editar</button>
          ${e.padrao ? "" : `<button class="btn-texto" type="button" data-padrao="${e.id}">Tornar padrão</button>`}
          <button class="btn-texto" type="button" data-apagar="${e.id}" style="color:var(--alerta)">Apagar</button>
        </div>
      </article>`).join("")}</div>` : `
      <div class="vazio" style="padding-block:48px"><h2>Nenhum endereço salvo.</h2><p>Cadastre um e o CEP preenche o resto.</p></div>`}`;
}

function formulario() {
  const e = { rotulo: "", destinatario: usuario.nome, cep: "", logradouro: "", numero: "", complemento: "", bairro: "", cidade: "", uf: "SP", padrao: false, ...editando };
  const campo = (id, rotulo, extra = "") => `<div class="campo"><label for="e-${id}">${rotulo}</label><input id="e-${id}" name="${id}" value="${esc(e[id])}" ${extra}><span class="ajuda" id="e-${id}-ajuda"></span></div>`;
  alvo.innerHTML = `
    <form id="form-endereco" novalidate style="max-width:640px">
      <h2 style="font-size:34px;margin-bottom:24px">${editando.id ? "Editar endereço" : "Novo endereço"}</h2>
      <div class="linha-campos">${campo("rotulo", "Rótulo", 'placeholder="Casa, Trabalho…" maxlength="40"')}${campo("destinatario", "Destinatário", "required")}</div>
      <div class="linha-campos">${campo("cep", "CEP", 'inputmode="numeric" maxlength="9" placeholder="00000-000" required')}${campo("numero", "Número", "required")}</div>
      ${campo("logradouro", "Rua", "required")}
      <div class="linha-campos">${campo("complemento", "Complemento")}${campo("bairro", "Bairro", "required")}</div>
      <div class="linha-campos" style="--cols:3">
        <div style="grid-column:span 2">${campo("cidade", "Cidade", "required")}</div>
        <div class="campo"><label for="e-uf">UF</label><select id="e-uf" name="uf">${UFS.map((u) => `<option ${u === e.uf ? "selected" : ""}>${u}</option>`).join("")}</select></div>
      </div>
      <label class="checkbox" style="margin-bottom:24px"><input type="checkbox" id="e-padrao" ${e.padrao ? "checked" : ""}> Usar como endereço padrão</label>
      <div id="erro-form" role="alert"></div>
      <div class="navegar-etapas"><button class="btn btn-sec" type="button" id="cancelar">Cancelar</button><button class="btn" type="submit">Salvar</button></div>
    </form>`;
  $("e-cep").focus();
}

const render = () => (editando ? formulario() : lista());

async function carregar() {
  enderecos = await api("/api/me/addresses");
  render();
}

async function buscarCep(cep) {
  const ajuda = $("e-cep-ajuda");
  ajuda.textContent = "Buscando endereço";
  ajuda.classList.add("carregando");
  try {
    const d = await api(`/api/cep/${cep}`);
    if (d.logradouro) $("e-logradouro").value = d.logradouro;
    if (d.bairro) $("e-bairro").value = d.bairro;
    $("e-cidade").value = d.cidade;
    $("e-uf").value = d.uf;
    ajuda.textContent = `${d.cidade}/${d.uf} — encontrado.`;
    $("e-cep").closest(".campo").classList.remove("invalido");
    $(d.logradouro ? "e-numero" : "e-logradouro").focus();
  } catch (erro) {
    $("e-cep").closest(".campo").classList.add("invalido");
    ajuda.textContent = erro instanceof ErroApi ? `${erro.message} Preencha à mão, se preferir.` : "Não foi possível consultar o CEP.";
  } finally { ajuda.classList.remove("carregando"); }
}

alvo.addEventListener("input", (e) => {
  if (e.target.id !== "e-cep") return;
  const d = e.target.value.replace(/\D/g, "").slice(0, 8);
  e.target.value = d.length > 5 ? `${d.slice(0, 5)}-${d.slice(5)}` : d;
  if (d.length === 8) buscarCep(d);
});

alvo.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.id === "novo") { editando = {}; render(); return; }
  if (b.id === "cancelar") { editando = null; render(); return; }
  const id = Number(b.dataset.editar || b.dataset.padrao || b.dataset.apagar);
  const end = enderecos.find((x) => x.id === id);
  if (!end) return;
  if (b.dataset.editar) { editando = { ...end }; render(); return; }
  try {
    if (b.dataset.padrao) {
      await api(`/api/me/addresses/${id}`, { metodo: "PUT", corpo: { ...end, padrao: true } });
      toast("Endereço padrão atualizado.");
    } else if (b.dataset.apagar) {
      if (!confirm(`Apagar o endereço "${end.rotulo || end.logradouro}"?`)) return;
      await api(`/api/me/addresses/${id}`, { metodo: "DELETE" });
      toast("Endereço apagado.");
    }
    await carregar();
  } catch (erro) { toast(erro.message, true); }
});

alvo.addEventListener("submit", async (e) => {
  e.preventDefault();
  const v = (k) => $(`e-${k}`).value.trim();
  const corpo = {
    rotulo: v("rotulo"), destinatario: v("destinatario"), cep: v("cep"), logradouro: v("logradouro"),
    numero: v("numero"), complemento: v("complemento"), bairro: v("bairro"), cidade: v("cidade"),
    uf: $("e-uf").value, padrao: $("e-padrao").checked,
  };
  const obrig = { destinatario: 2, logradouro: 1, numero: 1, bairro: 1, cidade: 1 };
  let ok = true;
  for (const [k, min] of Object.entries(obrig)) {
    const ruim = corpo[k].length < min;
    $(`e-${k}`).closest(".campo").classList.toggle("invalido", ruim);
    $(`e-${k}-ajuda`).textContent = ruim ? "Obrigatório." : "";
    ok &&= !ruim;
  }
  if (corpo.cep.replace(/\D/g, "").length !== 8) {
    $("e-cep").closest(".campo").classList.add("invalido");
    $("e-cep-ajuda").textContent = "CEP com 8 dígitos.";
    ok = false;
  }
  if (!ok) { alvo.querySelector(".invalido input")?.focus(); return; }
  try {
    if (editando.id) await api(`/api/me/addresses/${editando.id}`, { metodo: "PUT", corpo });
    else await api("/api/me/addresses", { metodo: "POST", corpo });
    toast("Endereço salvo.");
    editando = null;
    await carregar();
  } catch (erro) {
    $("erro-form").innerHTML = `<p class="aviso erro">${esc(erro.message)}</p>`;
  }
});

alvo.innerHTML = '<div class="esqueleto" style="height:200px"></div>';
carregar().catch((erro) => { alvo.innerHTML = `<p class="aviso erro">${esc(erro.message)}</p>`; });
