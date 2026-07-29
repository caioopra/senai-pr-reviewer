"""Combina os sinais brutos de risk/signals.py num escore por arquivo:
normaliza cada sinal por percentil (nao por valor bruto - insensivel a um
outlier extremo) e soma pelos pesos de weights.toml.

O "calculo incremental" desta aula (secao 6) e o cache por commit: risk.select
e qa_pipeline chamam score_repo() varias vezes no mesmo commit (uma vez pra
classificar risco, outra pra selecionar teste) e so a primeira chamada
recalcula - as demais leem o relatorio inteiro do cache, sem tocar o
historico de novo. Nao existe uma versao "so os arquivos do diff" honesta
aqui: percentil precisa da distribuicao de TODOS os arquivos pra fazer
sentido, entao recalcular so o arquivo tocado exigiria persistir tambem as
distribuicoes (pools) de cada sinal, nao so o resultado por arquivo.

# ESCALA: pra isso valer a pena de verdade (repositorio grande, muitos PRs
# por dia), o proximo passo seria persistir os pools de percentil junto do
# cache e recalcular so o rank dos arquivos tocados contra o pool existente
# - hoje o cache e local (arquivo json); num time com varios repositorios
# grandes isso viraria uma tabela compartilhada (banco/key-value) pra varios
# workers reaproveitarem o mesmo calculo, em vez de cada maquina cachear so
# a si mesma.
"""

import hashlib
import json
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from pr_reviewer.risk import signals

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
CACHE_DIR = PROJECT_ROOT / "out" / "risk_cache"
DEFAULT_WEIGHTS_PATH = PROJECT_ROOT / "weights.toml"

BAND_ALTO = 0.66
BAND_MEDIO = 0.33

# sinais cujo valor ALTO reduz risco (cobertura) ou cujo valor ALTO indica
# arquivo mais estavel (idade/recencia): entram invertidos no percentil
SINAIS_INVERTIDOS = {"cobertura", "idade_recencia"}


class FileScore(BaseModel):
    path: str
    score: float
    band: str
    cold_start: bool
    note: str | None = None
    raw: dict
    percentiles: dict


class ScoreReport(BaseModel):
    computed_at: str
    since_period: str
    window_from: str
    window_to: str
    weights_path: str
    weights_hash: str
    repo_head: str
    files: list[FileScore]


def load_weights(path: Path = DEFAULT_WEIGHTS_PATH) -> tuple[dict[str, float], str]:
    """Le os pesos do toml e devolve junto o hash do conteudo do arquivo -
    e esse hash que fica gravado com o escore, pra saber com qual peso ele
    foi calculado."""
    conteudo = path.read_bytes()
    pesos = tomllib.loads(conteudo.decode())
    return pesos, hashlib.sha256(conteudo).hexdigest()[:16]


def percentile_rank(valor: float, todos: list[float]) -> float:
    """Fracao dos valores menores (com meio-ponto pros empates). So depende
    da ORDEM entre os valores, por isso um outlier extremo nao distorce os
    demais - ele so vira o maior rank, sem comprimir o resto da escala."""
    if len(todos) <= 1:
        return 0.5
    menores = sum(1 for v in todos if v < valor)
    iguais = sum(1 for v in todos if v == valor)
    return (menores + 0.5 * iguais) / len(todos)


def _idade_recencia_valor(idade: signals.AgeSignal) -> tuple[float, float]:
    # arquivo mais novo (idade pequena) ou tocado ha pouco (recencia pequena)
    # esta mais "quente" - ambos entram invertidos (ver SINAIS_INVERTIDOS)
    return float(idade.age_dias or 0), float(idade.recencia_dias or 0)


TAMANHO_MINIMO_LINHAS = 3  # ignora __init__.py vazio e afins: nada a arriscar ali


def discover_files(repo: Path) -> list[str]:
    """Arquivos .py rastreados pelo git - funciona tanto pro history_repo
    (so app/) quanto pra um --repo generico apontado pro proprio projeto do
    aluno, sem supor nenhuma estrutura de pasta especifica. Ignora arquivos
    triviais (menos de TAMANHO_MINIMO_LINHAS linhas) pra nao poluir o
    ranking com __init__.py vazio."""
    import subprocess

    saida = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "--", "*.py"], check=True, capture_output=True, text=True
    ).stdout
    candidatos = [linha for linha in saida.splitlines() if linha.strip()]
    return [c for c in candidatos if len((repo / c).read_text().splitlines()) >= TAMANHO_MINIMO_LINHAS]


def _cache_key(repo: Path, head_sha: str, weights_hash: str, since_period: str) -> str:
    bruto = f"{repo.resolve()}|{head_sha}|{weights_hash}|{since_period}"
    return hashlib.sha256(bruto.encode()).hexdigest()[:16]


def score_repo(
    repo: Path,
    weights_path: Path = DEFAULT_WEIGHTS_PATH,
    since_period: str = "12 meses",
    use_cache: bool = True,
) -> ScoreReport:
    commits = signals.list_commits(repo)
    if len(commits) < 2:
        raise ValueError(
            f"{repo} tem historico curto demais para um mapa de risco "
            "(menos de 2 commits) - aponte para um repositorio com mais historico"
        )

    pesos, pesos_hash = load_weights(weights_path)
    head_sha = commits[0].sha

    chave = _cache_key(repo, head_sha, pesos_hash, since_period)
    cache_path = CACHE_DIR / f"{chave}.json"
    if use_cache and cache_path.exists():
        return ScoreReport.model_validate_json(cache_path.read_text())

    ref = signals.reference_date(commits)
    since = ref - signals.parse_period(since_period)
    arquivos = discover_files(repo)

    brutos: dict[str, dict] = {}
    cold_starts: dict[str, bool] = {}
    for caminho in arquivos:
        churn = signals.churn(commits, caminho, since)
        complexidade = signals.complexity(repo, caminho)
        defeitos = signals.defect_history(commits, caminho)
        autores = signals.authors(commits, caminho)
        idade = signals.age_recency(commits, caminho, ref)
        acoplamento = signals.coupling(commits, caminho)
        cobertura = signals.coverage(repo, caminho)
        idade_valor, recencia_valor = _idade_recencia_valor(idade)

        brutos[caminho] = {
            "churn_commits": churn.commits,
            "churn_linhas": churn.lines_changed,
            "complexidade_ciclomatica": complexidade.cyclomatic,
            "complexidade_linhas": complexidade.lines,
            "historico_defeito": defeitos,
            "autores_distintos": autores.distinct,
            "autores_concentracao": round(autores.top_author_share, 2),
            "idade_dias": idade.age_dias,
            "recencia_dias": idade.recencia_dias,
            "acoplamento_commits": acoplamento.commits_com_outros,
            "cobertura_percentual": cobertura,
        }
        cold_starts[caminho] = signals.is_cold_start(commits, caminho, ref)

    # pools por sinal, pra computar o percentil de cada arquivo em relacao aos demais
    pool_churn = [b["churn_commits"] + b["churn_linhas"] / 50 for b in brutos.values()]
    pool_complexidade = [b["complexidade_ciclomatica"] + b["complexidade_linhas"] / 50 for b in brutos.values()]
    pool_defeito = [b["historico_defeito"] for b in brutos.values()]
    pool_autores = [b["autores_distintos"] for b in brutos.values()]
    pool_idade = [b["idade_dias"] or 0 for b in brutos.values()]
    pool_recencia = [b["recencia_dias"] or 0 for b in brutos.values()]
    pool_acoplamento = [b["acoplamento_commits"] for b in brutos.values()]
    pool_cobertura = [b["cobertura_percentual"] for b in brutos.values() if b["cobertura_percentual"] is not None]

    resultados: list[FileScore] = []
    for caminho, b in brutos.items():
        percentis = {
            "churn": percentile_rank(b["churn_commits"] + b["churn_linhas"] / 50, pool_churn),
            "complexidade": percentile_rank(
                b["complexidade_ciclomatica"] + b["complexidade_linhas"] / 50, pool_complexidade
            ),
            "historico_defeito": percentile_rank(b["historico_defeito"], pool_defeito),
            "autores": percentile_rank(b["autores_distintos"], pool_autores),
            "idade_recencia": (
                (1 - percentile_rank(b["idade_dias"] or 0, pool_idade))
                + (1 - percentile_rank(b["recencia_dias"] or 0, pool_recencia))
            )
            / 2,
            "acoplamento": percentile_rank(b["acoplamento_commits"], pool_acoplamento),
            "cobertura": (
                0.5
                if b["cobertura_percentual"] is None
                else 1 - percentile_rank(b["cobertura_percentual"], pool_cobertura)
            ),
        }

        peso_total = sum(pesos.get(k, 0) for k in percentis)
        escore = sum(percentis[k] * pesos.get(k, 0) for k in percentis) / peso_total if peso_total else 0.5

        nota = None
        if cold_starts[caminho]:
            # caso frio: poucos dados historicos tornam o percentil pouco
            # confiavel (ex: 2 commits sempre vao parecer "sem churn"), entao
            # em vez de devolver um numero enganosamente baixo, fixamos um
            # escore neutro e sinalizamos - nunca um zero silencioso
            escore = 0.5
            nota = "sem historico suficiente - escore provisorio, nao comparavel aos demais arquivos"
            faixa = "medio"
        else:
            faixa = "alto" if escore >= BAND_ALTO else "medio" if escore >= BAND_MEDIO else "baixo"

        resultados.append(
            FileScore(
                path=caminho,
                score=round(escore, 3),
                band=faixa,
                cold_start=cold_starts[caminho],
                note=nota,
                raw=b,
                percentiles={k: round(v, 3) for k, v in percentis.items()},
            )
        )

    resultados.sort(key=lambda r: r.score, reverse=True)

    relatorio = ScoreReport(
        computed_at=datetime.now(timezone.utc).isoformat(),
        since_period=since_period,
        window_from=since.isoformat(),
        window_to=ref.isoformat(),
        weights_path=str(weights_path),
        weights_hash=pesos_hash,
        repo_head=head_sha,
        files=resultados,
    )

    if use_cache:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(relatorio.model_dump_json(indent=2))

    return relatorio
