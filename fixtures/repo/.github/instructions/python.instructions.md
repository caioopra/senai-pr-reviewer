---
applyTo: "**/*.py"
---

# Convencoes de Python do time acme

- Toda query SQL deve usar parametros vinculados (`?` ou `:nome`). Nunca monte
  SQL com f-string, `.format` ou concatenacao usando dado vindo de fora.
- Toda chamada de rede com retry precisa de um numero maximo de tentativas e
  backoff entre elas. Nunca faca `while True` sem limite de tentativas.
- Todo endpoint novo precisa vir com pelo menos um teste cobrindo o caminho
  feliz e um caso de erro.
