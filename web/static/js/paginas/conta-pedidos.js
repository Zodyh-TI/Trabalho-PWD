import { api } from "/static/js/api.js";
import { montarConta } from "/static/js/conta.js";
import { dataCurta, esc, pill, reais } from "/static/js/util.js";

const { alvo } = await montarConta();
alvo.innerHTML = '<div class="esqueleto" style="height:240px"></div>';

try {
  const pedidos = await api("/api/auth/me/orders");
  alvo.innerHTML = pedidos.length ? `
    <table class="tabela">
      <caption class="so-leitor">Seus pedidos, do mais recente ao mais antigo</caption>
      <thead><tr><th scope="col">Pedido</th><th scope="col" class="opcional">Data</th><th scope="col">Situação</th><th scope="col" class="opcional">Itens</th><th scope="col" style="text-align:right">Total</th></tr></thead>
      <tbody>${pedidos.map((p) => `
        <tr><td><a href="/pedido.html?n=${encodeURIComponent(p.number)}" style="text-decoration:underline;text-underline-offset:4px">${esc(p.number)}</a></td>
        <td class="opcional">${dataCurta(p.created_at)}</td><td>${pill(p.status)}</td><td class="opcional">${p.itens}</td>
        <td class="preco" style="text-align:right">${reais(p.total)}</td></tr>`).join("")}</tbody>
    </table>
    <p class="texto-2" style="font-size:14px;margin-top:16px">Abra um pedido para ver o pagamento e a linha do tempo do rastreio.</p>` : `
    <div class="vazio"><h2>Nenhum pedido por aqui ainda.</h2><p>Quando você comprar, o rastreio aparece nesta página.</p>
    <a class="btn" href="/colecao.html">Descobrir a coleção</a></div>`;
} catch (erro) {
  alvo.innerHTML = `<p class="aviso erro">${esc(erro.message)}</p>`;
}
