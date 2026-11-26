// Checkout em etapas: Identificação → Endereço → Pagamento → Revisão.
// O pedido só nasce na revisão (POST /api/checkout com Idempotency-Key), e a
// cobrança é aberta em seguida (POST /api/orders/{n}/payments).
import { ErroApi, api } from "/static/js/api.js";
import { exigirLogin, parar } from "/static/js/auth.js";
import { carrinho } from "/static/js/carrinho.js";
import { estimarFrete } from "/static/js/frete.js";
import { iniciarPagina, toast } from "/static/js/ui.js";
import { esc, reais } from "/static/js/util.js";

await iniciarPagina();
const usuario = await exigirLogin();
if (!usuario) await parar();
if (!carrinho.itens().length) { location.replace("/carrinho.html"); await parar(); }

const $ = (id) => document.getElementById(id);
const UFS = "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split(" ");
const TOKENS = [
  ["tok_aprovado", "4242 •••• 4242 — aprovado"],
  ["tok_recusado", "4000 •••• 0002 — recusado pelo emissor"],
  ["tok_sem_saldo", "4000 •••• 9995 — saldo insuficiente"],
  ["tok_antifraude", "4100 •••• 0019 — barrado no antifraude"],
];

const estado = {
  etapa: 0,
  nome: usuario.nome,
  email: usuario.email,
  enderecos: [],
  enderecoId: null,
  novo: { destinatario: usuario.nome, cep: "", logradouro: "", numero: "", complemento: "", bairro: "", cidade: "", uf: "SP", salvar: true },
  metodo: "pix",
  token: "tok_aprovado",
};

// Uma chave por tentativa de compra: duplo clique devolve o mesmo pedido.
function chaveIdem() {
  let k = sessionStorage.getItem("drop_idem");
  if (!k) { k = crypto.randomUUID(); sessionStorage.setItem("drop_idem", k); }
  return k;
}

const enderecoEscolhido = () => (estado.enderecoId === "novo" ? estado.novo : estado.enderecos.find((e) => e.id === estado.enderecoId));

function resumo() {
  const itens = carrinho.itens();
  const sub = carrinho.subtotal();
  const end = enderecoEscolhido();
  const frete = end ? estimarFrete(end.cep, sub, itens.length) : null;
  $("resumo").innerHTML = `
    <h2>Resumo</h2>
    ${itens.map((i) => `<div class="resumo-linha"><span>${i.qtd}× ${esc(i.nome)}<br><small class="texto-2">${esc(i.cor)} · ${esc(i.medida)}</small></span><span class="preco">${reais(i.preco * i.qtd)}</span></div>`).join("")}
    <div class="resumo-linha" style="border-top:1px solid var(--linha);margin-top:8px;padding-top:12px"><span>Subtotal</span><span class="preco">${reais(sub)}</span></div>
    <div class="resumo-linha"><span>Frete</span><span>${frete === null ? "—" : frete === 0 ? "Grátis" : reais(frete)}</span></div>
    <div class="resumo-linha total"><span>Total</span><span class="preco">${reais(sub + (frete || 0))}</span></div>
    <p class="texto-2" style="font-size:12px;margin-top:12px">O valor final é confirmado pelo servidor ao criar o pedido.</p>`;
}

function marcarEtapas() {
  [...$("etapas").children].forEach((li, i) => {
    li.classList.toggle("feita", i < estado.etapa);
    if (i === estado.etapa) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
  });
}

const formNovo = () => {
  const n = estado.novo;
  const campo = (id, rotulo, extra = "") => `<div class="campo"><label for="n-${id}">${rotulo}</label><input id="n-${id}" name="${id}" value="${esc(n[id])}" ${extra}><span class="ajuda" id="n-${id}-ajuda"></span></div>`;
  return `
    <div id="novo-endereco" style="margin-top:8px">
      ${campo("destinatario", "Destinatário", 'autocomplete="name" required')}
      <div class="linha-campos">
        ${campo("cep", "CEP", 'inputmode="numeric" autocomplete="postal-code" maxlength="9" required placeholder="00000-000"')}
        ${campo("numero", "Número", 'required')}
      </div>
      ${campo("logradouro", "Rua", 'autocomplete="address-line1" required')}
      <div class="linha-campos">${campo("complemento", "Complemento")}${campo("bairro", "Bairro", "required")}</div>
      <div class="linha-campos" style="--cols:3">
        <div style="grid-column:span 2">${campo("cidade", "Cidade", 'autocomplete="address-level2" required')}</div>
        <div class="campo"><label for="n-uf">UF</label><select id="n-uf" name="uf">${UFS.map((u) => `<option ${u === n.uf ? "selected" : ""}>${u}</option>`).join("")}</select></div>
      </div>
      <label class="checkbox"><input type="checkbox" id="n-salvar" ${n.salvar ? "checked" : ""}> Salvar em Meus endereços</label>
    </div>`;
};

function render() {
  marcarEtapas();
  resumo();
  const el = $("etapa");
  const voltar = estado.etapa ? '<button class="btn btn-sec" type="button" data-voltar>Voltar</button>' : '<a class="btn btn-sec" href="/carrinho.html">Voltar à sacola</a>';

  if (estado.etapa === 0) {
    el.innerHTML = `
      <h2>Identificação</h2>
      <p class="texto-2">Comprando como <b>${esc(usuario.email)}</b>. O pedido aparece em Meus pedidos.</p>
      <form id="f0" novalidate>
        <div class="campo"><label for="nome">Nome de quem paga</label><input id="nome" value="${esc(estado.nome)}" required minlength="2" autocomplete="name"><span class="ajuda" id="nome-ajuda"></span></div>
        <div class="campo"><label for="email">E-mail para o comprovante</label><input id="email" type="email" value="${esc(estado.email)}" required autocomplete="email"><span class="ajuda" id="email-ajuda"></span></div>
        <div class="navegar-etapas">${voltar}<button class="btn" type="submit">Continuar</button></div>
      </form>`;
  } else if (estado.etapa === 1) {
    el.innerHTML = `
      <h2>Endereço de entrega</h2>
      <form id="f1" novalidate>
        <div class="opcoes" role="radiogroup" aria-label="Endereços">
          ${estado.enderecos.map((e) => `
            <label class="opcao"><input type="radio" name="end" value="${e.id}" ${estado.enderecoId === e.id ? "checked" : ""}>
              <span><b>${esc(e.rotulo || "Endereço")}</b> — ${esc(e.destinatario)}<small>${esc(e.logradouro)}, ${esc(e.numero)}${e.complemento ? ` — ${esc(e.complemento)}` : ""} · ${esc(e.bairro)} · ${esc(e.cidade)}/${esc(e.uf)} · ${esc(e.cep)}</small></span></label>`).join("")}
          <label class="opcao"><input type="radio" name="end" value="novo" ${estado.enderecoId === "novo" ? "checked" : ""}><span><b>Novo endereço</b><small>O CEP preenche rua, bairro e cidade automaticamente.</small></span></label>
        </div>
        ${estado.enderecoId === "novo" ? formNovo() : ""}
        <div class="navegar-etapas" style="margin-top:24px">${voltar}<button class="btn" type="submit">Continuar</button></div>
      </form>`;
  } else if (estado.etapa === 2) {
    el.innerHTML = `
      <h2>Pagamento</h2>
      <form id="f2" novalidate>
        <div class="opcoes" role="radiogroup" aria-label="Forma de pagamento">
          <label class="opcao"><input type="radio" name="metodo" value="pix" ${estado.metodo === "pix" ? "checked" : ""}><span><b>Pix</b><small>QR Code na próxima tela. As peças ficam reservadas por 15 minutos.</small></span></label>
          <label class="opcao"><input type="radio" name="metodo" value="card" ${estado.metodo === "card" ? "checked" : ""}><span><b>Cartão de crédito</b><small>Resposta na hora.</small></span></label>
        </div>
        ${estado.metodo === "card" ? `<div class="campo"><label for="token">Cartão de teste (ambiente simulado)</label>
          <select id="token">${TOKENS.map(([t, r]) => `<option value="${t}" ${t === estado.token ? "selected" : ""}>${r}</option>`).join("")}</select>
          <span class="ajuda">O número do cartão nunca chega ao servidor da loja: o que trafega é um token do gateway.</span></div>` : ""}
        <div class="navegar-etapas">${voltar}<button class="btn" type="submit">Revisar pedido</button></div>
      </form>`;
  } else {
    const e = enderecoEscolhido();
    el.innerHTML = `
      <h2>Revisão</h2>
      <div class="opcoes">
        <div class="opcao" style="cursor:default"><span><b>Quem paga</b><small>${esc(estado.nome)} · ${esc(estado.email)}</small></span></div>
        <div class="opcao" style="cursor:default"><span><b>Entrega</b><small>${esc(e.destinatario)} — ${esc(e.logradouro)}, ${esc(e.numero)}${e.complemento ? ` — ${esc(e.complemento)}` : ""} · ${esc(e.bairro)} · ${esc(e.cidade)}/${esc(e.uf)} · ${esc(e.cep)}</small></span></div>
        <div class="opcao" style="cursor:default"><span><b>Pagamento</b><small>${estado.metodo === "pix" ? "Pix" : `Cartão — ${esc(TOKENS.find((t) => t[0] === estado.token)[1])}`}</small></span></div>
      </div>
      <div id="erro-final" role="alert"></div>
      <div class="navegar-etapas">${voltar}<button class="btn" type="button" id="confirmar">Confirmar e pagar</button></div>`;
  }
  el.querySelector("input, select, button.btn")?.focus({ preventScroll: true });
}

function marcarErro(id, msg) {
  const ajuda = $(`${id}-ajuda`);
  const campo = $(id)?.closest(".campo");
  if (campo) campo.classList.toggle("invalido", !!msg);
  if (ajuda) ajuda.textContent = msg || "";
  return !msg;
}

async function buscarCep(cep) {
  const ajuda = $("n-cep-ajuda");
  ajuda.textContent = "Buscando endereço";
  ajuda.classList.add("carregando");
  try {
    const d = await api(`/api/cep/${cep}`);
    Object.assign(estado.novo, { logradouro: d.logradouro || estado.novo.logradouro, bairro: d.bairro || estado.novo.bairro, cidade: d.cidade, uf: d.uf });
    for (const k of ["logradouro", "bairro", "cidade"]) $(`n-${k}`).value = estado.novo[k];
    $("n-uf").value = d.uf;
    ajuda.textContent = `${d.cidade}/${d.uf} — confira e informe o número.`;
    $("n-cep").closest(".campo").classList.remove("invalido");
    $(d.logradouro ? "n-numero" : "n-logradouro").focus();
    resumo();
  } catch (erro) {
    $("n-cep").closest(".campo").classList.add("invalido");
    ajuda.textContent = erro instanceof ErroApi ? `${erro.message} Você pode preencher o endereço à mão.` : "Não foi possível consultar o CEP.";
  } finally { ajuda.classList.remove("carregando"); }
}

$("etapa").addEventListener("input", (e) => {
  if (!e.target.id?.startsWith("n-")) return;
  const k = e.target.id.slice(2);
  if (k === "cep") {
    const d = e.target.value.replace(/\D/g, "").slice(0, 8);
    e.target.value = d.length > 5 ? `${d.slice(0, 5)}-${d.slice(5)}` : d;
    estado.novo.cep = e.target.value;
    if (d.length === 8) buscarCep(d);
    resumo();
  } else if (k === "salvar") estado.novo.salvar = e.target.checked;
  else estado.novo[k] = e.target.value;
});

$("etapa").addEventListener("change", (e) => {
  if (e.target.name === "end") { estado.enderecoId = e.target.value === "novo" ? "novo" : Number(e.target.value); render(); }
  if (e.target.name === "metodo") { estado.metodo = e.target.value; render(); }
  if (e.target.id === "token") estado.token = e.target.value;
  if (e.target.id === "n-uf") estado.novo.uf = e.target.value;
});

$("etapa").addEventListener("click", async (e) => {
  if (e.target.closest("[data-voltar]")) { estado.etapa -= 1; render(); return; }
  const b = e.target.closest("#confirmar");
  if (b) await confirmar(b);
});

$("etapa").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (estado.etapa === 0) {
    estado.nome = $("nome").value.trim();
    estado.email = $("email").value.trim();
    const ok = [marcarErro("nome", estado.nome.length < 2 ? "Informe o nome." : ""),
      marcarErro("email", /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(estado.email) ? "" : "E-mail inválido.")].every(Boolean);
    if (!ok) return;
  } else if (estado.etapa === 1) {
    if (!estado.enderecoId) { toast("Escolha um endereço de entrega.", true); return; }
    if (estado.enderecoId === "novo") {
      const n = estado.novo;
      const ok = [
        marcarErro("n-destinatario", n.destinatario.trim().length < 2 ? "Informe quem recebe." : ""),
        marcarErro("n-cep", n.cep.replace(/\D/g, "").length !== 8 ? "CEP com 8 dígitos." : ""),
        marcarErro("n-numero", n.numero.trim() ? "" : "Obrigatório."),
        marcarErro("n-logradouro", n.logradouro.trim() ? "" : "Obrigatório."),
        marcarErro("n-bairro", n.bairro.trim() ? "" : "Obrigatório."),
        marcarErro("n-cidade", n.cidade.trim() ? "" : "Obrigatório."),
      ].every(Boolean);
      if (!ok) return;
      if (n.salvar) {
        try {
          const salvo = await api("/api/me/addresses", { metodo: "POST", corpo: { rotulo: "Checkout", destinatario: n.destinatario, cep: n.cep, logradouro: n.logradouro, numero: n.numero, complemento: n.complemento, bairro: n.bairro, cidade: n.cidade, uf: n.uf } });
          estado.enderecos.push(salvo);
          estado.enderecoId = salvo.id;
          toast("Endereço salvo em Meus endereços.");
        } catch (erro) { toast(erro.message, true); return; }
      }
    }
  }
  estado.etapa += 1;
  render();
});

async function confirmar(botao) {
  const e = enderecoEscolhido();
  botao.disabled = true;
  botao.textContent = "Criando pedido…";
  try {
    const pedido = await api("/api/checkout", {
      metodo: "POST",
      cabecalhos: { "Idempotency-Key": chaveIdem() },
      corpo: {
        nome: estado.nome, email: estado.email, cep: e.cep,
        logradouro: e.logradouro, numero: e.numero, complemento: e.complemento || "",
        bairro: e.bairro, cidade: e.cidade, uf: e.uf,
        itens: carrinho.itens().map((i) => ({ sku: i.sku, quantidade: i.qtd })),
      },
    });
    botao.textContent = "Abrindo pagamento…";
    try {
      await api(`/api/orders/${encodeURIComponent(pedido.number)}/payments`, {
        metodo: "POST", corpo: estado.metodo === "pix" ? { metodo: "pix" } : { metodo: "card", card_token: estado.token },
      });
    } catch (erro) {
      // Pedido criado; a cobrança pode ser refeita na página do pedido.
      sessionStorage.setItem("drop_aviso_pagamento", erro.message);
    }
    carrinho.limpar();
    sessionStorage.removeItem("drop_idem");
    location.href = `/pedido.html?n=${encodeURIComponent(pedido.number)}`;
  } catch (erro) {
    $("erro-final").innerHTML = `<p class="aviso erro">${esc(erro.message)}</p>`;
    if (erro.status === 409) $("erro-final").innerHTML += '<p><a class="link-cta" href="/carrinho.html">Ajustar a sacola</a></p>';
    if (erro.status === 400 && /Idempotency/.test(erro.message)) sessionStorage.removeItem("drop_idem");
    botao.disabled = false;
    botao.textContent = "Confirmar e pagar";
  }
}

try {
  estado.enderecos = await api("/api/me/addresses");
  estado.enderecoId = estado.enderecos.find((x) => x.padrao)?.id ?? (estado.enderecos[0]?.id || "novo");
} catch { estado.enderecoId = "novo"; }
render();
