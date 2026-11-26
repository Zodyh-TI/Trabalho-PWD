// Gráficos do painel com Chart.js (global `Chart`, via CDN). Cores sempre dos
// tokens de tokens.css. Todo gráfico criado fica registrado para ser destruído
// antes de redesenhar (troca de período ou de tela).

import { reais } from "/static/js/util.js";

const NUM = new Intl.NumberFormat("pt-BR");
const ativos = new Set();

export const disponivel = () => typeof window.Chart === "function";

export function destruirGraficos() {
  ativos.forEach((g) => g.destroy());
  ativos.clear();
}

function tokens() {
  const s = getComputedStyle(document.documentElement);
  const v = (n) => s.getPropertyValue(n).trim();
  return {
    latao: v("--latao"), latao2: v("--latao-claro"), verde: v("--verde-alpino"),
    grafite: v("--grafite"), nevoa: v("--nevoa"), carvao: v("--carvao"), marfim: v("--marfim"),
    sans: v("--sans") || "Manrope, sans-serif",
  };
}

const rgba = (hex, a) => {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
};

const reaisCurto = (v) => (Math.abs(v) >= 1000 ? `R$ ${NUM.format(Math.round(v / 1000))} mil` : `R$ ${NUM.format(Math.round(v))}`);

function base(t) {
  const semMov = document.documentElement.classList.contains("sem-movimento");
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: semMov ? false : { duration: 500 },
    font: { family: t.sans },
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: t.carvao, titleColor: t.marfim, bodyColor: t.marfim,
        borderColor: t.latao, borderWidth: 1, cornerRadius: 2, padding: 10,
        titleFont: { family: t.sans, weight: "600", size: 12 }, bodyFont: { family: t.sans, size: 12 },
        displayColors: true, boxWidth: 8, boxHeight: 8, usePointStyle: true,
      },
    },
  };
}

function eixo(t, extra = {}) {
  return {
    grid: { color: rgba(t.nevoa, 0.18), drawTicks: false },
    border: { display: false },
    ticks: { color: t.grafite, font: { family: t.sans, size: 11 }, padding: 8 },
    ...extra,
  };
}

/** Linha: faturamento (latão, área) e número de vendas (verde-alpino) no eixo da direita. */
export function graficoSerie(canvas, serie) {
  if (!disponivel()) return null;
  const t = tokens();
  const ctx = canvas.getContext("2d");
  const grad = ctx.createLinearGradient(0, 0, 0, canvas.parentElement.clientHeight || 280);
  grad.addColorStop(0, rgba(t.latao, 0.28));
  grad.addColorStop(1, rgba(t.latao, 0));
  const poucos = serie.pontos.length <= 31;
  const g = new window.Chart(canvas, {
    type: "line",
    data: {
      labels: serie.pontos.map((p) => p.rotulo),
      datasets: [
        {
          label: "Faturamento", data: serie.pontos.map((p) => Number(p.faturamento)), yAxisID: "y",
          borderColor: t.latao, backgroundColor: grad, fill: true, borderWidth: 2, tension: 0.3,
          pointRadius: poucos ? 2.5 : 0, pointHoverRadius: 5, pointBackgroundColor: t.latao, pointBorderColor: t.marfim,
        },
        {
          label: "Vendas", data: serie.pontos.map((p) => p.vendas), yAxisID: "y1",
          borderColor: t.verde, backgroundColor: t.verde, borderWidth: 1.5, borderDash: [4, 4], tension: 0.3,
          pointRadius: 0, pointHoverRadius: 4, fill: false,
        },
      ],
    },
    options: {
      ...base(t),
      interaction: { mode: "index", intersect: false },
      plugins: {
        ...base(t).plugins,
        legend: {
          display: true, position: "top", align: "end",
          labels: { color: t.grafite, font: { family: t.sans, size: 11 }, usePointStyle: true, pointStyle: "line", boxWidth: 18 },
        },
        tooltip: {
          ...base(t).plugins.tooltip,
          callbacks: {
            title: (it) => `${it[0].label} · por ${serie.balde}`,
            label: (c) => (c.datasetIndex === 0 ? ` Faturamento: ${reais(c.raw)}` : ` Vendas: ${NUM.format(c.raw)}`),
          },
        },
      },
      scales: {
        x: eixo(t, { grid: { display: false }, ticks: { ...eixo(t).ticks, maxRotation: 0, autoSkip: true, maxTicksLimit: 8 } }),
        y: eixo(t, { beginAtZero: true, ticks: { ...eixo(t).ticks, callback: reaisCurto, maxTicksLimit: 5 } }),
        y1: eixo(t, {
          beginAtZero: true, position: "right", grid: { display: false },
          ticks: { ...eixo(t).ticks, color: t.verde, precision: 0, maxTicksLimit: 5 },
        }),
      },
    },
  });
  ativos.add(g);
  return g;
}

/** Barras horizontais de faturamento (mais vendidos, modalidades). */
export function graficoBarras(canvas, lista, { cor = "latao" } = {}) {
  if (!disponivel()) return null;
  const t = tokens();
  const c = cor === "verde" ? t.verde : t.latao;
  const g = new window.Chart(canvas, {
    type: "bar",
    data: {
      labels: lista.map((r) => r.rotulo),
      datasets: [{
        label: "Faturamento", data: lista.map((r) => Number(r.faturamento)),
        backgroundColor: rgba(c, 0.85), hoverBackgroundColor: c, borderRadius: 1, barThickness: "flex", maxBarThickness: 18,
      }],
    },
    options: {
      ...base(t),
      indexAxis: "y",
      plugins: {
        ...base(t).plugins,
        tooltip: {
          ...base(t).plugins.tooltip,
          callbacks: { label: (ctx) => ` ${reais(ctx.raw)} · ${NUM.format(lista[ctx.dataIndex].quantidade)} un.` },
        },
      },
      scales: {
        x: eixo(t, { beginAtZero: true, ticks: { ...eixo(t).ticks, callback: reaisCurto, maxTicksLimit: 4 } }),
        y: eixo(t, {
          grid: { display: false },
          ticks: {
            ...eixo(t).ticks, color: t.carvao,
            callback(v) { const s = this.getLabelForValue(v); return s.length > 22 ? `${s.slice(0, 21)}…` : s; },
          },
        }),
      },
    },
  });
  ativos.add(g);
  return g;
}
