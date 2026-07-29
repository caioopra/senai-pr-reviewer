"""Conjunto de referencia (slide 29): compara um resultado conhecido contra
o atual e imprime o que regrediu. So usa checagens deterministicas (nenhuma
chamada de LLM) - e o que torna o comando reproduzivel e rapido o bastante
pra rodar toda hora, sem depender de cota de API nem virar flaky.

    uv run python -m pr_reviewer.bench
"""

import json
import time
from pathlib import Path

from rich.console import Console
from rich.table import Table

from pr_reviewer import config, telemetry
from pr_reviewer.qa_pipeline import deterministic_review
from pr_reviewer.risk import score
from pr_reviewer.testgen.schema import ScenarioSet

console = Console()

BENCH_DIR = config.PROJECT_ROOT / "benchmarks"
RESULTS_DIR = BENCH_DIR / "results"


class CaseResult:
    def __init__(self, nome: str, ok: bool, esperado, obtido):
        self.nome = nome
        self.ok = ok
        self.esperado = esperado
        self.obtido = obtido


def check_prs(expected: list[dict]) -> list[CaseResult]:
    resultados = []
    for caso in expected:
        n = caso["pr_number"]
        arquivos = json.loads((BENCH_DIR / "prs" / f"pr_{n}" / "files.json").read_text())
        achados = deterministic_review(arquivos)
        obtido = sorted(f.path for f in achados)
        esperado = sorted(caso["expected_finding_paths"])
        resultados.append(CaseResult(f"pr_{n}: achados deterministicos", obtido == esperado, esperado, obtido))
    return resultados


def check_tickets(expected: list[dict]) -> list[CaseResult]:
    resultados = []
    for caso in expected:
        issue = caso["issue"]
        path = config.FIXTURES_DIR / "recorded" / f"scenarios_{issue}.json"
        scenario_set = ScenarioSet.model_validate_json(path.read_text())

        n_cenarios = len(scenario_set.cenarios)
        n_bloqueantes = sum(1 for a in scenario_set.ambiguidades if a.bloqueante)

        resultados.append(
            CaseResult(f"issue {issue}: total de cenarios", n_cenarios == caso["expected_scenarios"], caso["expected_scenarios"], n_cenarios)
        )
        resultados.append(
            CaseResult(
                f"issue {issue}: ambiguidades bloqueantes",
                n_bloqueantes == caso["expected_blocking_ambiguities"],
                caso["expected_blocking_ambiguities"],
                n_bloqueantes,
            )
        )
    return resultados


def check_risk_top5(expected: list[str]) -> CaseResult:
    repo = config.FIXTURES_DIR / "history_repo"
    if not repo.exists():
        return CaseResult("mapa de risco: top 5", False, expected, "fixtures/history_repo nao existe - rode scripts/seed_history.py")
    relatorio = score.score_repo(repo, score.DEFAULT_WEIGHTS_PATH)
    top5 = [f.path for f in relatorio.files[:5]]
    return CaseResult("mapa de risco: top 5", top5 == expected, expected, top5)


def print_scoreboard(resultados: list[CaseResult]) -> None:
    tabela = Table(title="Placar do conjunto de referencia")
    tabela.add_column("caso")
    tabela.add_column("status")
    tabela.add_column("esperado")
    tabela.add_column("obtido")
    for r in resultados:
        status = "[green]OK[/green]" if r.ok else "[red]REGREDIU[/red]"
        tabela.add_row(r.nome, status, str(r.esperado), str(r.obtido))
    console.print(tabela)


def save_results(resultados: list[CaseResult]) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    destino = RESULTS_DIR / f"{int(time.time() * 1000)}.json"
    dados = {
        "versao_prompt": telemetry.prompt_version(),
        "total": len(resultados),
        "ok": sum(1 for r in resultados if r.ok),
        "casos": [{"nome": r.nome, "ok": r.ok, "esperado": r.esperado, "obtido": r.obtido} for r in resultados],
    }
    destino.write_text(json.dumps(dados, indent=2, ensure_ascii=False))
    return destino


def main() -> None:
    expected = json.loads((BENCH_DIR / "expected.json").read_text())

    resultados = check_prs(expected["prs"])
    resultados += check_tickets(expected["tickets"])
    resultados.append(check_risk_top5(expected["risk_top5"]))

    print_scoreboard(resultados)
    destino = save_results(resultados)

    regressoes = [r for r in resultados if not r.ok]
    console.print(f"\n[bold]{len(resultados) - len(regressoes)}/{len(resultados)} casos ok[/bold]")
    console.print(f"[dim]resultado gravado em {destino}[/dim]")

    if regressoes:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
