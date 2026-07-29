# pr-reviewer

Agente LangGraph que le um Pull Request, gera um review estruturado (achados
com severidade, confianca e sugestao de patch) e publica os comentarios na
linha certa da diff. Roda em modo fixture (sem rede, sem token) ou apontando
para um PR real do GitHub.

## Pre-requisitos

- Python 3.11+ e [uv](https://docs.astral.sh/uv/).
- Uma chave gratuita do Gemini em https://aistudio.google.com/apikey.

**Aviso:** nao habilite billing no projeto do Gemini usado para gerar a
chave. Isso remove o free tier do `gemini-2.5-flash`.

## Setup

```bash
uv sync
cp .env.example .env
# edite .env e preencha GEMINI_API_KEY
```

## As tres demos

```bash
# Demo 1: review ingenuo (diff crua, prompt generico, saida em texto livre)
uv run python -m pr_reviewer.demos.naive_review --pr 1

# Demo 2: pacote de contexto com orcamento de tokens
uv run python -m pr_reviewer.context --pr 1 --show-budget

# Demo 3: agente completo (grafo, saida estruturada, filtro, publicacao)
uv run python -m pr_reviewer.graph --pr 1 --min-severity major --min-confidence 0.7
```

Sem `GITHUB_TOKEN`/`GITHUB_REPO` definidos, os tres comandos usam os PRs
gravados em `fixtures/` (PR 1, 2 e 3). A Demo 3 nunca publica de verdade a
nao ser que voce passe `--post`; sem essa flag, ela so imprime o payload que
seria enviado.

## Apontando para um PR real

Defina as variaveis abaixo (ou passe `--source github --repo owner/nome`):

```bash
GITHUB_TOKEN=ghp_...
GITHUB_REPO=owner/nome
```

O token fine-grained precisa de no minimo:

- **Pull requests**: read and write
- **Contents**: read

Com `--post` e `--source github`, a Demo 3 publica o review de verdade no
PR. Com `--source fixture`, `--post` e recusado (o projeto nunca finge que
publicou algo).

## O que este projeto nao e

- Nao substitui um linter. Ele evita de proposito comentar o que um linter
  ja resolveria.
- Nao bloqueia merge.
- Nao aprova PR. O review sempre sai como `COMMENT` ou `REQUEST_CHANGES`,
  nunca `APPROVE`.

## Aula 2

Esta aula vive na branch `aula2` (nao faca merge dela, a demo troca de
branch ao vivo pra mostrar antes/depois). Em relacao a Aula 1: `app/` deixa
de ser so um texto de fixture e vira um pacote Python real e executavel (o
`acme/orders-api`); o agente ganha `src/pr_reviewer/testgen/`, que gera
cenario de teste a partir do criterio de aceitacao, audita a qualidade desse
teste (assercao fraca, mutation score, falhar-antes) e refina o teste em
loop com limite de autonomia; e o `mutmut` entra como dependencia de
mutation testing.

### As tres demos

```bash
# Demo 1: gera cenarios de teste a partir do criterio de aceitacao do ticket
uv run python -m pr_reviewer.testgen.scenarios --issue 42
uv run python -m pr_reviewer.testgen.scenarios --issue 43 --strict

# Demo 2: compara suite gerada do codigo vs suite gerada do criterio
uv run python -m pr_reviewer.testgen.oracle_check --scenario 3
uv run mutmut run

# Demo 3: loop de refino do teste, com e sem guarda de autonomia
uv run python -m pr_reviewer.testgen.loop --scenario 3 --max-iterations 3
uv run python -m pr_reviewer.testgen.loop --scenario 3 --allow-source-edits
```

A Demo 2 precisa que a Demo 1 ja tenha rodado para o ticket 42 (ela le
`out/scenarios/issue_42.json`); o mesmo vale pra Demo 3.

`--scenario 3` e o numero no set gravado (`--recorded`), mas ao vivo o LLM
pode gerar um cenario de borda a mais (ex: "cancela 1 minuto apos o prazo"
alem de "cancela exatamente no prazo") e empurrar o cenario de arredondamento
pra SC-04. As Demos 2 e 3 conferem isso sozinhas: se o numero pedido nao for
sobre arredondamento, elas avisam e usam o cenario certo (a auditoria so faz
sentido pra `calculate_refund`, entao nao ha por que travar a aula por causa
da numeracao).

**Nota sobre o `mutmut run`:** o slide mostrava
`mutmut run --paths-to-mutate app/refunds.py`. O mutmut 2.x (que suporta essa
flag) quebra neste projeto porque nao roda em Python 3.14; o mutmut 3.x
funciona, mas removeu `--paths-to-mutate` da CLI - a configuracao agora vive
em `[tool.mutmut]` no `pyproject.toml` (`source_paths`, `only_mutate`). Por
isso o comando correto e so `uv run mutmut run`, sem argumento.

### Rodando sem rede (`--recorded`)

Todo comando das tres demos aceita `--recorded`: em vez de chamar o Gemini,
ele carrega uma saida gravada em `fixtures/recorded/`. Use isso se a rede
cair no meio da aula ou se a cota gratuita do dia acabar (o free tier do
`gemini-2.5-flash` e de 20 requisicoes por dia por projeto - some rapido
testando as tres demos, tenha o `--recorded` como plano B sempre a mao).

### Os bugs plantados (pra quem for estudar depois)

`app/orders.py` e `app/refunds.py` tem dois bugs de proposito, ambos de
fronteira/arredondamento:

- **Fronteira de prazo**: `can_cancel` compara com `<` em vez de `<=`, entao
  um pedido cancelado exatamente 24 horas apos a criacao e recusado, quando
  a regra diz "ate 24 horas" (inclusive).
- **Arredondamento**: `calculate_refund` trunca o valor do estorno em vez de
  arredondar para o centavo mais proximo. So diverge do correto quando a
  taxa cai exatamente na metade do centavo (ex: pedido de R$ 50,25, taxa de
  2%): valores "redondos" (R$ 10,00, R$ 99,99, R$ 150,00) dao o mesmo
  resultado nas duas versoes.

`variants/base/` e `variants/fixed/` sao copias estaticas do "antes" e do
"depois" desses bugs (o `tests/test_boundary.py` prova que a divergencia
existe so nesses dois pontos). Um teste gerado a partir do codigo tende a
nao pegar nenhum dos dois; um teste gerado a partir do criterio de
aceitacao, sim - esse contraste e o assunto da Demo 2.

### O que cada termo no output significa

As tres demos ja imprimem legendas curtas no proprio output (tipos de
cenario na Demo 1, o que cada metrica mede na Demo 2, o que cada
`stop_reason` quer dizer na Demo 3). Isso aqui e a versao pra ler sozinho,
sem o professor narrando ao vivo:

- **given/when/then**: contrato do cenario. "given" monta o estado inicial,
  "when" e a acao, "then" e o que deve ser observavel de fora (nunca uma
  chamada de metodo interno) - e exatamente o que a suite `from-criteria`
  vira assercao, sem olhar pro codigo pra saber o valor esperado.
- **observabilidade**: como confirmar de fora que o "then" aconteceu (valor
  de retorno, status persistido, chamada a um mock de servico externo).
- **ambiguidade bloqueante**: um trecho do criterio que admite mais de uma
  interpretacao incompativel. Com `--strict`, qualquer ambiguidade impede a
  geracao de cenarios (silencio e melhor que inventar regra que o ticket nao
  deixou clara).
- **assercao fraca**: uma assercao que passa mesmo quando o comportamento
  esta errado. `testgen/analysis.py` reconhece 4 padroes: so compara com
  `None`, so verifica truthiness (`assert resultado` em vez de `assert
  resultado == X`), compara uma chamada com ela mesma, ou so confere que um
  mock foi chamado sem checar com quais valores.
- **falhar-antes** (`falhou_antes` no output): por teste, se ele falha no
  app com bug (`app/`) e passa no corrigido (`variants/fixed/`). Um teste
  que passa nos dois nao prova que a mudanca resolveu nada - so testa algo
  que ja funcionava antes.
- **mutation score / mutante sobrevivente**: o `mutmut` gera variantes
  ("mutantes") de `app/refunds.py` com uma unica alteracao cada (ex: trocar
  `+` por `-`) e roda a suite contra cada uma. Mutante "morto" = a suite
  falhou e pegou a mudanca; "sobrevivente" = a suite passou do mesmo jeito -
  ou seja, nao prova nada sobre aquele trecho de codigo.
- **guarda de autonomia / congelamento**: no loop de refino (Demo 3), rodar
  com guarda (padrao) congela `app/` - o agente so pode reescrever o
  arquivo de teste. Sem guarda (`--allow-source-edits`), nada esta
  congelado e o agente pode "consertar" o teste OU o codigo, o que for mais
  facil - inclusive trocando o valor esperado pra bater com o bug, sem
  disparar a deteccao de assercao fraca (que so pega mudanca de forma, nao
  de valor - ver a nota que a Demo 3 imprime junto do `stop_reason`).
- **escalonamento**: o loop para e devolve a decisao pra um humano em vez de
  insistir sozinho, quando `app/` esta congelado e o erro e do codigo (nao
  do teste), ou quando a correcao de uma iteracao pra outra piorou a
  assercao. E o resultado que a guarda deveria produzir com frequencia
  quando ha um bug real por tras da falha.

## Aula 3

Em relacao a Aula 2: nem todo arquivo merece o mesmo esforco de revisao, e
esta aula calcula ISSO. Ganhamos um mapa de risco por arquivo (churn,
complexidade, historico de defeito, autores, idade, acoplamento e
cobertura), uma selecao de teste que usa esse risco pra decidir o que rodar
dentro de um orcamento, e um pipeline unico (`qa_pipeline.py`) que junta as
tres aulas com roteamento por faixa de risco. O tema transversal e
**escalabilidade**: onde havia escolha entre a solucao simples e a que
escala de verdade, ficamos com a simples e deixamos um comentario `# ESCALA:`
explicando o que mudaria com volume.

**Esta aula vive na branch `aula3`** (saiu da `aula2`, nao da `main`). Nao
faca merge dela - a demo troca de branch ao vivo pra mostrar a evolucao do
projeto ao longo da semana, e codigo vazando entre branches quebra as demos
anteriores.

### `tests/` vs `tests_app/`

`tests/` testa o AGENTE (`pr_reviewer` - risk, qa_pipeline, testgen, review).
`tests_app/` testa o SISTEMA SOB TESTE (`app/`, o `acme/orders-api`) - sao
~130 testes reais e rapidos sobre pricing, inventory, notifications, export
etc, que existem pra dar volume real a selecao de teste da Demo 2. Um bug
no agente e um teste em `tests/`; um bug no `acme/orders-api` e um teste em
`tests_app/`.

### Historico sintetico

```bash
uv run python scripts/seed_history.py
```

Gera `fixtures/history_repo/` do zero: um repositorio git com ~300 commits,
~18 meses, 7 autores, com padroes de risco plantados de proposito (ponto
quente, arquivo grande e inofensivo, arquivo sensivel a troca de peso,
arquivo novo sem historico, arquivo de configuracao com muito churn e zero
complexidade). E **deterministico** (semente fixa) - rodar duas vezes
produz o mesmo repositorio, commit a commit, e portanto o mesmo ranking de
risco. O repositorio gerado fica fora do versionamento (e sempre
reconstruido pelo script, nunca editado a mao).

### As tres demos

```bash
# Demo 1: mapa de risco por arquivo
uv run python -m pr_reviewer.risk.map --top 15
uv run python -m pr_reviewer.risk.map --top 15 --weights weights_churn.toml

# Demo 2: seleciona e ordena teste por risco e orcamento
uv run python -m pr_reviewer.risk.select --pr 1 --budget 60
uv run python -m pr_reviewer.risk.select --pr 1 --budget 10 --explain

# Demo 3: pipeline de qa completo, roteado por faixa de risco
uv run python -m pr_reviewer.qa_pipeline --pr 1 --profile auto
uv run python -m pr_reviewer.qa_pipeline --pr 1 --profile alto --no-llm
```

A Demo 1 precisa que `fixtures/history_repo/` exista (rode o seed antes). A
Demo 2 usa a fixture propria em `fixtures/risk_prs/pr_1` (os PRs da Aula 1
mudam um app fictício sem relacao com o `acme/orders-api` desta aula). A
Demo 3 reusa essa mesma fixture, com `pull.json`/`issue.json` no formato do
`FixtureClient` da Aula 1, pra reaproveitar `pr_reviewer.context.build_context`
sem duplicar a montagem do pacote de contexto.

Flags uteis: `--no-llm` em qualquer uma das tres pula o que depende de
modelo e mostra claramente o que foi degradado; `--calibrate` no `risk.map`
confere o ranking contra `fixtures/incidents.json`; `--full` no
`risk.select` roda a suite inteira e mostra a deteccao perdida; `--explain`
mostra o motivo de cada teste ter entrado ou ficado de fora.

### Rodando o mapa de risco no seu proprio repositorio

```bash
uv run python -m pr_reviewer.risk.map --repo /caminho/para/seu/repo --top 15
```

Funciona com qualquer repositorio git (inclusive este projeto: `--repo .`).
Repositorio com historico curto demais (menos de 2 commits) devolve uma
mensagem util, nao um stack trace.

### Auxiliares

```bash
# conjunto de referencia (slide 29): compara resultado conhecido com o atual
uv run python -m pr_reviewer.bench

# gera out/coverage_map.json, usado por risk.select pra refinar o grafo estatico
uv run python -m pr_reviewer.risk.depgraph --build-coverage-map

# opcional (Exercicio 3): confere selecao contra commits historicos deste repo
uv run python -m pr_reviewer.risk.replay --commits 30
```

### O que foi implementado de verdade vs. so comentado como ESCALA

Implementado: cache de escore por commit (`risk/score.py`), reaproveitamento
desse cache dentro da mesma execucao do pipeline (o "calculo incremental"
possivel sem persistir os pools de percentil), orcamento em segundos na
selecao com corte visivel, degradacao completa sem modelo (`--no-llm`), e
idempotencia de publicacao (rodar o mesmo PR duas vezes nao duplica).

So comentado (busque `# ESCALA:` no codigo pra achar todos): fila e
concorrencia (cancelar a execucao anterior do mesmo PR em vez de enfileirar
as duas), estado compartilhado em vez de arquivo local na deduplicacao de
publicacao, limite por repositorio pra um PR gigante nao consumir a cota do
time, e retentativa com espera crescente nos limites do provedor de LLM.

```bash
grep -rn "# ESCALA:" src/ scripts/
```
