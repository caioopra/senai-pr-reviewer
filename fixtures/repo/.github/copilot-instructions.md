# Convencoes gerais do time acme

- Trate erros esperados de forma explicita; nunca deixe uma excecao de rede ou
  de banco de dados propagar sem contexto para quem chamou a funcao.
- Use logging estruturado (ex: `logger.info(...)`, `logger.error(...)` com
  campos nomeados). Nunca use `print` para diagnostico em codigo de producao.
- Nunca coloque segredos, tokens ou chaves de API diretamente no codigo.
  Sempre leia de variavel de ambiente.
- Use nomes de funcoes e variaveis que descrevem o dominio (pedido, cliente,
  webhook), nunca abreviacoes obscuras de uma ou duas letras.
