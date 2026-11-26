import { EMAIL_OK, montarAcesso } from "/static/js/acesso.js";

await montarAcesso({
  rota: "/api/auth/login",
  campos: ["email", "senha"],
  validar: (campo, v) => {
    if (campo === "email") return !v ? "Informe o e-mail." : EMAIL_OK(v) ? "" : "Este e-mail não parece válido.";
    return v ? "" : "Informe a senha.";
  },
});
