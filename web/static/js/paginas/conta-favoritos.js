import { api } from "/static/js/api.js";
import { montarConta } from "/static/js/conta.js";
import { ligarFavoritos } from "/static/js/favoritos.js";
import { revelar } from "/static/js/ui.js";
import { cartaoProduto, esc, esqueletoCartoes } from "/static/js/util.js";

const { alvo } = await montarConta();
alvo.innerHTML = `<div class="grade-produtos" style="grid-template-columns:repeat(auto-fill,minmax(220px,1fr))">${esqueletoCartoes(3)}</div>`;

const vazio = `<div class="vazio"><h2>Nenhum favorito ainda.</h2><p>Toque no coração de uma peça para guardá-la aqui.</p>
  <a class="btn" href="/colecao.html">Descobrir a coleção</a></div>`;

try {
  const lista = await api("/api/me/favorites");
  if (!lista.length) alvo.innerHTML = vazio;
  else {
    alvo.innerHTML = `<div class="grade-produtos" id="grade" style="grid-template-columns:repeat(auto-fill,minmax(220px,1fr))">${lista.map((p) => cartaoProduto(p, { favorito: true })).join("")}</div>`;
    const grade = document.getElementById("grade");
    await ligarFavoritos(grade, (_slug, botao) => {
      botao.closest(".cartao").remove();
      if (!grade.querySelector(".cartao")) alvo.innerHTML = vazio;
    });
    revelar(grade);
  }
} catch (erro) {
  alvo.innerHTML = `<p class="aviso erro">${esc(erro.message)}</p>`;
}
