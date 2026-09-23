"""Camada de aplicação: orquestra domínio e persistência.

`app/domain` não sabe o que é sessão; `app/infra` não sabe o que é regra de
negócio. O que precisa dos dois — checkout, pagamento, baixa de estoque —
vive aqui, e é o que os routers chamam.
"""
