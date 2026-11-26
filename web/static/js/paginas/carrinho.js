import { api } from "/static/js/api.js";
import { carrinho } from "/static/js/carrinho.js";
import { iniciarPagina, toast } from "/static/js/ui.js";
import { FRETE_GRATIS, esc, img, reais } from "/static/js/util.js";

await iniciarPagina();
const alvo = document.getElementById("sacola");

// Revalida preço e estoque no servidor: o localStorage pode ter dias de idade.
async function revalidar() {
  const itens = carrinho.itens();
  if (!itens.length) return;
  const slugs = [...new Set(itens.map((i) => i.slug))];
  const detalhes = await Promise.all(slugs.map((s) => api(`/api/products/${encodeURIComponent(s)}`).catch(() => null)));
  const variantes = new Map(detalhes.filter(Boolean).flatMap((p) => p.variants.map((v) => [v.sku, v])));
  let mudou = false;
  const novos = itens.flatMap((i) => {
    const v = variantes.get(i.sku);
    if (!v || !v.in_stock) { mudou = true; toast(`${i.nome} (${i.cor}, ${i.medida}) esgotou e saiu da sacola.`, true); return []; }
    const preco = Number(v.price);
    const qtd = Math.min(i.qtd, v.available);
    if (preco !== i.preco || qtd !== i.qtd) mudou = true;
    return [{ ...i, preco, qtd }];
  });
  if (mudou) carrinho.substituir(novos);
}

function desenhar() {
  const itens = carrinho.itens();
  if (!itens.length) {
    alvo.innerHTML = `<div class="vazio"><h2>Sua sacola aguarda a próxima descida.</h2>
      <p>Explore as coleções e escolha o equipamento da temporada.</p><a class="btn" href="/colecao.html">Descobrir a coleção</a></div>`;
    return;
  }
  const sub = carrinho.subtotal();
  const falta = FRETE_GRATIS - sub;
  alvo.innerHTML = `
    <div class="duas-colunas">
      <div>${itens.map((i) => `
        <div class="item-sacola">
          <a href="/produto.html?slug=${encodeURIComponent(i.slug)}" tabindex="-1" aria-hidden="true">${img(i.imagem, "", { w: 120, h: 120, sizes: "120px" })}</a>
          <div>
            <h3><a href="/produto.html?slug=${encodeURIComponent(i.slug)}">${esc(i.nome)}</a></h3>
            <small>${esc(i.cor)} · ${esc(i.medida)}</small>
            <div><div class="qtd" role="group" aria-label="Quantidade de ${esc(i.nome)}">
              <button type="button" data-menos="${esc(i.sku)}" aria-label="Diminuir">−</button><span aria-live="polite">${i.qtd}</span>
              <button type="button" data-mais="${esc(i.sku)}" aria-label="Aumentar">+</button></div></div>
            <button class="btn-texto" type="button" data-remover="${esc(i.sku)}" style="margin-top:12px;font-size:14px">Remover</button>
          </div>
          <span class="preco">${reais(i.preco * i.qtd)}</span>
        </div>`).join("")}
      </div>
      <aside class="resumo" aria-label="Resumo">
        <h2>Resumo</h2>
        <div class="resumo-linha"><span>Subtotal</span><span class="preco">${reais(sub)}</span></div>
        <div class="resumo-linha"><span>Frete</span><span>${falta <= 0 ? "Grátis" : "Calculado no checkout"}</span></div>
        <div class="resumo-linha total"><span>Total estimado</span><span class="preco">${reais(sub)}</span></div>
        ${falta > 0 ? `<p class="texto-2" style="font-size:13px;margin-top:12px">Faltam ${reais(falta)} para o frete grátis.</p>` : ""}
        <a class="btn btn-bloco" href="/checkout.html" style="margin-top:16px">Finalizar compra</a>
        <a class="link-cta" href="/colecao.html" style="margin-top:20px">Continuar comprando</a>
      </aside>
    </div>`;
}

alvo.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const item = (sku) => carrinho.itens().find((i) => i.sku === sku);
  if (b.dataset.mais) carrinho.mudar(b.dataset.mais, item(b.dataset.mais).qtd + 1);
  if (b.dataset.menos) carrinho.mudar(b.dataset.menos, item(b.dataset.menos).qtd - 1);
  if (b.dataset.remover) { carrinho.remover(b.dataset.remover); toast("Item removido da sacola."); }
});
carrinho.aoMudar(desenhar);
desenhar();
await revalidar();
