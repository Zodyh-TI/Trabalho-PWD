// A sacola mora no navegador (localStorage). O preço daqui é só exibição:
// quem decide o valor cobrado é o servidor, no checkout.

const CHAVE = "drop_carrinho";
const ouvintes = new Set();

const ler = () => { try { return JSON.parse(localStorage.getItem(CHAVE)) ?? []; } catch { return []; } };
const gravar = (itens) => {
  try { localStorage.setItem(CHAVE, JSON.stringify(itens)); } catch { /* modo privado */ }
  ouvintes.forEach((f) => f(itens));
};

export const carrinho = {
  itens: ler,
  aoMudar(f) { ouvintes.add(f); return () => ouvintes.delete(f); },
  adicionar(item, qtd = 1) {
    const itens = ler();
    const ja = itens.find((i) => i.sku === item.sku);
    if (ja) ja.qtd = Math.min(10, ja.qtd + qtd);
    else itens.push({ ...item, qtd: Math.min(10, qtd) });
    gravar(itens);
  },
  mudar(sku, qtd) {
    gravar(ler().map((i) => (i.sku === sku ? { ...i, qtd: Math.max(1, Math.min(10, qtd)) } : i)));
  },
  remover(sku) { gravar(ler().filter((i) => i.sku !== sku)); },
  substituir(itens) { gravar(itens); },
  limpar() { gravar([]); },
  quantidade() { return ler().reduce((s, i) => s + i.qtd, 0); },
  subtotal() { return ler().reduce((s, i) => s + Number(i.preco) * i.qtd, 0); },
};

// Outra aba mexeu na sacola: atualiza o contador desta.
window.addEventListener("storage", (e) => { if (e.key === CHAVE) ouvintes.forEach((f) => f(ler())); });
