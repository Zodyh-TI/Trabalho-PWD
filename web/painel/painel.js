// DROP — painel administrativo, servido pela própria loja em /painel/.
// Mesma origem: a sessão é a da loja (api.js) e o acesso é conferido por
// exigirAdmin. A proteção de verdade é a do servidor (403 em /api/painel/*).

import { aplicarPreferencias } from "/static/js/movimento.js";
import { api, baixar, sessao } from "/static/js/api.js";
import { exigirAdmin } from "/static/js/auth.js";
import { STATUS, dataHora, esc, pill, reais } from "/static/js/util.js";
import { toast } from "/static/js/ui.js";
import { destruirGraficos, disponivel as temGraficos, graficoBarras, graficoSerie } from "/painel/graficos.js";

aplicarPreferencias();

const tela = document.getElementById("conteudo");
const NUM = new Intl.NumberFormat("pt-BR");
const num = (v) => NUM.format(Number(v));
const dia = (iso) => (iso ? new Date(iso).toLocaleDateString("pt-BR") : "—");
const quando = (iso) => (iso ? dataHora(iso) : "—");
const etiqueta = (classe, texto) => `<span class="pill ${esc(classe)}">${esc(texto)}</span>`;
const SIT_ESTOQUE = { normal: "Normal", baixo: "Baixo", zerado: "Zerado" };
const PAGAMENTO = { pix: "Pix", card: "Cartão" };
const SIT_PAGAMENTO = { pending: "Pendente", approved: "Aprovado", declined: "Recusado", expired: "Expirado", refunded: "Estornado" };

// ------------------------------------------------------------- utilidades UI
const esqLinhas = (n = 8) => `<div aria-hidden="true">${Array.from({ length: n }, () => '<div class="esqueleto esq-linha"></div>').join("")}</div>`;
const esqTela = () => `
  <div aria-hidden="true">
    <div class="esqueleto esq-titulo"></div>
    <div class="esq-kpis">${'<div class="esqueleto"></div>'.repeat(4)}</div>
    <div class="esqueleto esq-bloco"></div>
  </div><span class="so-leitor">Carregando…</span>`;
const vazio = (titulo, texto) => `<div class="vazio"><h2>${esc(titulo)}</h2><p>${esc(texto)}</p></div>`;
const vazioMini = (titulo, texto = "") => `<div class="vazio-mini"><span class="serifa">${esc(titulo)}</span>${esc(texto)}</div>`;
const erroHtml = (msg) => `<div class="aviso erro" role="alert">${esc(msg)}</div>`;

function debounce(f, ms = 280) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => f(...a), ms); };
}

/** Período compartilhado entre visão geral e relatórios. */
const FAIXAS = [["hoje", "Hoje"], ["7d", "7 dias"], ["30d", "30 dias"], ["3m", "3 meses"], ["6m", "6 meses"], ["1a", "1 ano"]];
let faixa = "30d";
const segmentado = (id, rotulo, opcoes, atual) => `
  <div class="seg" id="${id}" role="group" aria-label="${esc(rotulo)}">
    ${opcoes.map(([k, t]) => `<button type="button" data-v="${k}" aria-pressed="${k === atual}">${t}</button>`).join("")}
  </div>`;
function ligarSegmentado(raiz, id, aoEscolher) {
  const el = raiz.querySelector(`#${id}`);
  el.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-v]");
    if (!b || b.getAttribute("aria-pressed") === "true") return;
    el.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    aoEscolher(b.dataset.v);
  });
}

// --------------------------------------------------------------------- gaveta
let gaveta = null;
let veu = null;
let focoAnterior = null;

function abrirGaveta({ eyebrow = "", titulo, corpo = esqLinhas(6) }) {
  fecharGaveta(true);
  focoAnterior = document.activeElement;
  veu = Object.assign(document.createElement("div"), { className: "veu" });
  gaveta = document.createElement("aside");
  gaveta.className = "gaveta dir";
  gaveta.setAttribute("role", "dialog");
  gaveta.setAttribute("aria-modal", "true");
  gaveta.setAttribute("aria-labelledby", "gaveta-titulo");
  gaveta.innerHTML = `
    <div class="gaveta-topo">
      <div>${eyebrow ? `<span class="eyebrow">${esc(eyebrow)}</span>` : ""}<h2 id="gaveta-titulo">${esc(titulo)}</h2></div>
      <button class="fechar" type="button">Fechar</button>
    </div>
    <div class="gaveta-corpo">${corpo}</div>`;
  document.body.append(veu, gaveta);
  veu.onclick = () => fecharGaveta();
  gaveta.querySelector(".fechar").onclick = () => fecharGaveta();
  document.body.style.overflow = "hidden";
  requestAnimationFrame(() => { veu?.classList.add("visivel"); gaveta?.classList.add("aberta"); });
  gaveta.querySelector(".fechar").focus();
  return gaveta;
}
const corpoGaveta = () => gaveta?.querySelector(".gaveta-corpo");

function fecharGaveta(imediato = false) {
  if (!gaveta) return;
  const g = gaveta, v = veu;
  gaveta = null; veu = null;
  g.classList.remove("aberta"); v.classList.remove("visivel");
  document.body.style.overflow = "";
  const semMov = imediato || document.documentElement.classList.contains("sem-movimento");
  setTimeout(() => { g.remove(); v.remove(); }, semMov ? 0 : 400);
  if (!imediato) focoAnterior?.focus?.();
}

addEventListener("keydown", (e) => {
  if (!gaveta) return;
  if (e.key === "Escape") { e.preventDefault(); fecharGaveta(); return; }
  if (e.key === "Tab") { // mantém o foco dentro da gaveta
    const f = [...gaveta.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])')];
    if (!f.length) return;
    const [pri, ult] = [f[0], f[f.length - 1]];
    if (e.shiftKey && document.activeElement === pri) { e.preventDefault(); ult.focus(); }
    else if (!e.shiftKey && document.activeElement === ult) { e.preventDefault(); pri.focus(); }
  }
});

// ----------------------------------------------------------------- relatórios
async function baixarCsv(tipo, botao) {
  if (botao) { botao.disabled = true; botao.classList.add("carregando"); }
  try {
    await baixar(`/api/painel/relatorios/${encodeURIComponent(tipo)}.csv?faixa=${faixa}`, `drop-${tipo}-${faixa}.csv`);
    toast("Relatório baixado.");
  } catch (e) {
    toast(e.message || "Não foi possível baixar o relatório.", true);
  } finally {
    if (botao) { botao.disabled = false; botao.classList.remove("carregando"); }
  }
}
function ligarCsv(raiz) {
  raiz.querySelectorAll("[data-csv]").forEach((b) => { b.onclick = () => baixarCsv(b.dataset.csv, b); });
}

// ------------------------------------------------------------------- roteador
const telas = {};
let geracao = 0; // descarta respostas de uma tela que já foi trocada
const vigente = (g) => g === geracao;

function rotaAtual() {
  const [rota, ...resto] = location.hash.replace(/^#/, "").split("/");
  return { rota: telas[rota] ? rota : "visao", arg: decodeURIComponent(resto.join("/") || "") };
}

async function rotear() {
  const { rota, arg } = rotaAtual();
  const g = ++geracao;
  destruirGraficos();
  fecharGaveta(true);
  document.querySelectorAll("[data-rota]").forEach((a) => {
    if (a.dataset.rota === rota) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  fecharMenu();
  tela.setAttribute("aria-busy", "true");
  tela.innerHTML = esqTela();
  document.title = `${document.querySelector(`[data-rota="${rota}"]`)?.firstChild.textContent.trim() || "Painel"} — Painel DROP`;
  try {
    await telas[rota](g, arg);
  } catch (e) {
    if (vigente(g) && e.status !== 401) tela.innerHTML = erroHtml(e.message || "Não foi possível carregar esta tela.");
  } finally {
    if (vigente(g)) tela.setAttribute("aria-busy", "false");
  }
}

// --------------------------------------------------------------- visão geral
telas.visao = async (g) => {
  tela.innerHTML = `
    <div class="cab">
      <div><span class="eyebrow">Operação</span><h1>Visão geral</h1><p id="periodo-txt">&nbsp;</p></div>
      <div class="acoes">${segmentado("faixa", "Período", FAIXAS, faixa)}</div>
    </div>
    <div id="corpo-visao">${esqTela()}</div>`;
  ligarSegmentado(tela, "faixa", (v) => { faixa = v; carregarVisao(++geracao); });
  await carregarVisao(g);
};

async function carregarVisao(g) {
  const corpo = tela.querySelector("#corpo-visao");
  destruirGraficos();
  corpo.innerHTML = esqTela();
  tela.setAttribute("aria-busy", "true");
  const q = `faixa=${faixa}`;
  let dados;
  try {
    dados = await Promise.all([
      api(`/api/painel/resumo?${q}`),
      api(`/api/painel/serie?${q}`),
      api(`/api/painel/mais-vendidos?${q}&limite=8`),
      api(`/api/painel/categorias?${q}&limite=10`),
      api("/api/painel/alertas?limite=12"),
    ]);
  } catch (e) {
    if (vigente(g)) { corpo.innerHTML = erroHtml(e.message); tela.setAttribute("aria-busy", "false"); }
    return;
  }
  if (!vigente(g)) return;
  const [resumo, serie, top, cats, alertas] = dados;
  tela.setAttribute("aria-busy", "false");
  tela.querySelector("#periodo-txt").textContent = `${resumo.periodo} · ${dia(resumo.de)} a ${dia(resumo.ate)}`;

  const v = resumo.variacao_percentual;
  const variacao = v === null || v === undefined
    ? "sem base de comparação"
    : `<span class="${v >= 0 ? "sobe" : "desce"}">${v >= 0 ? "▲" : "▼"} ${Math.abs(v).toFixed(1).replace(".", ",")}%</span> vs. período anterior`;
  const criticos = resumo.estoque_baixo + resumo.sem_estoque;
  const graf = temGraficos();

  corpo.innerHTML = `
    <section class="kpis" aria-label="Indicadores do período">
      <div class="kpi"><span class="rot">Faturamento</span><span class="val">${reais(resumo.faturamento)}</span><span class="det">${variacao}</span></div>
      <div class="kpi"><span class="rot">Vendas</span><span class="val">${num(resumo.vendas)}</span><span class="det">pedidos pagos</span></div>
      <div class="kpi"><span class="rot">Ticket médio</span><span class="val">${reais(resumo.ticket_medio)}</span><span class="det">por pedido</span></div>
      <div class="kpi"><span class="rot">Peças vendidas</span><span class="val">${num(resumo.produtos_vendidos)}</span><span class="det">unidades</span></div>
      <div class="kpi"><span class="rot">Clientes</span><span class="val">${num(resumo.clientes)}</span><span class="det">compraram no período</span></div>
      <div class="kpi ${resumo.pedidos_pendentes ? "aviso" : ""}"><span class="rot">Aguardando pagamento</span><span class="val">${num(resumo.pedidos_pendentes)}</span><span class="det">com estoque reservado</span></div>
      <div class="kpi"><span class="rot">Variantes com estoque</span><span class="val">${num(resumo.produtos_em_estoque)}</span><span class="det">SKUs vendáveis</span></div>
      <div class="kpi ${criticos ? "alerta" : "ok"}"><span class="rot">Estoque baixo / zerado</span><span class="val">${num(resumo.estoque_baixo)} / ${num(resumo.sem_estoque)}</span><span class="det"><a href="#estoque">Ver estoque</a></span></div>
    </section>

    <div class="grade-2">
      <section class="bloco" aria-labelledby="t-serie">
        <h2 id="t-serie">Faturamento <small>por ${esc(serie.balde)} · ${reais(serie.total)} em ${num(serie.vendas)} ${serie.vendas === 1 ? "venda" : "vendas"}</small></h2>
        ${serie.pontos.length && graf
          ? `<div class="grafico"><canvas id="g-serie" role="img" aria-label="Gráfico de linha: faturamento e vendas por ${esc(serie.balde)} no período"></canvas></div>`
          : serie.pontos.length ? tabelaSerie(serie) : vazioMini("Sem vendas no período.", "Experimente um período maior.")}
      </section>
      <section class="bloco" aria-labelledby="t-alertas">
        <h2 id="t-alertas">Alertas de estoque <small><a href="#estoque">Ver tudo</a></small></h2>
        ${alertas.length ? `<ul class="alertas">${alertas.map((a) => `
          <li><span>${esc(a.produto)}<span class="sub">${esc(a.cor)} · ${esc(a.medida)}</span></span>
          <span class="num" title="Disponível / mínimo">${num(a.disponivel)} / ${num(a.minimo)}</span>
          ${etiqueta(a.situacao, SIT_ESTOQUE[a.situacao] || a.situacao)}</li>`).join("")}</ul>`
          : vazioMini("Tudo em ordem.", "Nenhuma variante abaixo do mínimo.")}
      </section>
    </div>

    <div class="grade-2 iguais">
      <section class="bloco" aria-labelledby="t-top">
        <h2 id="t-top">Mais vendidos <small>por faturamento</small></h2>
        ${top.length ? `${graf ? `<div class="grafico baixo"><canvas id="g-top" role="img" aria-label="Gráfico de barras: produtos mais vendidos por faturamento"></canvas></div>` : ""}${ranking(top)}`
          : vazioMini("Nada vendido no período.")}
      </section>
      <section class="bloco" aria-labelledby="t-cat">
        <h2 id="t-cat">Por modalidade</h2>
        ${cats.length ? `${graf ? `<div class="grafico baixo"><canvas id="g-cat" role="img" aria-label="Gráfico de barras: faturamento por modalidade"></canvas></div>` : ""}${ranking(cats)}`
          : vazioMini("Nada vendido no período.")}
      </section>
    </div>`;

  const c1 = corpo.querySelector("#g-serie");
  if (c1) graficoSerie(c1, serie);
  const c2 = corpo.querySelector("#g-top");
  if (c2) graficoBarras(c2, top);
  const c3 = corpo.querySelector("#g-cat");
  if (c3) graficoBarras(c3, cats, { cor: "verde" });
}

const ranking = (lista) => `
  <ol class="ranking" style="margin-top:16px">${lista.map((r) => `
    <li><span class="nome" title="${esc(r.rotulo)}">${esc(r.rotulo)}</span>
    <span class="num">${reais(r.faturamento)}<small>${num(r.quantidade)} un.</small></span></li>`).join("")}</ol>`;

const tabelaSerie = (serie) => `
  <div class="tabela-env"><table class="tabela"><caption class="so-leitor">Faturamento por ${esc(serie.balde)}</caption>
    <thead><tr><th scope="col">Período</th><th scope="col" class="num">Faturamento</th><th scope="col" class="num">Vendas</th></tr></thead>
    <tbody>${serie.pontos.map((p) => `<tr><td>${esc(p.rotulo)}</td><td class="num">${reais(p.faturamento)}</td><td class="num">${num(p.vendas)}</td></tr>`).join("")}</tbody></table></div>`;

// --------------------------------------------------------------------- vendas
telas.vendas = async (g) => {
  const filtro = { busca: "", situacao: "", metodo: "" };
  tela.innerHTML = `
    <div class="cab">
      <div><span class="eyebrow">Pedidos</span><h1>Vendas</h1><p>Todos os pedidos, do mais novo ao mais antigo.</p></div>
      <div class="acoes"><button class="btn btn-sec" type="button" data-csv="vendas">Exportar CSV</button></div>
    </div>
    <form class="filtros" role="search">
      <div class="campo"><label for="f-busca">Buscar</label><input type="search" id="f-busca" placeholder="Cliente, e-mail ou nº do pedido" autocomplete="off"></div>
      <div class="campo"><label for="f-situacao">Situação</label><select id="f-situacao"><option value="">Todas</option>${Object.entries(STATUS).map(([k, t]) => `<option value="${k}">${esc(t)}</option>`).join("")}</select></div>
      <div class="campo"><label for="f-metodo">Pagamento</label><select id="f-metodo"><option value="">Pix e cartão</option><option value="pix">Pix</option><option value="card">Cartão</option></select></div>
    </form>
    <div id="tab">${esqLinhas()}</div>`;
  ligarCsv(tela);
  const alvo = tela.querySelector("#tab");

  async function carregar() {
    const p = new URLSearchParams({ limite: "300" });
    Object.entries(filtro).forEach(([k, v]) => v && p.set(k, v));
    alvo.setAttribute("aria-busy", "true");
    let linhas;
    try { linhas = await api(`/api/painel/vendas?${p}`); } catch (e) { if (vigente(g)) alvo.innerHTML = erroHtml(e.message); return; } finally { alvo.setAttribute("aria-busy", "false"); }
    if (!vigente(g)) return;
    const filtrado = filtro.busca || filtro.situacao || filtro.metodo;
    alvo.innerHTML = linhas.length ? `
      <div class="tabela-env"><table class="tabela"><caption class="so-leitor">Vendas</caption>
        <thead><tr><th scope="col">Pedido</th><th scope="col">Cliente</th><th scope="col">Data</th><th scope="col" class="num">Peças</th><th scope="col">Pagamento</th><th scope="col">Situação</th><th scope="col" class="num">Total</th></tr></thead>
        <tbody>${linhas.map((l) => `
          <tr><td><button type="button" class="linha-btn" data-n="${esc(l.numero)}" aria-haspopup="dialog">${esc(l.numero)}</button></td>
          <td>${esc(l.cliente)}<span class="sub">${esc(l.email)}${l.tem_conta ? " · com conta" : ""}</span></td>
          <td class="num">${quando(l.data)}</td><td class="num">${num(l.pecas)}</td>
          <td>${PAGAMENTO[l.forma_de_pagamento] || "—"}</td><td>${pill(l.situacao)}</td>
          <td class="num"><b>${reais(l.total)}</b></td></tr>`).join("")}</tbody></table></div>
      <p class="contagem">${num(linhas.length)} ${linhas.length === 1 ? "pedido" : "pedidos"}${linhas.length >= 300 ? " (mostrando os 300 mais recentes)" : ""}.</p>`
      : vazio(filtrado ? "Nenhum pedido com esses filtros." : "Ainda não há pedidos.", filtrado ? "Ajuste a busca ou limpe os filtros." : "Quando a primeira venda acontecer, ela aparece aqui.");
  }

  tela.querySelector("#f-busca").addEventListener("input", debounce((e) => { filtro.busca = e.target.value.trim(); carregar(); }));
  tela.querySelector("#f-situacao").onchange = (e) => { filtro.situacao = e.target.value; carregar(); };
  tela.querySelector("#f-metodo").onchange = (e) => { filtro.metodo = e.target.value; carregar(); };
  alvo.onclick = (e) => { const b = e.target.closest("button[data-n]"); if (b) detalheVenda(b.dataset.n); };
  await carregar();
};

async function detalheVenda(numero) {
  abrirGaveta({ eyebrow: "Pedido", titulo: numero });
  try {
    const v = await api(`/api/painel/vendas/${encodeURIComponent(numero)}`);
    const c = corpoGaveta(); if (!c) return;
    c.innerHTML = `
      ${pill(v.situacao)}
      <dl class="dados">
        <dt>Cliente</dt><dd>${esc(v.cliente)}<br><span class="texto-2">${esc(v.email)} · ${v.tem_conta ? "com conta" : "convidado"}</span></dd>
        <dt>Data</dt><dd>${quando(v.data)}</dd>
        <dt>Entrega</dt><dd>${v.endereco ? `${esc(v.endereco.linha_1)}<br>${esc(v.endereco.linha_2)}` : "—"}</dd>
        <dt>Rastreio</dt><dd>${v.codigo_de_rastreio ? `<a href="/rastreio.html?n=${encodeURIComponent(v.numero)}" target="_blank" rel="noopener">${esc(v.codigo_de_rastreio)}</a>` : "—"}</dd>
        <dt>Comprovante</dt><dd>${v.comprovante_em ? quando(v.comprovante_em) : "não enviado"}</dd>
      </dl>
      <h3>Itens</h3>
      <table class="tabela compacta"><caption class="so-leitor">Itens do pedido</caption>
        <thead><tr><th scope="col">Item</th><th scope="col" class="num">Qtd</th><th scope="col" class="num">Total</th></tr></thead>
        <tbody>${v.itens.map((i) => `<tr><td>${esc(i.name)}<span class="sub">${esc(i.sku)} · ${esc(i.color)} · ${esc(i.size)}</span></td><td class="num">${num(i.quantity)}</td><td class="num">${reais(i.total)}</td></tr>`).join("")}</tbody>
        <tfoot>
          <tr><td>Subtotal</td><td></td><td class="num">${reais(v.subtotal)}</td></tr>
          <tr><td>Frete</td><td></td><td class="num">${reais(v.frete)}</td></tr>
          ${Number(v.desconto) ? `<tr><td>Desconto</td><td></td><td class="num">− ${reais(v.desconto)}</td></tr>` : ""}
          <tr><td>Total</td><td></td><td class="num">${reais(v.total)}</td></tr>
        </tfoot>
      </table>
      <h3>Pagamentos</h3>
      ${v.pagamentos.length ? v.pagamentos.map((p) => `
        <div class="pagamento"><span>${PAGAMENTO[p.method] || esc(p.method)} · ${reais(p.amount)}<span class="sub texto-2" style="display:block;font-size:12px">${esc(p.message)}</span></span>
        ${etiqueta(p.status, SIT_PAGAMENTO[p.status] || p.status)}</div>`).join("")
        : '<p class="texto-2">Nenhuma cobrança aberta.</p>'}`;
  } catch (e) {
    const c = corpoGaveta(); if (c) c.innerHTML = erroHtml(e.message);
  }
}

// -------------------------------------------------------------------- estoque
telas.estoque = async (g, arg) => {
  let situacao = "todos";
  let busca = arg || "";
  let itens = [];
  tela.innerHTML = `
    <div class="cab">
      <div><span class="eyebrow">Operação</span><h1>Estoque</h1><p>Saldo derivado do ledger: cada lançamento fica registrado, nada é sobrescrito.</p></div>
      <div class="acoes"><button class="btn btn-sec" type="button" data-csv="estoque">Exportar CSV</button></div>
    </div>
    <section class="kpis" id="contagem" aria-label="Resumo do estoque"><div class="kpi"><div class="esqueleto esq-linha"></div></div></section>
    <form class="filtros" role="search">
      <div class="campo"><label for="f-busca">Buscar</label><input type="search" id="f-busca" placeholder="Produto ou SKU" autocomplete="off" value="${esc(busca)}"></div>
      <div class="campo-seg"><span id="rot-sit">Situação</span>
        ${segmentado("f-sit", "Situação do estoque", [["todos", "Todos"], ["disponivel", "Disponível"], ["baixo", "Baixo"], ["zerado", "Zerado"]], situacao)}</div>
    </form>
    <div id="tab">${esqLinhas()}</div>`;
  ligarCsv(tela);
  const alvo = tela.querySelector("#tab");

  async function carregar() {
    const p = new URLSearchParams({ situacao, busca, limite: "500" });
    alvo.setAttribute("aria-busy", "true");
    let d;
    try { d = await api(`/api/painel/estoque?${p}`); } catch (e) { if (vigente(g)) alvo.innerHTML = erroHtml(e.message); return; } finally { alvo.setAttribute("aria-busy", "false"); }
    if (!vigente(g)) return;
    itens = d.itens;
    tela.querySelector("#contagem").innerHTML = `
      <div class="kpi"><span class="rot">Variantes</span><span class="val">${num(d.total)}</span></div>
      <div class="kpi ok"><span class="rot">Normais</span><span class="val">${num(d.normais)}</span></div>
      <div class="kpi aviso"><span class="rot">Estoque baixo</span><span class="val">${num(d.baixos)}</span></div>
      <div class="kpi alerta"><span class="rot">Zeradas</span><span class="val">${num(d.zerados)}</span></div>`;
    alvo.innerHTML = itens.length ? `
      <div class="tabela-env"><table class="tabela"><caption class="so-leitor">Estoque por variante</caption>
        <thead><tr><th scope="col">Produto</th><th scope="col">SKU</th><th scope="col">Modalidade</th><th scope="col" class="num">Disponível</th><th scope="col" class="num">Reservado</th><th scope="col" class="num">Mínimo</th><th scope="col" class="num">Vendidos</th><th scope="col">Situação</th><th scope="col"><span class="so-leitor">Ações</span></th></tr></thead>
        <tbody>${itens.map((i, idx) => `
          <tr class="${i.situacao === "zerado" ? "em-alerta" : i.situacao === "baixo" ? "em-aviso" : ""}">
            <td>${esc(i.produto)}<span class="sub">${esc(i.cor)} · ${esc(i.medida)} · ${reais(i.preco)}${i.ativa ? "" : " · inativa"}</span></td>
            <td><code>${esc(i.sku)}</code></td><td>${esc(i.categoria)}</td>
            <td class="num"><b>${num(i.disponivel)}</b></td><td class="num">${num(i.reservado)}</td>
            <td class="num">${num(i.minimo)}${i.minimo_proprio === null ? '<span class="sub">padrão</span>' : ""}</td>
            <td class="num">${num(i.vendidos)}</td>
            <td>${etiqueta(i.situacao, SIT_ESTOQUE[i.situacao] || i.situacao)}</td>
            <td><button class="btn btn-sec mini" type="button" data-i="${idx}" aria-haspopup="dialog" aria-label="Movimentar ${esc(i.sku)}">Movimentar</button></td>
          </tr>`).join("")}</tbody></table></div>
      <p class="contagem">${num(itens.length)} de ${num(d.total)} variantes.</p>`
      : vazio("Nenhuma variante encontrada.", busca || situacao !== "todos" ? "Ajuste a busca ou escolha outra situação." : "Cadastre produtos para controlar o estoque.");
  }

  tela.querySelector("#f-busca").addEventListener("input", debounce((e) => { busca = e.target.value.trim(); carregar(); }));
  ligarSegmentado(tela, "f-sit", (v) => { situacao = v; carregar(); });
  alvo.onclick = (e) => { const b = e.target.closest("button[data-i]"); if (b) movimentar(itens[b.dataset.i], carregar); };
  await carregar();
};

function movimentar(item, aoSalvar) {
  abrirGaveta({
    eyebrow: item.sku,
    titulo: item.produto,
    corpo: `
      <p class="texto-2" style="margin:0">${esc(item.cor)} · ${esc(item.medida)} · ${esc(item.categoria)}</p>
      <div class="saldo">
        <div><span>Em mãos</span><b>${num(item.em_maos)}</b></div>
        <div><span>Reservado</span><b>${num(item.reservado)}</b></div>
        <div><span>Disponível</span><b>${num(item.disponivel)}</b></div>
        <div><span>Mínimo</span><b>${num(item.minimo)}</b></div>
      </div>
      <h3>Lançar movimento</h3>
      <form id="f-mov" novalidate>
        <div class="campo"><label for="m-tipo">Tipo</label>
          <select id="m-tipo" name="tipo"><option value="inbound">Entrada (recebimento de mercadoria)</option><option value="adjustment">Ajuste (inventário, perda, devolução)</option></select></div>
        <div class="campo"><label for="m-qtd">Quantidade</label>
          <input id="m-qtd" name="quantidade" type="number" step="1" required value="10" aria-describedby="m-qtd-ajuda" inputmode="numeric">
          <span class="ajuda" id="m-qtd-ajuda">Negativa só em ajuste.</span></div>
        <div class="campo"><label for="m-motivo">Motivo ou referência</label>
          <input id="m-motivo" name="motivo" maxlength="80" placeholder="NF 1234, contagem de inventário…"></div>
        <div id="e-mov"></div>
        <button class="btn" type="submit">Lançar movimento</button>
      </form>
      <h3>Estoque mínimo</h3>
      <form id="f-min" novalidate>
        <div class="campo"><label for="m-min">Avisar quando o disponível ficar em ou abaixo de</label>
          <input id="m-min" name="minimo" type="number" min="0" step="1" inputmode="numeric" value="${item.minimo_proprio ?? ""}" placeholder="padrão da loja (${item.minimo})" aria-describedby="m-min-ajuda">
          <span class="ajuda" id="m-min-ajuda">Deixe vazio para usar o padrão da loja.</span></div>
        <button class="btn btn-sec" type="submit">Salvar mínimo</button>
      </form>`,
  });
  const c = corpoGaveta();
  c.querySelector("#f-mov").onsubmit = async (e) => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target).entries());
    const qtd = Number(f.quantidade);
    const erro = c.querySelector("#e-mov");
    if (!Number.isInteger(qtd) || qtd === 0) { erro.innerHTML = erroHtml("Informe uma quantidade inteira diferente de zero."); return; }
    if (f.tipo === "inbound" && qtd < 0) { erro.innerHTML = erroHtml("Entrada precisa de quantidade positiva. Para baixar, use ajuste."); return; }
    const b = e.submitter || e.target.querySelector("button");
    b.disabled = true;
    try {
      await api(`/api/painel/variantes/${encodeURIComponent(item.sku)}/movimento`, { metodo: "POST", corpo: { tipo: f.tipo, quantidade: qtd, motivo: f.motivo || "" } });
      toast(`Movimento lançado em ${item.sku}.`);
      fecharGaveta(); aoSalvar();
      atualizarBadge();
    } catch (err) { erro.innerHTML = erroHtml(err.message); b.disabled = false; }
  };
  c.querySelector("#f-min").onsubmit = async (e) => {
    e.preventDefault();
    const v = new FormData(e.target).get("minimo");
    const b = e.submitter || e.target.querySelector("button");
    b.disabled = true;
    try {
      await api(`/api/painel/variantes/${encodeURIComponent(item.sku)}/minimo`, { metodo: "PUT", corpo: { minimo: v === "" ? null : Number(v) } });
      toast("Estoque mínimo atualizado.");
      fecharGaveta(); aoSalvar();
      atualizarBadge();
    } catch (err) { toast(err.message, true); b.disabled = false; }
  };
}

// ------------------------------------------------------------------- produtos
telas.produtos = async (g) => {
  let busca = "", situacao = "todos", itens = [];
  tela.innerHTML = `
    <div class="cab">
      <div><span class="eyebrow">Catálogo</span><h1>Produtos</h1><p>Preço, promoção e vitrine. O que muda aqui aparece na loja na hora.</p></div>
    </div>
    <form class="filtros" role="search">
      <div class="campo"><label for="f-busca">Buscar</label><input type="search" id="f-busca" placeholder="Nome ou slug" autocomplete="off"></div>
      <div class="campo-seg"><span>Vitrine</span>${segmentado("f-sit", "Situação na vitrine", [["todos", "Todos"], ["ativos", "Ativos"], ["inativos", "Inativos"]], situacao)}</div>
    </form>
    <div id="tab">${esqLinhas()}</div>`;
  const alvo = tela.querySelector("#tab");

  async function carregar() {
    const p = new URLSearchParams({ busca, situacao, limite: "500" });
    alvo.setAttribute("aria-busy", "true");
    try { itens = await api(`/api/painel/produtos?${p}`); } catch (e) { if (vigente(g)) alvo.innerHTML = erroHtml(e.message); return; } finally { alvo.setAttribute("aria-busy", "false"); }
    if (!vigente(g)) return;
    alvo.innerHTML = itens.length ? `
      <div class="tabela-env"><table class="tabela"><caption class="so-leitor">Produtos</caption>
        <thead><tr><th scope="col">Produto</th><th scope="col">Modalidade</th><th scope="col" class="num">Preço de tabela</th><th scope="col" class="num">Vigente</th><th scope="col" class="num">Variantes</th><th scope="col" class="num">Disponível</th><th scope="col" class="num">Vendidos</th><th scope="col">Vitrine</th><th scope="col"><span class="so-leitor">Ações</span></th></tr></thead>
        <tbody>${itens.map((p, idx) => `
          <tr><td><b>${esc(p.nome)}</b><span class="sub">${esc(p.slug)} · ${esc(p.tipo)}</span></td>
          <td>${esc(p.categoria ?? "—")}</td>
          <td class="num">${p.preco_promocional ? `<span class="riscado">${reais(p.preco)}</span>` : reais(p.preco)}</td>
          <td class="num"><b>${reais(p.preco_vigente)}</b>${p.preco_promocional ? '<span class="promo">promoção</span>' : ""}</td>
          <td class="num">${num(p.variantes)}</td><td class="num">${num(p.disponivel)}</td><td class="num">${num(p.vendidos)}</td>
          <td>${p.ativo ? etiqueta("ativo", "Ativo") : etiqueta("inativo", "Inativo")}</td>
          <td><button class="btn btn-sec mini" type="button" data-i="${idx}" aria-haspopup="dialog" aria-label="Editar ${esc(p.nome)}">Editar</button></td></tr>`).join("")}</tbody></table></div>
      <p class="contagem">${num(itens.length)} ${itens.length === 1 ? "produto" : "produtos"}.</p>`
      : vazio("Nenhum produto encontrado.", busca || situacao !== "todos" ? "Ajuste a busca ou mude o filtro de vitrine." : "O catálogo está vazio.");
  }

  tela.querySelector("#f-busca").addEventListener("input", debounce((e) => { busca = e.target.value.trim(); carregar(); }));
  ligarSegmentado(tela, "f-sit", (v) => { situacao = v; carregar(); });
  alvo.onclick = (e) => { const b = e.target.closest("button[data-i]"); if (b) editarProduto(itens[b.dataset.i], carregar); };
  await carregar();
};

function editarProduto(p, aoSalvar) {
  const preco2 = (v) => (v === null || v === undefined ? "" : Number(v).toFixed(2));
  abrirGaveta({
    eyebrow: p.slug,
    titulo: p.nome,
    corpo: `
      <p style="margin:0 0 8px;display:flex;gap:16px;flex-wrap:wrap">
        <a class="link-cta" href="/produto.html?slug=${encodeURIComponent(p.slug)}" target="_blank" rel="noopener">Ver na loja</a>
        <a class="link-cta" href="#estoque/${encodeURIComponent(p.nome)}">Ajustar estoque</a>
      </p>
      <form id="f-prod" novalidate>
        <div class="campo"><label for="p-nome">Nome</label><input id="p-nome" name="nome" value="${esc(p.nome)}" minlength="2" maxlength="160" required></div>
        <div class="campo"><label for="p-desc">Descrição</label><textarea id="p-desc" name="descricao" rows="5" maxlength="4000">${esc(p.descricao)}</textarea></div>
        <div class="linha-campos">
          <div class="campo"><label for="p-preco">Preço de tabela (R$)</label><input id="p-preco" name="preco" type="number" step="0.01" min="0.01" inputmode="decimal" required value="${preco2(p.preco)}"></div>
          <div class="campo"><label for="p-promo">Preço promocional (R$)</label><input id="p-promo" name="preco_promocional" type="number" step="0.01" min="0.01" inputmode="decimal" value="${preco2(p.preco_promocional)}" placeholder="sem promoção" aria-describedby="p-promo-ajuda"><span class="ajuda" id="p-promo-ajuda">Vazio remove a promoção.</span></div>
        </div>
        <label class="checkbox" style="margin-bottom:24px"><input type="checkbox" name="ativo" ${p.ativo ? "checked" : ""}> Ativo na vitrine</label>
        <div id="e-prod"></div>
        <button class="btn" type="submit">Salvar alterações</button>
      </form>
      <dl class="dados">
        <dt>Disponível</dt><dd>${num(p.disponivel)} em ${num(p.variantes)} ${p.variantes === 1 ? "variante" : "variantes"}</dd>
        <dt>Vendidos</dt><dd>${num(p.vendidos)}</dd>
        <dt>Imagens</dt><dd>${num(p.imagens)}</dd>
        <dt>Criado em</dt><dd>${dia(p.criado_em)}</dd>
        <dt>Última edição</dt><dd>${p.atualizado_em ? quando(p.atualizado_em) : "como cadastrado"}</dd>
      </dl>`,
  });
  const c = corpoGaveta();
  c.querySelector('a[href^="#estoque"]').addEventListener("click", () => fecharGaveta(true));
  c.querySelector("#f-prod").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const erro = c.querySelector("#e-prod");
    const preco = f.get("preco");
    const promo = f.get("preco_promocional");
    if (!preco || Number(preco) <= 0) { erro.innerHTML = erroHtml("Informe um preço de tabela maior que zero."); return; }
    if (promo && Number(promo) >= Number(preco)) { erro.innerHTML = erroHtml("O preço promocional precisa ser menor que o de tabela."); return; }
    const corpo = { nome: String(f.get("nome")).trim(), descricao: f.get("descricao"), ativo: f.get("ativo") === "on", preco };
    if (promo) corpo.preco_promocional = promo;
    else if (p.preco_promocional) corpo.remover_promocao = true;
    const b = e.submitter || e.target.querySelector("button");
    b.disabled = true;
    try {
      await api(`/api/painel/produtos/${encodeURIComponent(p.slug)}`, { metodo: "PUT", corpo });
      toast("Produto atualizado.");
      fecharGaveta(); aoSalvar();
    } catch (err) { erro.innerHTML = erroHtml(err.message); b.disabled = false; }
  };
}

// ------------------------------------------------------------------- clientes
telas.clientes = async (g) => {
  let busca = "";
  tela.innerHTML = `
    <div class="cab">
      <div><span class="eyebrow">Relacionamento</span><h1>Clientes</h1><p>Quem comprou, com ou sem conta, agrupado por e-mail.</p></div>
      <div class="acoes"><button class="btn btn-sec" type="button" data-csv="clientes">Exportar CSV</button></div>
    </div>
    <form class="filtros" role="search">
      <div class="campo"><label for="f-busca">Buscar</label><input type="search" id="f-busca" placeholder="Nome ou e-mail" autocomplete="off"></div>
    </form>
    <div id="tab">${esqLinhas()}</div>`;
  ligarCsv(tela);
  const alvo = tela.querySelector("#tab");

  async function carregar() {
    const p = new URLSearchParams({ busca, limite: "500" });
    alvo.setAttribute("aria-busy", "true");
    let linhas;
    try { linhas = await api(`/api/painel/clientes?${p}`); } catch (e) { if (vigente(g)) alvo.innerHTML = erroHtml(e.message); return; } finally { alvo.setAttribute("aria-busy", "false"); }
    if (!vigente(g)) return;
    alvo.innerHTML = linhas.length ? `
      <div class="tabela-env"><table class="tabela"><caption class="so-leitor">Clientes</caption>
        <thead><tr><th scope="col">Cliente</th><th scope="col">Conta</th><th scope="col" class="num">Pedidos</th><th scope="col" class="num">Total gasto</th><th scope="col">Última compra</th><th scope="col">Cadastro</th></tr></thead>
        <tbody>${linhas.map((c) => `
          <tr><td><button type="button" class="linha-btn" data-e="${esc(c.email)}" aria-haspopup="dialog">${esc(c.nome)}</button><span class="sub">${esc(c.email)}</span></td>
          <td>${c.tem_conta ? etiqueta("conta", "Com conta") : etiqueta("convidado", "Convidado")}</td>
          <td class="num">${num(c.pedidos)}</td><td class="num"><b>${reais(c.total_gasto)}</b></td>
          <td class="num" style="text-align:left">${quando(c.ultima_compra)}</td><td class="num" style="text-align:left">${dia(c.cadastro)}</td></tr>`).join("")}</tbody></table></div>
      <p class="contagem">${num(linhas.length)} ${linhas.length === 1 ? "cliente" : "clientes"}.</p>`
      : vazio(busca ? "Nenhum cliente com essa busca." : "Ainda não há clientes.", busca ? "Tente parte do nome ou do e-mail." : "Quem comprar aparece aqui, com ou sem conta.");
  }

  tela.querySelector("#f-busca").addEventListener("input", debounce((e) => { busca = e.target.value.trim(); carregar(); }));
  alvo.onclick = (e) => { const b = e.target.closest("button[data-e]"); if (b) detalheCliente(b.dataset.e, b.textContent); };
  await carregar();
};

async function detalheCliente(email, nome) {
  abrirGaveta({ eyebrow: "Cliente", titulo: nome || email });
  try {
    const c = await api(`/api/painel/clientes/${encodeURIComponent(email)}`);
    const corpo = corpoGaveta(); if (!corpo) return;
    corpo.innerHTML = `
      <p class="texto-2" style="margin:0">${esc(c.email)}</p>
      <dl class="dados">
        <dt>Conta</dt><dd>${c.tem_conta ? "Sim" : "Não (convidado)"}</dd>
        <dt>Telefone</dt><dd class="texto-2">${c.telefone ? esc(c.telefone) : "não coletado"}</dd>
        <dt>Pedidos</dt><dd>${num(c.pedidos)}</dd>
        <dt>Total gasto</dt><dd><b>${reais(c.total_gasto)}</b></dd>
        <dt>DROP Clube</dt><dd>${c.nivel ? `${esc(c.nivel)} · ${num(c.pontos)} pontos` : '<span class="texto-2">sem conta</span>'}</dd>
        <dt>Última compra</dt><dd>${quando(c.ultima_compra)}</dd>
        <dt>Cadastro</dt><dd>${dia(c.cadastro)}</dd>
      </dl>
      <h3>Histórico</h3>
      ${c.historico.length ? `
        <table class="tabela compacta"><caption class="so-leitor">Pedidos de ${esc(c.nome)}</caption>
          <thead><tr><th scope="col">Pedido</th><th scope="col">Situação</th><th scope="col" class="num">Total</th></tr></thead>
          <tbody>${c.historico.map((h) => `
            <tr><td><button type="button" class="linha-btn" data-n="${esc(h.numero)}">${esc(h.numero)}</button><span class="sub">${quando(h.data)} · ${num(h.pecas)} ${h.pecas === 1 ? "peça" : "peças"}</span></td>
            <td>${pill(h.situacao)}</td><td class="num">${reais(h.total)}</td></tr>`).join("")}</tbody></table>`
        : '<p class="texto-2">Nenhum pedido.</p>'}`;
    corpo.onclick = (e) => { const b = e.target.closest("button[data-n]"); if (b) detalheVenda(b.dataset.n); };
  } catch (e) {
    const corpo = corpoGaveta(); if (corpo) corpo.innerHTML = erroHtml(e.message);
  }
}

// ----------------------------------------------------------------- relatórios
telas.relatorios = async () => {
  const RELS = [
    ["faturamento", "Faturamento no tempo", "Série por dia, semana ou mês, conforme o período.", true],
    ["vendas", "Vendas", "Pedido a pedido, com cliente, pagamento e situação.", true],
    ["mais-vendidos", "Mais vendidos", "Ranking de produtos por faturamento.", true],
    ["categorias", "Por modalidade", "Faturamento e unidades por esporte.", true],
    ["estoque", "Estoque", "Posição atual de todas as variantes.", false],
    ["clientes", "Clientes", "Quem comprou, quanto e quando.", false],
  ];
  tela.innerHTML = `
    <div class="cab">
      <div><span class="eyebrow">Exportação</span><h1>Relatórios</h1><p>Os mesmos números das telas, em CSV (separado por ponto e vírgula) para abrir em planilha.</p></div>
      <div class="acoes">${segmentado("faixa", "Período dos relatórios", FAIXAS, faixa)}</div>
    </div>
    <div class="grade-rel">${RELS.map(([k, t, d, usaPeriodo]) => `
      <section class="bloco" aria-labelledby="r-${k}">
        <h2 id="r-${k}">${t}</h2>
        <p>${d}</p>
        <p style="font-size:12px">${usaPeriodo ? "Respeita o período escolhido." : "Posição atual, sem período."}</p>
        <button class="btn btn-sec" type="button" data-csv="${k}">Baixar CSV</button>
      </section>`).join("")}</div>`;
  ligarSegmentado(tela, "faixa", (v) => { faixa = v; });
  ligarCsv(tela);
};

// ------------------------------------------------------------------- moldura
const menuBtn = document.getElementById("menu-btn");
const nav = document.getElementById("nav-painel");
function fecharMenu() {
  nav.classList.remove("aberta");
  menuBtn.setAttribute("aria-expanded", "false");
}
menuBtn.addEventListener("click", () => {
  const abrir = menuBtn.getAttribute("aria-expanded") !== "true";
  nav.classList.toggle("aberta", abrir);
  menuBtn.setAttribute("aria-expanded", String(abrir));
});
nav.addEventListener("click", (e) => { if (e.target.closest("a[data-rota]")) { fecharMenu(); tela.focus({ preventScroll: true }); } });

async function atualizarBadge() {
  try {
    const a = await api("/api/painel/alertas?limite=50");
    const b = document.getElementById("badge-estoque");
    b.hidden = !a.length;
    b.textContent = a.length >= 50 ? "50+" : String(a.length);
    b.setAttribute("aria-label", `${a.length} ${a.length === 1 ? "alerta" : "alertas"} de estoque`);
  } catch { /* o badge é só um atalho */ }
}

document.getElementById("sair").addEventListener("click", async () => {
  await sessao.sair();
  location.href = "/";
});

// -------------------------------------------------------------------- início
(async () => {
  const usuario = await exigirAdmin(tela);
  if (!usuario) {
    // Sem login: exigirAdmin já redirecionou. Logado sem papel de admin: só a mensagem.
    if (sessao.logado) { document.body.classList.add("restrito"); tela.setAttribute("aria-busy", "false"); }
    return;
  }
  document.getElementById("quem").innerHTML = `<b>${esc(usuario.nome || usuario.name || "Administração")}</b>${esc(usuario.email)}`;
  addEventListener("hashchange", rotear);
  atualizarBadge();
  rotear();
})();

// Filtros não têm envio: Enter na busca não recarrega a página.
document.addEventListener("submit", (e) => { if (e.target.closest(".filtros")) e.preventDefault(); });
