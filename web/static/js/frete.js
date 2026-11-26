// Estimativa de frete: a mesma tabela de app/services/checkout.py. Só para
// exibir antes da compra — o valor que vale é o que o servidor calcula.
import { FRETE_GRATIS } from "/static/js/util.js";

const FAIXAS = [
  [1000000, 19999999, 24.9], [20000000, 28999999, 29.9], [30000000, 39999999, 32.9],
  [40000000, 65999999, 44.9], [66000000, 69999999, 58.9], [70000000, 79999999, 36.9],
  [80000000, 99999999, 32.9],
];

/** Frete em reais, ou null se o CEP ainda não permite estimar. */
export function estimarFrete(cep, subtotal, volumes) {
  if (subtotal >= FRETE_GRATIS) return 0;
  const n = Number(String(cep || "").replace(/\D/g, ""));
  if (String(n).length < 7) return null;
  const faixa = FAIXAS.find(([a, b]) => n >= a && n <= b);
  return faixa ? faixa[2] + Math.max(volumes - 1, 0) * 4.9 : null;
}
