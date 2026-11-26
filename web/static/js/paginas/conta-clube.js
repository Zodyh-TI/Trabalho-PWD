// DROP Clube (gamificação): pontos por compra, nível de cliente e conquistas.
import { api } from "/static/js/api.js";
import { montarConta } from "/static/js/conta.js";
import { revelar } from "/static/js/ui.js";
import { dataCurta, esc, reais } from "/static/js/util.js";

const { alvo } = await montarConta();
alvo.innerHTML = '<div class="esqueleto" style="height:260px"></div>';
const num = (n) => n.toLocaleString("pt-BR");

try {
  const c = await api("/api/me/clube");
  const indice = c.niveis.findIndex((n) => n.slug === c.nivel.slug);
  alvo.innerHTML = `
    <section class="clube-cartao verde" aria-labelledby="t-nivel">
      <div>
        <span class="eyebrow">Seu nível</span>
        <h2 id="t-nivel">${esc(c.nivel.nome)}</h2>
        <p>${esc(c.nivel.beneficio)}</p>
      </div>
      <div class="clube-pontos">
        <span class="numero">${num(c.pontos)}</span><small>pontos</small>
      </div>
      <div class="clube-progresso">
        <div class="barra" role="progressbar" aria-label="Progresso até o próximo nível"
             aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(c.progresso * 100)}">
          <span style="--p:${(c.progresso * 100).toFixed(1)}%"></span></div>
        <p>${c.proximo ? `Faltam <b>${num(c.faltam)} pontos</b> para o nível <b>${esc(c.proximo.nome)}</b>.` : "Você chegou ao topo. Bem-vindo ao 8848."}</p>
      </div>
    </section>

    <p class="texto-2" style="margin:24px 0 48px;font-size:14px">
      Como funciona: <b>1 ponto a cada R$ 10</b> em pedidos pagos, mais bônus por conquistas.
      Pedido expirado ou cancelado não pontua. ${num(c.pontos_compras)} pontos vieram de compras e
      ${num(c.pontos_bonus)} de conquistas.</p>

    <h2 class="clube-titulo">Níveis</h2>
    <ol class="niveis">${c.niveis.map((n, i) => `
      <li class="${i < indice ? "passado" : i === indice ? "atual" : ""}" ${i === indice ? 'aria-current="step"' : ""}>
        <b>${esc(n.nome)}</b><span class="numero">${num(n.minimo)} pts</span><small>${esc(n.beneficio)}</small></li>`).join("")}
    </ol>

    <h2 class="clube-titulo">Conquistas <small class="texto-2">${c.conquistas.filter((x) => x.obtida).length} de ${c.conquistas.length}</small></h2>
    <ul class="conquistas">${c.conquistas.map((x) => `
      <li class="revelar ${x.obtida ? "obtida" : ""}">
        <span class="medalha" aria-hidden="true">${x.obtida ? "★" : "☆"}</span>
        <div><b>${esc(x.nome)}</b><small>${esc(x.descricao)}</small></div>
        <span class="bonus">${x.obtida ? "+" : ""}${x.bonus} pts</span>
        <span class="so-leitor">${x.obtida ? "Conquistada" : "Ainda não conquistada"}</span>
      </li>`).join("")}
    </ul>

    <h2 class="clube-titulo">Extrato de pontos</h2>
    ${c.extrato.length ? `<table class="tabela">
      <caption class="so-leitor">Pontos por pedido pago</caption>
      <thead><tr><th scope="col">Pedido</th><th scope="col" class="opcional">Data</th><th scope="col" class="opcional">Total</th><th scope="col" style="text-align:right">Pontos</th></tr></thead>
      <tbody>${c.extrato.map((l) => `<tr>
        <td><a href="/pedido.html?n=${encodeURIComponent(l.pedido)}" style="text-decoration:underline;text-underline-offset:4px">${esc(l.pedido)}</a></td>
        <td class="opcional">${dataCurta(l.data)}</td><td class="opcional preco">${reais(l.total)}</td>
        <td class="numero" style="text-align:right">+${num(l.pontos)}</td></tr>`).join("")}</tbody></table>`
      : '<div class="vazio" style="padding-block:40px"><h2>Nenhum ponto ainda.</h2><p>Seu primeiro pedido pago já rende a conquista “Primeira descida”.</p><a class="btn" href="/colecao.html">Descobrir a coleção</a></div>'}`;
  revelar(alvo);
} catch (erro) {
  alvo.innerHTML = `<p class="aviso erro">${esc(erro.message)}</p>`;
}
