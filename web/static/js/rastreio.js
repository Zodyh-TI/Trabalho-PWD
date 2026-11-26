// Mapa e linha do tempo do rastreio: Zurique → Guarulhos → cidade do CEP.
// O servidor manda as paradas e o relógio dele; a tela anima localmente com o
// desvio de relógio corrigido, sem perguntar a posição a cada quadro.
import { ErroApi, api } from "/static/js/api.js";
import { movimentoReduzido } from "/static/js/movimento.js";
import { esc } from "/static/js/util.js";

const W = 1000, H = 910;
const px = (lon) => ((lon + 80) / 100) * W;
const py = (lat) => ((55 - lat) / 91) * H;
const pt = (p) => [px(p.lon), py(p.lat)];

const AMERICA = [[12,-72],[11,-64],[8,-60],[5,-52],[0,-50],[-3,-40],[-5,-35],[-8,-35],[-13,-38.5],[-23,-42],[-25,-48],[-29,-49],[-34,-53],[-36,-57],[-38,-58],[-40,-62],[-40,-73],[-36,-73],[-30,-71.5],[-18,-70.5],[-14,-76],[-5,-81],[0,-80],[2,-78],[8,-77],[9,-79.5],[12,-72]];
const AFRICA = [[35.8,-5.9],[37,10],[33,11],[30.5,19],[31.5,32],[22,37],[12,43],[11.5,51],[-1,42],[-10,40],[-26,33],[-34.5,20],[-34,18],[-22,14],[-12,13.5],[-6,12],[4,9],[4.5,6],[6,1],[4.7,-2],[4.5,-7.5],[7,-12],[10,-14.8],[14.7,-17.5],[21,-17],[27.7,-13],[31,-9.8],[35.8,-5.9]];
const EUROPA = [[36,-6],[37,-9],[38.7,-9.5],[42,-8.9],[43.4,-8.2],[43.5,-1.5],[46,-1.2],[47.5,-2.5],[48.6,-4.7],[48.7,-1.6],[49.5,0],[50.8,1.5],[51,3.5],[53,5],[53.5,8],[54,10],[54.5,14],[56,20],[45,20],[45.7,13.5],[44,12.5],[41.5,16],[40.3,18.5],[38,15.6],[40,15.5],[42,12],[44,9],[43.3,6.5],[43,3],[41,2.5],[38.8,0],[36.7,-2],[36,-6]];
const UK = [[50,-5.7],[51.4,1.4],[53,1.7],[55.8,-1.8],[58.6,-3],[58.5,-5],[56,-6],[54.5,-3.3],[53.3,-4.6],[51.6,-5],[50,-5.7]];
const poly = (pts) => "M" + pts.map(([la, lo]) => `${px(lo).toFixed(1)} ${py(la).toFixed(1)}`).join(" L") + " Z";

function curva(a, b, c) {
  const [x1, y1] = a, [x2, y2] = b;
  const cx = (x1 + x2) / 2 - (y2 - y1) * c, cy = (y1 + y2) / 2 + (x2 - x1) * c;
  return `M${x1} ${y1} Q${cx} ${cy} ${x2} ${y2}`;
}

// Mesma régua do servidor (app/domain/tracking.py::posicao_em).
function posicao(paradas, decorrido) {
  let resto = Math.max(0, decorrido);
  for (let i = 0; i < paradas.length; i++) {
    const p = paradas[i];
    if (p.duracao === 0) break;
    if (resto < p.duracao) return { indice: i, fracao: resto / p.duracao, entregue: false };
    resto -= p.duracao;
  }
  return { indice: paradas.length - 1, fracao: 1, entregue: true };
}

const hora = (d) => d.toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });

export async function montarRastreio(alvo, numero) {
  let dados;
  try {
    dados = await api(`/api/orders/${encodeURIComponent(numero)}/tracking`);
  } catch (e) {
    alvo.innerHTML = `<p class="aviso ${e instanceof ErroApi && e.status === 409 ? "" : "erro"}">${esc(e.message)}</p>`;
    return () => {};
  }
  const Z = pt(dados.origem), G = pt(dados.escala), D = pt(dados.destino);
  const ar = curva(Z, G, -0.18), solo = curva(G, D, 0.25);
  const marfim = "#F5F2EA", latao = "#B08D57", alerta = "#C2410C";

  alvo.innerHTML = `
    <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:16px;margin-bottom:16px">
      <div><span class="eyebrow" style="margin-bottom:4px">Código</span><div style="font:500 24px/1.2 var(--serifa)">${esc(dados.code)}</div></div>
      <div style="text-align:right"><span class="eyebrow" style="margin-bottom:4px">Previsão</span><div class="numero" id="rs-prev"></div></div>
    </div>
    <svg class="mapa" viewBox="0 0 ${W} ${H}" role="img" aria-label="Mapa do trajeto de ${esc(dados.origem.nome)} até ${esc(dados.destino.nome)}">
      <g fill="rgba(245,242,234,.10)" stroke="rgba(176,141,87,.45)" stroke-width="1.2">
        <path d="${poly(AMERICA)}"/><path d="${poly(AFRICA)}"/><path d="${poly(EUROPA)}"/><path d="${poly(UK)}"/>
      </g>
      <path d="${ar}" fill="none" stroke="rgba(245,242,234,.35)" stroke-width="2" stroke-dasharray="2 9" stroke-linecap="round"/>
      <path d="${solo}" fill="none" stroke="rgba(245,242,234,.35)" stroke-width="2" stroke-dasharray="2 9" stroke-linecap="round"/>
      <path id="rs-ar" d="${ar}" fill="none" stroke="${latao}" stroke-width="3" stroke-linecap="round"/>
      <path id="rs-solo" d="${solo}" fill="none" stroke="${latao}" stroke-width="3" stroke-linecap="round"/>
      ${[[Z, dados.origem], [G, dados.escala], [D, dados.destino]].map(([[x, y], p], i) => `
        <circle cx="${x}" cy="${y}" r="8" fill="#0F3B2E" stroke="${marfim}" stroke-width="2"/>
        <text x="${x + (i === 0 ? -14 : 14)}" y="${y + (i === 1 ? -14 : 5)}" fill="${marfim}" font-family="Manrope, sans-serif" font-size="22" font-weight="600" text-anchor="${i === 0 ? "end" : "start"}">${esc(p.nome)}</text>`).join("")}
      <g id="rs-veiculo"><circle r="18" fill="${alerta}" opacity=".25"/><circle r="9" fill="${alerta}" stroke="${marfim}" stroke-width="2"/></g>
    </svg>
    <ol class="paradas" id="rs-paradas" aria-live="polite"></ol>`;

  const elAr = alvo.querySelector("#rs-ar"), elSolo = alvo.querySelector("#rs-solo");
  const lenAr = elAr.getTotalLength(), lenSolo = elSolo.getTotalLength();
  const veic = alvo.querySelector("#rs-veiculo");
  const lista = alvo.querySelector("#rs-paradas");
  const inicio = new Date(dados.started_at).getTime();
  const desvio = new Date(dados.agora).getTime() - Date.now();
  alvo.querySelector("#rs-prev").textContent = new Date(dados.previsao).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });

  let ultimo = -1;
  let rodando = true;
  let relogio = null;
  const idxVoo = dados.paradas.findIndex((p) => p.etapa === "voo");
  const idxSolo = dados.paradas.findIndex((p) => p.etapa === "transito");

  function quadro() {
    if (!rodando) return;
    const pos = posicao(dados.paradas, (Date.now() + desvio - inicio) / 1000);
    let fAr = 0, fSolo = 0;
    if (pos.indice > idxVoo) fAr = 1; else if (pos.indice === idxVoo) fAr = pos.fracao;
    if (pos.indice > idxSolo || pos.entregue) fSolo = 1; else if (pos.indice === idxSolo) fSolo = pos.fracao;
    elAr.style.strokeDasharray = `${lenAr * fAr} 99999`;
    elSolo.style.strokeDasharray = `${lenSolo * fSolo} 99999`;
    const p = fSolo > 0 ? elSolo.getPointAtLength(lenSolo * fSolo) : elAr.getPointAtLength(lenAr * fAr);
    veic.setAttribute("transform", `translate(${p.x} ${p.y})`);

    if (pos.indice !== ultimo || pos.entregue) {
      ultimo = pos.indice;
      lista.innerHTML = dados.paradas.map((s, i) => {
        const cumprida = i < pos.indice || pos.entregue;
        const atual = i === pos.indice && !pos.entregue;
        const quando = i <= pos.indice ? new Date(inicio + dados.paradas.slice(0, i).reduce((a, x) => a + x.duracao, 0) * 1000) : null;
        return `<li class="${cumprida ? "cumprida" : ""} ${atual ? "atual" : ""}"><span aria-hidden="true"></span><div>${esc(s.rotulo)}<small>${esc(s.onde)}</small></div><time>${quando ? hora(quando) : ""}</time></li>`;
      }).join("");
    }
    if (pos.entregue) { rodando = false; return; }
    // Com movimento reduzido: atualiza 1×/s em vez de 60×/s.
    if (movimentoReduzido()) relogio = setTimeout(quadro, 1000); else requestAnimationFrame(quadro);
  }
  quadro();
  return () => { rodando = false; clearTimeout(relogio); };
}
