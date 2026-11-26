import { EMAIL_OK, montarAcesso } from "/static/js/acesso.js";

await montarAcesso({
  rota: "/api/auth/register",
  campos: ["nome", "email", "senha"],
  validar: (campo, v) => {
    if (campo === "nome") return v.length >= 2 ? "" : "Informe seu nome.";
    if (campo === "email") return !v ? "Informe o e-mail." : EMAIL_OK(v) ? "" : "Este e-mail não parece válido.";
    return v.length >= 10 ? "" : "A senha precisa ter pelo menos 10 caracteres.";
  },
});
