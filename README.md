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
