// Página do pedido: pagamento (Pix ou cartão), resultado e rastreio.
import { api } from "/static/js/api.js";
import { exigirLogin, parar } from "/static/js/auth.js";
import { montarRastreio } from "/static/js/rastreio.js";
import { iniciarPagina, toast } from "/static/js/ui.js";
import { STATUS, dataHora, esc, param, pill, reais } from "/static/js/util.js";

await iniciarPagina();
if (!(await exigirLogin())) await parar();

const $ = (id) => document.getElementById(id);
const numero = param("n");
const TOKENS = [
  ["tok_aprovado", "4242 •••• 4242 — aprovado"],
  ["tok_recusado", "4000 •••• 0002 — recusado pelo emissor"],
  ["tok_sem_saldo", "4000 •••• 9995 — saldo insuficiente"],
  ["tok_antifraude", "4100 •••• 0019 — barrado no antifraude"],
];
let pedido;
let demo = false;
let metodo = "pix";
let token = "tok_aprovado";
let timer = null;
let poll = null;
let rastreioMontado = false;
let enviando = false;
let protocolo = "";

/** Desistência (CDC art. 49): cancelar antes de pagar, ou desistir até 7 dias da entrega. */
function desistencia() {
  if (!pedido.pode_desistir) return "";
  if (pedido.status === "pending") {
    return `<p style="margin-top:24px"><button class="btn btn-sec" type="button" id="desistir">Cancelar pedido</button>
      <small class="texto-2" style="display:block;margin-top:8px">Desistiu? Cancele e as peças voltam para a vitrine. Nada é cobrado.</small></p>`;
  }
  const ate = pedido.desistir_ate ? dataHora(pedido.desistir_ate) : "";
  return `<div class="aviso" style="margin-top:24px"><b>Direito de arrependimento.</b> Você pode desistir desta compra${ate ? ` até ${ate}` : ""} (7 dias após a entrega) e receber o valor de volta.
    <a href="/trocas.html" style="text-decoration:underline">Como funciona</a>.
    <p style="margin-top:12px"><button class="btn btn-sec" type="button" id="desistir">Desistir da compra</button></p></div>`;
}

// Um "QR" desenhado a partir do copia-e-cola: tem a cara de um, sem ser
// escaneável — a loja é de demonstração e não cobra ninguém.
function qr(texto) {
  let h = 2166136261;
  const bits = [];
  for (let i = 0; i < 625; i++) { h ^= texto.charCodeAt(i % texto.length) + i; h = Math.imul(h, 16777619); bits.push((h >>> 7) & 1); }
  const fixo = (x, y) => (x < 8 && y < 8) || (x > 16 && y < 8) || (x < 8 && y > 16);
  let r = "";
  for (let y = 0; y < 25; y++) for (let x = 0; x < 25; x++) if (!fixo(x, y) && bits[y * 25 + x]) r += `<rect x="${x}" y="${y}" width="1" height="1"/>`;
  const olho = (x, y) => `<rect x="${x}" y="${y}" width="7" height="7"/><rect x="${x + 1}" y="${y + 1}" width="5" height="5" fill="#fff"/><rect x="${x + 2}" y="${y + 2}" width="3" height="3"/>`;
  return `<svg class="qr" viewBox="0 0 25 25" shape-rendering="crispEdges" fill="#0D0D0D" role="img" aria-label="QR Code Pix ilustrativo">${r}${olho(0, 0)}${olho(18, 0)}${olho(0, 18)}</svg>`;
}

function resumo() {
  const e = pedido.endereco;
  $("resumo").innerHTML = `
    <h2>Resumo</h2>
    ${pedido.items.map((i) => `<div class="resumo-linha"><span>${i.quantity}× ${esc(i.name)}<br><small class="texto-2">${esc(i.color)} · ${esc(i.size)}</small></span><span class="preco">${reais(i.total)}</span></div>`).join("")}
    <div class="resumo-linha" style="border-top:1px solid var(--linha);margin-top:8px;padding-top:12px"><span>Subtotal</span><span class="preco">${reais(pedido.subtotal)}</span></div>
    <div class="resumo-linha"><span>Frete</span><span class="preco">${Number(pedido.shipping) === 0 ? "Grátis" : reais(pedido.shipping)}</span></div>
    <div class="resumo-linha total"><span>Total</span><span class="preco">${reais(pedido.total)}</span></div>
    ${e ? `<div style="margin-top:24px;font-size:14px"><span class="eyebrow" style="margin-bottom:6px">Entregar para</span><br><b>${esc(pedido.payer_name)}</b><br>${esc(e.linha_1)}<br>${esc(e.linha_2)}</div>` : ""}
    <p class="texto-2" style="font-size:13px;margin-top:16px">Feito em ${dataHora(pedido.created_at)}</p>`;
}

function cronometro() {
  clearInterval(timer);
  const el = $("crono");
  const ate = pedido.reserved_until && new Date(pedido.reserved_until).getTime();
  if (!el || !ate) return;
  const tick = () => {
    const s = Math.max(0, Math.round((ate - Date.now()) / 1000));
    el.textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    if (s === 0) { clearInterval(timer); carregar(); }
  };
  tick();
  timer = setInterval(tick, 1000);
}

function pagamento() {
  const el = $("pagamento");
  const ultimo = pedido.payments.at(-1);
  const pix = pedido.payments.find((p) => p.method === "pix" && p.status === "pending");
  const aviso = sessionStorage.getItem("drop_aviso_pagamento");
  sessionStorage.removeItem("drop_aviso_pagamento");

  if (pedido.status === "pending") {
    if (pix) {
      el.innerHTML = `
        <h2 style="font-size:40px;margin-bottom:24px">Pague com Pix</h2>
        <div class="pix">${qr(pix.qr_payload || pedido.number)}
          <div><span class="eyebrow" style="margin-bottom:4px">Reserva expira em</span><div class="cronometro" id="crono">--:--</div>
            <p class="texto-2" style="font-size:14px;margin-top:12px">No app do seu banco, escolha Pix copia-e-cola e cole o código.</p>
            <div class="copia" id="copia">${esc(pix.qr_payload)}</div>
            <button class="btn btn-sec" type="button" id="copiar" style="margin-top:12px">Copiar código</button></div>
        </div>
        ${demo ? `<div class="demo"><b>Ambiente de demonstração</b>
          <p class="texto-2" style="font-size:14px;margin:6px 0 16px">Nenhum banco vai pagar este Pix. O botão dispara o mesmo evento que o banco enviaria ao webhook da loja.</p>
          <div style="display:flex;gap:12px;flex-wrap:wrap"><button class="btn" type="button" id="simular">Simular pagamento aprovado</button>
          <button class="btn btn-sec" type="button" id="expirar">Simular Pix vencido</button></div></div>` : ""}
        ${desistencia()}`;
      cronometro();
      return;
    }
    const recusa = ultimo?.status === "declined" ? `<p class="aviso erro">Pagamento recusado: ${esc(ultimo.message)}. Tente outro cartão ou pague com Pix.</p>` : "";
    el.innerHTML = `
      <h2 style="font-size:40px;margin-bottom:24px">Pagamento</h2>
      ${aviso ? `<p class="aviso erro">${esc(aviso)}</p>` : ""}${recusa}
      <div class="opcoes" role="radiogroup" aria-label="Forma de pagamento">
        <label class="opcao"><input type="radio" name="metodo" value="pix" ${metodo === "pix" ? "checked" : ""}><span><b>Pix</b><small>QR Code com reserva de 15 minutos.</small></span></label>
        <label class="opcao"><input type="radio" name="metodo" value="card" ${metodo === "card" ? "checked" : ""}><span><b>Cartão de crédito</b><small>Resposta na hora.</small></span></label>
      </div>
      ${metodo === "card" ? `<div class="campo"><label for="token">Cartão de teste</label><select id="token">${TOKENS.map(([t, r]) => `<option value="${t}" ${t === token ? "selected" : ""}>${r}</option>`).join("")}</select></div>` : ""}
      <div style="display:flex;justify-content:space-between;align-items:end;gap:16px;flex-wrap:wrap">
        <div><span class="eyebrow" style="margin-bottom:4px">Reserva expira em</span><div class="cronometro" id="crono">--:--</div></div>
        <button class="btn" type="button" id="pagar">${metodo === "pix" ? "Gerar Pix" : "Pagar"} ${reais(pedido.total)}</button>
      </div>
      ${desistencia()}`;
    cronometro();
    return;
  }

  clearInterval(timer);
  const textos = {
    paid: ["Pagamento aprovado.", "Recebemos o pagamento e sua encomenda já saiu do ateliê em Zurique."],
    shipped: ["Pedido a caminho.", "Sua encomenda está em trânsito."],
    delivered: ["Pedido entregue.", "Boas descidas."],
    expired: ["A reserva expirou.", "O prazo de pagamento passou e as peças voltaram para a vitrine."],
    canceled: ["Pedido cancelado.", pedido.payments.some((p) => p.status === "refunded") ? "Você desistiu da compra e o valor foi estornado (simulado)." : "Este pedido foi cancelado. Nada foi cobrado."],
  };
  const [t, d] = textos[pedido.status] || [STATUS[pedido.status], ""];
  const pago = ["paid", "shipped", "delivered"].includes(pedido.status);
  el.innerHTML = `
    <h2 style="font-size:40px;margin-bottom:12px">${t}</h2><p class="texto-2">${d}</p>
    ${pago ? `<p class="aviso">Este pedido rendeu <b>+${Math.floor(Number(pedido.total) / 10).toLocaleString("pt-BR")} pontos</b> no <a href="/conta/clube.html" style="text-decoration:underline">DROP Clube</a>.</p>` : ""}
    ${pago ? `<p class="aviso ok">Comprovante ${pedido.receipt_sent_at ? `enviado para <b>${esc(pedido.payer_email)}</b> em ${dataHora(pedido.receipt_sent_at)}` : "sendo enviado"}. ${ultimo ? `Pago com ${ultimo.method === "pix" ? "Pix" : "cartão"}.` : ""}</p>` : '<a class="btn" href="/colecao.html">Voltar às coleções</a>'}
    ${protocolo ? `<p class="aviso ok" role="status">Desistência registrada. Protocolo <b>${esc(protocolo)}</b>. ${pedido.payments.some((p) => p.status === "refunded") ? "O valor foi estornado." : "Nada foi cobrado."} A confirmação foi enviada por e-mail.</p>` : ""}
    ${desistencia()}`;
  if (pago && !rastreioMontado) {
    rastreioMontado = true;
    $("rastreio-caixa").classList.remove("oculto");
    montarRastreio($("rastreio"), pedido.number);
  }
}

function render() {
  $("numero").textContent = pedido.number;
  $("status-pedido").innerHTML = `Pedido · ${pill(pedido.status)}`;
  document.title = `Pedido ${pedido.number} — DROP`;
  resumo();
  pagamento();
}

async function carregar() {
  try {
    pedido = await api(`/api/orders/${encodeURIComponent(numero)}`);
    render();
    clearInterval(poll);
    if (pedido.status === "pending") {
      poll = setInterval(async () => {
        const novo = await api(`/api/orders/${encodeURIComponent(numero)}`).catch(() => null);
        if (novo && (novo.status !== pedido.status || novo.payments.length !== pedido.payments.length)) { pedido = novo; render(); }
        if (novo && novo.status !== "pending") clearInterval(poll);
      }, 4000);
    }
  } catch (e) {
    $("numero").textContent = "Pedido não encontrado";
    $("pagamento").innerHTML = `<p class="texto-2">${esc(e.message)}</p><a class="btn" href="/conta/pedidos.html">Meus pedidos</a>`;
    $("resumo").classList.add("oculto");
  }
}

$("pagamento").addEventListener("change", (e) => {
  if (e.target.name === "metodo") { metodo = e.target.value; pagamento(); }
  if (e.target.id === "token") token = e.target.value;
});
$("pagamento").addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b || enviando) return;
  if (b.id === "copiar") {
    await navigator.clipboard?.writeText($("copia").textContent).catch(() => {});
    toast("Código Pix copiado.");
    return;
  }
  if (b.id === "desistir") {
    const pendente = pedido.status === "pending";
    if (!confirm(pendente ? "Cancelar este pedido? As peças voltam para a vitrine." : "Desistir desta compra? O valor pago será estornado.")) return;
    enviando = true; b.disabled = true;
    try {
      const r = await api(`/api/orders/${encodeURIComponent(numero)}/desistir`, { metodo: "POST" });
      pedido = r.pedido; protocolo = r.protocolo;
      clearInterval(poll);
      render();
      toast(pendente ? "Pedido cancelado." : `Desistência registrada: ${r.protocolo}.`);
    } catch (err) {
      toast(err.message, true);
      b.disabled = false;
    } finally { enviando = false; }
    return;
  }
  if (!["pagar", "simular", "expirar"].includes(b.id)) return;
  enviando = true; b.disabled = true;
  try {
    if (b.id === "pagar") {
      pedido = await api(`/api/orders/${encodeURIComponent(numero)}/payments`, {
        metodo: "POST", corpo: metodo === "pix" ? { metodo: "pix" } : { metodo: "card", card_token: token },
      });
      render();
    } else {
      b.textContent = "Enviando evento ao webhook…";
      await api(`/api/orders/${encodeURIComponent(numero)}/simulate?desfecho=${b.id === "simular" ? "approved" : "expired"}`, { metodo: "POST" });
      await carregar();
    }
  } catch (err) {
    toast(err.message, true);
    b.disabled = false;
  } finally { enviando = false; }
});

demo = (await api("/api/config").catch(() => ({}))).demo_pagamentos === true;
await carregar();
