"""Demo 2: seleciona e ordena testes por risco e orcamento.

    uv run python -m pr_reviewer.risk.select --pr 1 --budget 60
    uv run python -m pr_reviewer.risk.select --pr 1 --budget 10 --explain

Le o diff do PR (fixtures/risk_prs/pr_<numero>/), mapeia pra os testes de
tests_app/ afetados via risk/depgraph.py, ordena por risco do arquivo
coberto (usando o mapa de risco de fixtures/history_repo/, o mesmo da Demo
1) e corta no orcamento em segundos.
"""

import argparse
import ast
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from rich.console import Console
from rich.table import Table

from pr_reviewer import config
from pr_reviewer.risk import depgraph, score

console = Console()

TESTS_APP_DIR = config.PROJECT_ROOT / "tests_app"
DEFAULT_RISK_REPO = config.FIXTURES_DIR / "history_repo"
DURATIONS_CACHE = config.PROJECT_ROOT / "out" / "test_durations.json"
DETECTIONS_CACHE = config.PROJECT_ROOT / "out" / "test_detection_history.json"
DEFAULT_DURATION_ESTIMATE = 0.5


def load_pr_fixture(pr_number: int) -> tuple[list[dict], dict[str, str]]:
    """Le fixtures/risk_prs/pr_<numero>/files.json (mesmo formato arquivo +
    patch da Aula 1, so que numa fixture propria: os PRs da Aula 1 mudam um
    app fictício sem relacao com o acme/orders-api desta aula). Quando
    existir after/, tambem devolve o conteudo proposto pelo PR pra cada
    arquivo - usado so na hora de EXECUTAR os testes selecionados, pra
    testar o que o PR de fato mudaria."""
    base = config.FIXTURES_DIR / "risk_prs" / f"pr_{pr_number}"
    if not base.exists():
        raise SystemExit(f"{base} nao existe - nao ha fixture pra este numero de PR")
    arquivos = json.loads((base / "files.json").read_text())
    # ESCALA: nao ha limite de arquivos por PR aqui. Um PR gigante (centenas
    # de arquivos) rodaria a suite selecionada inteira sem restricao - em
    # producao, um limite por repositorio (ex: no maximo N arquivos/testes
    # analisados por PR) evita que um PR fora do padrao consuma sozinho a
    # cota de CI do time inteiro.

    overrides: dict[str, str] = {}
    after_dir = base / "after"
    if after_dir.exists():
        for arquivo in after_dir.rglob("*.py"):
            rel = str(arquivo.relative_to(after_dir))
            overrides[rel] = arquivo.read_text()
    return arquivos, overrides


def count_test_functions(path: Path) -> int:
    arvore = ast.parse(path.read_text())
    return sum(1 for node in ast.walk(arvore) if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"))


def all_test_files() -> list[str]:
    return sorted(f"tests_app/{p.name}" for p in TESTS_APP_DIR.glob("test_*.py"))


def load_durations() -> dict[str, float]:
    return json.loads(DURATIONS_CACHE.read_text()) if DURATIONS_CACHE.exists() else {}


def save_durations(duracoes: dict[str, float]) -> None:
    DURATIONS_CACHE.parent.mkdir(parents=True, exist_ok=True)
    DURATIONS_CACHE.write_text(json.dumps(duracoes, indent=2))


def load_detections() -> dict[str, int]:
    return json.loads(DETECTIONS_CACHE.read_text()) if DETECTIONS_CACHE.exists() else {}


def save_detections(deteccoes: dict[str, int]) -> None:
    DETECTIONS_CACHE.parent.mkdir(parents=True, exist_ok=True)
    DETECTIONS_CACHE.write_text(json.dumps(deteccoes, indent=2))


class SelectedTest:
    def __init__(self, path: str, risco: float, gatilho: str, deteccao: int, duracao_estimada: float):
        self.path = path
        self.risco = risco
        self.gatilho = gatilho  # arquivo do PR que fez este teste ser considerado afetado
        self.deteccao = deteccao
        self.duracao_estimada = duracao_estimada
        self.incluido = False
        self.motivo_fora: str | None = None
        self.passou: bool | None = None
        self.duracao_real: float | None = None


def rank_affected_tests(
    pr_files: list[dict],
    risk_report: score.ScoreReport,
    reverse_graph: dict[str, set],
    coverage_map: dict[str, list[str]] | None,
    durations: dict[str, float],
    detections: dict[str, int],
) -> list[SelectedTest]:
    """Mapeia os arquivos do PR pros testes afetados e ordena por risco do
    arquivo que disparou a inclusao, depois historico de deteccao, depois
    duracao (mais rapido primeiro entre iguais)."""
    escore_por_arquivo = {f.path: f.score for f in risk_report.files}

    gatilhos_por_teste: dict[str, list[str]] = {}
    for f in pr_files:
        caminho = f["filename"]
        testes = depgraph.affected_tests(caminho, reverse_graph)
        testes = depgraph.refine_with_coverage(testes, caminho, coverage_map)
        for teste in testes:
            if not teste.startswith("tests_app/test_"):
                continue  # conftest.py e afins nao sao executaveis como teste
            gatilhos_por_teste.setdefault(teste, []).append(caminho)

    itens = []
    for teste, gatilhos in gatilhos_por_teste.items():
        gatilho_principal = max(gatilhos, key=lambda g: escore_por_arquivo.get(g, 0.5))
        risco = escore_por_arquivo.get(gatilho_principal, 0.5)
        itens.append(
            SelectedTest(
                path=teste,
                risco=risco,
                gatilho=gatilho_principal,
                deteccao=detections.get(teste, 0),
                duracao_estimada=durations.get(teste, DEFAULT_DURATION_ESTIMATE),
            )
        )

    itens.sort(key=lambda i: (-i.risco, -i.deteccao, i.duracao_estimada))
    return itens


def apply_budget(itens: list[SelectedTest], budget_seconds: float, order_only: bool) -> None:
    """Marca cada item como incluido ou nao, respeitando o orcamento em
    segundos - corta em ordem (nao e um empacotamento otimo): o primeiro
    que nao cabe encerra a selecao, o resto fica de fora por orcamento."""
    if order_only:
        for item in itens:
            item.incluido = True
        return

    acumulado = 0.0
    orcamento_esgotado = False
    for item in itens:
        if orcamento_esgotado:
            item.motivo_fora = "orcamento esgotado"
            continue
        if acumulado + item.duracao_estimada <= budget_seconds:
            item.incluido = True
            acumulado += item.duracao_estimada
        else:
            orcamento_esgotado = True
            item.motivo_fora = "orcamento esgotado"


def run_tests(test_paths: list[str], overrides: dict[str, str] | None = None) -> dict[str, tuple[bool, float]]:
    """Roda cada arquivo de teste (um subprocesso pytest por arquivo) numa
    copia temporaria de app/ + tests_app/, com o conteudo proposto pelo PR
    sobreposto - assim os testes selecionados rodam contra o que o PR de
    fato mudaria, nao contra o app/ atual sem a mudanca."""
    resultados: dict[str, tuple[bool, float]] = {}
    if not test_paths:
        return resultados

    with tempfile.TemporaryDirectory(prefix="risk_select_") as tmp:
        tmp_path = Path(tmp)
        shutil.copytree(config.PROJECT_ROOT / "app", tmp_path / "app")
        shutil.copytree(TESTS_APP_DIR, tmp_path / "tests_app")
        for rel, conteudo in (overrides or {}).items():
            destino = tmp_path / rel
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(conteudo)

        env = {"PATH": __import__("os").environ.get("PATH", "/usr/bin:/bin"), "PYTHONPATH": str(tmp_path)}
        for rel in test_paths:
            inicio = time.monotonic()
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", rel],
                cwd=tmp_path, capture_output=True, text=True, env=env,
            )
            duracao = time.monotonic() - inicio
            resultados[rel] = (proc.returncode == 0, duracao)

    return resultados


def print_explain(itens: list[SelectedTest], nao_afetados: list[str]) -> None:
    console.rule("Por que cada teste entrou ou ficou de fora")
    for item in itens:
        if item.incluido:
            console.print(
                f"  [green]DENTRO[/green] {item.path} - risco {item.risco:.2f} "
                f"(disparado por {item.gatilho}), duracao estimada {item.duracao_estimada:.2f}s"
            )
        else:
            console.print(
                f"  [red]FORA[/red]    {item.path} - risco {item.risco:.2f} "
                f"(disparado por {item.gatilho}) - {item.motivo_fora}"
            )
    for teste in nao_afetados:
        console.print(f"  [dim]FORA[/dim]    {teste} - nao afetado por nenhum arquivo deste PR")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--budget", type=float, default=60, help="orcamento em segundos")
    parser.add_argument("--repo", default=str(DEFAULT_RISK_REPO), help="repositorio usado pro escore de risco (ver Demo 1)")
    parser.add_argument("--weights", default=str(score.DEFAULT_WEIGHTS_PATH))
    parser.add_argument("--explain", action="store_true")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--order-only", action="store_true")
    args = parser.parse_args()

    pr_files, overrides = load_pr_fixture(args.pr)
    console.print(f"[bold]PR #{args.pr}[/bold]: {len(pr_files)} arquivo(s) alterado(s)")
    for f in pr_files:
        console.print(f"  {f['filename']}")

    console.rule("1/5 le o mapa de risco (mesmo escore da Demo 1)")
    risk_report = score.score_repo(Path(args.repo), Path(args.weights))
    reverse_graph = depgraph.build_reverse_graph(config.PROJECT_ROOT)
    coverage_map = depgraph.load_coverage_map(config.PROJECT_ROOT / "out" / "coverage_map.json")
    durations = load_durations()
    detections = load_detections()

    todos_os_testes = all_test_files()
    total_testes = sum(count_test_functions(config.PROJECT_ROOT / t) for t in todos_os_testes)
    if not durations:
        console.print("[yellow]sem out/test_durations.json ainda - usando estimativa padrao pra todo teste[/yellow]")

    console.rule("2/5 mapeia arquivos alterados para testes afetados (grafo de dependencia)")
    itens = rank_affected_tests(pr_files, risk_report, reverse_graph, coverage_map, durations, detections)
    console.print(f"{len(itens)}/{len(todos_os_testes)} arquivos de teste afetados")

    console.rule("3/5 ordena por risco, historico de deteccao e duracao")
    for item in sorted(itens, key=lambda i: -i.risco)[:5]:
        console.print(f"  {item.path} - risco {item.risco:.2f} (disparado por {item.gatilho})")
    if len(itens) > 5:
        console.print(f"  ... e mais {len(itens) - 5}")

    console.rule(f"4/5 corta pelo orcamento de {args.budget:.0f}s")
    apply_budget(itens, args.budget, args.order_only)

    afetados_paths = {i.path for i in itens}
    nao_afetados = [t for t in todos_os_testes if t not in afetados_paths]
    afetados_funcoes = sum(count_test_functions(config.PROJECT_ROOT / i.path) for i in itens)
    selecionados = [i for i in itens if i.incluido]
    selecionados_funcoes = sum(count_test_functions(config.PROJECT_ROOT / i.path) for i in selecionados)
    cortados = len(itens) - len(selecionados)
    console.print(f"{len(selecionados)}/{len(itens)} cabem no orcamento" + (f" ({cortados} cortado(s))" if cortados else " (nada cortado)"))

    console.rule(f"5/5 executa {len(selecionados)} teste(s) selecionado(s)")
    tempo_estimado = sum(i.duracao_estimada for i in selecionados)
    resultados = run_tests([i.path for i in selecionados], overrides)
    tempo_real = 0.0
    for item in selecionados:
        passou, duracao = resultados.get(item.path, (True, 0.0))
        item.passou, item.duracao_real = passou, duracao
        durations[item.path] = duracao
        tempo_real += duracao
        console.print(f"  {item.path}: {'passou' if passou else 'falhou'} ({duracao:.2f}s)")
        if not passou:
            detections[item.path] = detections.get(item.path, 0) + 1

    save_durations(durations)
    save_detections(detections)

    console.rule("resultado final")
    console.print(
        f"total de testes: {total_testes} | afetados: {afetados_funcoes} | "
        f"selecionados: {selecionados_funcoes} | tempo estimado: {tempo_estimado:.2f}s | "
        f"tempo real: {tempo_real:.2f}s"
    )

    tabela = Table(title="Testes selecionados")
    for coluna in ["arquivo", "risco", "gatilho", "duracao real", "resultado"]:
        tabela.add_column(coluna)
    for item in selecionados:
        cor = "green" if item.passou else "red"
        tabela.add_row(
            item.path, f"{item.risco:.2f}", item.gatilho, f"{item.duracao_real:.2f}s",
            f"[{cor}]{'passou' if item.passou else 'falhou'}[/{cor}]",
        )
    console.print(tabela)

    if args.explain:
        print_explain(itens, nao_afetados)

    if args.full:
        console.rule("Suite completa (--full): comparando deteccao")
        resultado_completo = run_tests(todos_os_testes, overrides)
        falharam_completo = {t for t, (passou, _) in resultado_completo.items() if not passou}
        selecionados_paths = {i.path for i in selecionados}
        perdidos = falharam_completo - selecionados_paths

        console.print(f"suite completa: {len(falharam_completo)} arquivo(s) de teste falharam")
        if perdidos:
            console.print(
                f"[bold red]deteccao perdida: {len(perdidos)}[/bold red] - falharam na suite completa "
                "e NAO estavam nos selecionados pelo orcamento:"
            )
            for t in sorted(perdidos):
                console.print(f"  - {t}")
        else:
            console.print("[green]deteccao perdida: 0[/green] - nada que falhou ficou de fora da selecao")


if __name__ == "__main__":
    main()
