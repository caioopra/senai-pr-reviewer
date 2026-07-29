"""Extrai os sinais brutos de risco por arquivo, a partir do historico git e
(quando existir) de um relatorio de cobertura. Cada funcao devolve o valor
bruto de UM sinal - normalizacao e combinacao acontecem em risk/score.py, nao
aqui.

# ESCALA: list_commits le o historico inteiro numa passada so. Num
# repositorio de verdade (milhares de commits), o certo seria filtrar no
# proprio git (--since) e cachear por commit ja processado, em vez de
# reprocessar tudo a cada chamada - ver o cache por commit em risk/score.py.
"""

import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

# padroes que indicam commit de correcao de bug - configuravel e visivel,
# como pede a aula (bate com os verbos usados por scripts/seed_history.py)
DEFAULT_FIX_PATTERNS = ["fix", "corrig", "bug", "resolve", "conserta"]

COLD_START_MIN_COMMITS = 3
COLD_START_MIN_AGE_DIAS = 14


@dataclass
class Commit:
    sha: str
    author: str
    date: datetime
    message: str
    files: dict[str, tuple[int, int]]  # caminho -> (linhas add, linhas del)


@dataclass
class ChurnSignal:
    commits: int
    lines_changed: int


@dataclass
class ComplexitySignal:
    cyclomatic: int
    lines: int


@dataclass
class AuthorsSignal:
    distinct: int
    top_author_share: float  # concentracao: fracao dos commits do autor mais presente


@dataclass
class AgeSignal:
    first_commit: datetime | None
    last_commit: datetime | None
    age_dias: int | None  # dias desde o primeiro commit ate a referencia
    recencia_dias: int | None  # dias desde o ultimo commit ate a referencia


@dataclass
class CouplingSignal:
    commits_com_outros: int
    arquivos_distintos: int
    top_arquivos: list[tuple[str, int]]  # (caminho, quantas vezes mudou junto)


_NUMSTAT_LINE = re.compile(r"^(\d+|-)\t(\d+|-)\t(.+)$")


def list_commits(repo: Path) -> list[Commit]:
    """Roda 'git log' uma unica vez e devolve todos os commits (mais recente
    primeiro), cada um com o dict completo de arquivos alterados - inclusive
    os que nao sao o arquivo consultado, o que a funcao coupling() usa para
    o sinal de acoplamento sem precisar de uma chamada de git por commit."""
    saida = subprocess.run(
        ["git", "-C", str(repo), "log", "--numstat", "--format=COMMIT\t%H\t%an\t%aI\t%s"],
        check=True, capture_output=True, text=True,
    ).stdout

    commits: list[Commit] = []
    atual: Commit | None = None
    for linha in saida.splitlines():
        if linha.startswith("COMMIT\t"):
            _, sha, autor, data_iso, mensagem = linha.split("\t", 4)
            atual = Commit(sha=sha, author=autor, date=datetime.fromisoformat(data_iso), message=mensagem, files={})
            commits.append(atual)
            continue
        if not linha.strip() or atual is None:
            continue
        m = _NUMSTAT_LINE.match(linha)
        if not m:
            continue
        add, rem, caminho = m.groups()
        atual.files[caminho] = (0 if add == "-" else int(add), 0 if rem == "-" else int(rem))

    return commits


def reference_date(commits: list[Commit]) -> datetime:
    """Data de referencia para janelas e idade: a do commit mais recente do
    repositorio, nunca datetime.now() - assim o resultado nao muda so porque
    o comando rodou num dia diferente (criterio de determinismo)."""
    if not commits:
        raise ValueError("repositorio sem nenhum commit")
    return max(c.date for c in commits)


def parse_period(periodo: str) -> timedelta:
    """Converte '12 meses', '6 meses', '30 dias', '2 anos' em timedelta.
    Mes e tratado como 30 dias - aproximacao deliberada, nao ha necessidade
    de precisao de calendario para uma janela de risco."""
    m = re.match(r"\s*(\d+)\s*(dia|dias|semana|semanas|mes|meses|ano|anos)\s*$", periodo.lower())
    if not m:
        raise ValueError(f"periodo invalido: {periodo!r} (use algo como '12 meses' ou '30 dias')")
    quantidade, unidade = int(m.group(1)), m.group(2)
    dias_por_unidade = {"dia": 1, "dias": 1, "semana": 7, "semanas": 7, "mes": 30, "meses": 30, "ano": 365, "anos": 365}
    return timedelta(days=quantidade * dias_por_unidade[unidade])


def commits_for(commits: list[Commit], path: str) -> list[Commit]:
    return [c for c in commits if path in c.files]


def churn(commits: list[Commit], path: str, since: datetime) -> ChurnSignal:
    """Numero de commits e linhas alteradas dentro da janela (referencia:
    reference_date(commits) - periodo, nunca now())."""
    relevantes = [c for c in commits_for(commits, path) if c.date >= since]
    linhas = sum(add + rem for c in relevantes for add, rem in [c.files[path]])
    return ChurnSignal(commits=len(relevantes), lines_changed=linhas)


def complexity(repo: Path, path: str) -> ComplexitySignal:
    """Ciclomatica (contagem propria via AST, sem depender de biblioteca) e
    tamanho do arquivo, lidos do conteudo atual (HEAD) no working tree."""
    import ast

    texto = (repo / path).read_text()
    arvore = ast.parse(texto)

    complexidade = 1
    for node in ast.walk(arvore):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While)):
            complexidade += 1
        elif isinstance(node, ast.Try):
            complexidade += len(node.handlers)
        elif isinstance(node, ast.BoolOp):
            complexidade += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            complexidade += len(node.ifs) + 1

    return ComplexitySignal(cyclomatic=complexidade, lines=len(texto.splitlines()))


def defect_history(commits: list[Commit], path: str, patterns: list[str] = DEFAULT_FIX_PATTERNS) -> int:
    """Quantos commits (historico inteiro, sem janela) tem mensagem batendo
    com algum padrao de correcao de bug."""
    regex = re.compile("|".join(re.escape(p) for p in patterns), re.IGNORECASE)
    return sum(1 for c in commits_for(commits, path) if regex.search(c.message))


def authors(commits: list[Commit], path: str) -> AuthorsSignal:
    """Autores distintos e concentracao de propriedade (fracao dos commits
    feita pelo autor mais presente) - historico inteiro, sem janela."""
    relevantes = commits_for(commits, path)
    if not relevantes:
        return AuthorsSignal(distinct=0, top_author_share=0.0)
    contagem: dict[str, int] = {}
    for c in relevantes:
        contagem[c.author] = contagem.get(c.author, 0) + 1
    maior = max(contagem.values())
    return AuthorsSignal(distinct=len(contagem), top_author_share=maior / len(relevantes))


def age_recency(commits: list[Commit], path: str, reference: datetime) -> AgeSignal:
    """Data do primeiro e do ultimo commit, e ha quantos dias cada uma
    ocorreu em relacao a data de referencia (historico inteiro)."""
    relevantes = commits_for(commits, path)
    if not relevantes:
        return AgeSignal(first_commit=None, last_commit=None, age_dias=None, recencia_dias=None)
    primeiro = min(c.date for c in relevantes)
    ultimo = max(c.date for c in relevantes)
    return AgeSignal(
        first_commit=primeiro,
        last_commit=ultimo,
        age_dias=(reference - primeiro).days,
        recencia_dias=(reference - ultimo).days,
    )


def coupling(commits: list[Commit], path: str) -> CouplingSignal:
    """Com quantos arquivos path costuma mudar junto, no mesmo commit
    (historico inteiro). Superestima de proposito - o mesmo aviso de
    risk/depgraph.py se aplica aqui: acoplamento por commit e um proxy
    estatico, nao uma prova de dependencia real entre os arquivos."""
    relevantes = commits_for(commits, path)
    contagem: dict[str, int] = {}
    for c in relevantes:
        for outro in c.files:
            if outro != path:
                contagem[outro] = contagem.get(outro, 0) + 1
    top = sorted(contagem.items(), key=lambda item: item[1], reverse=True)[:5]
    return CouplingSignal(commits_com_outros=sum(contagem.values()), arquivos_distintos=len(contagem), top_arquivos=top)


def coverage(repo: Path, path: str) -> float | None:
    """Le de out/coverage.json ou coverage.json na raiz do repo analisado,
    se existir. Sem relatorio, devolve None (nao inventa numero)."""
    for candidato in (repo / "coverage.json", repo / "out" / "coverage.json"):
        if candidato.exists():
            dados = json.loads(candidato.read_text())
            entrada = dados.get("files", {}).get(path)
            if entrada is None:
                return None
            return entrada.get("summary", {}).get("percent_covered")
    return None


def is_cold_start(commits: list[Commit], path: str, reference: datetime) -> bool:
    """Caso frio: poucos commits ou arquivo muito recente. Usado por
    risk/score.py para sinalizar escore provisorio em vez de dividir por
    zero ou devolver um numero silenciosamente enganoso."""
    relevantes = commits_for(commits, path)
    if len(relevantes) < COLD_START_MIN_COMMITS:
        return True
    idade = (reference - min(c.date for c in relevantes)).days
    return idade < COLD_START_MIN_AGE_DIAS
