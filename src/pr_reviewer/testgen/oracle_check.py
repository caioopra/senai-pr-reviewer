"""Demo 2: audita duas suites de teste (from-code vs from-criteria) geradas
para o mesmo cenario, comparando resultado contra o app com bug e contra o
corrigido, falhar-antes, assercoes fracas, cobertura e mutation score.

    uv run python -m pr_reviewer.testgen.oracle_check --scenario 3
    uv run mutmut run
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from pr_reviewer import config
from pr_reviewer.testgen import from_code, from_criteria, runner
from pr_reviewer.testgen.analysis import analyze_file
from pr_reviewer.testgen.schema import OracleAudit, Scenario, ScenarioSet, WeakAssertion

console = Console()

MODULO_ALVO = config.PROJECT_ROOT / "app" / "refunds.py"
FUNCAO_ALVO = "calculate_refund"  # cenario SC-03 e sobre esta funcao, nao sobre refund_order
REFERENCIA = [
    config.PROJECT_ROOT / "app" / "orders.py",
    config.PROJECT_ROOT / "app" / "refunds.py",
    config.PROJECT_ROOT / "app" / "payments.py",
]


def load_scenario_set(issue_number: int, recorded: bool) -> ScenarioSet:
    if recorded:
        path = config.FIXTURES_DIR / "recorded" / f"scenarios_{issue_number}.json"
    else:
        path = config.PROJECT_ROOT / "out" / "scenarios" / f"issue_{issue_number}.json"
    if not path.exists():
        raise SystemExit(f"{path} nao existe: rode a Demo 1 antes (testgen.scenarios --issue {issue_number})")
    return ScenarioSet.model_validate_json(path.read_text())


def find_scenario(scenario_set: ScenarioSet, n: int) -> Scenario:
    alvo = f"SC-{n:02d}"
    for c in scenario_set.cenarios:
        if c.id == alvo:
            return c
    raise SystemExit(f"cenario {alvo} nao encontrado no scenario set carregado")


PALAVRAS_ARREDONDAMENTO = ("centavo", "arredond")


def find_target_scenario(scenario_set: ScenarioSet, requested: int) -> Scenario:
    """Acha o cenario pedido por numero, mas confere que ele fala de estorno:
    MODULO_ALVO/FUNCAO_ALVO desta demo sao fixos (sempre calculate_refund), e o
    numero SC-NN nao e - a ordem vem do LLM (--recorded fixa em SC-03, mas uma
    geracao ao vivo pode inserir um cenario de borda a mais antes dele, ver
    reorder_scenarios em scenarios.py). Se o numero pedido nao bater, cai pro
    primeiro cenario de arredondamento do set em vez de auditar a coisa errada
    calada."""
    pedido = find_scenario(scenario_set, requested)

    def fala_de_arredondamento(c: Scenario) -> bool:
        # tipo "borda" + palavra de centavo/arredondamento: so isso descreve o
        # cenario de fronteira monetaria que calculate_refund tem bug (o mesmo
        # criterio usado em BORDA_PALAVRAS_DINHEIRO de scenarios.py). "r$"
        # sozinho pega demais - qualquer cenario de estorno normal menciona
        # valor em reais sem ser sobre o bug de arredondamento.
        if c.tipo != "borda":
            return False
        texto = " ".join([c.titulo, *c.then]).lower()
        return any(p in texto for p in PALAVRAS_ARREDONDAMENTO)

    if fala_de_arredondamento(pedido):
        return pedido

    for c in scenario_set.cenarios:
        if fala_de_arredondamento(c):
            console.print(
                f"[yellow]aviso:[/yellow] {pedido.id} ({pedido.titulo!r}) nao fala de "
                f"arredondamento/estorno - a numeracao mudou nesta geracao. Usando {c.id} "
                f"({c.titulo!r}) em vez disso, porque esta demo audita calculate_refund."
            )
            return c

    raise SystemExit(
        "nenhum cenario deste set fala de arredondamento/estorno; esta demo audita "
        "calculate_refund e precisa de um. Rode a Demo 1 de novo pro mesmo ticket."
    )


def get_from_code_suite(recorded: bool) -> Path:
    codigo = from_code.load_recorded("refunds") if recorded else from_code.generate_from_code(MODULO_ALVO)
    return from_code.save_suite("refunds", codigo)


def get_from_criteria_suite(scenario: Scenario, recorded: bool) -> Path:
    codigo = (
        from_criteria.load_recorded(scenario.id)
        if recorded
        else from_criteria.generate_from_criteria(scenario, REFERENCIA)
    )
    return from_criteria.save_suite(scenario.id, codigo)


def _falhou_antes(suite_path: Path) -> dict[str, bool]:
    """Por teste: falhou na base (antes do fix) e passa no fixed (depois).
    Um teste que passa nas duas variantes nao prova nada sobre a mudanca."""
    contra_base = runner.run_suite([suite_path], "base")
    contra_fixed = runner.run_suite([suite_path], "fixed")
    resultado = {}
    for nome in contra_base.tests:
        falhou_na_base = not contra_base.tests.get(nome, False)
        passa_no_fixed = contra_fixed.tests.get(nome, False)
        resultado[nome] = falhou_na_base and passa_no_fixed
    return resultado


def _mutmut_env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "LANG": "C.UTF-8",
    }


def mutation_score(suite_path: Path, timeout: int = 120) -> tuple[float | None, list[str]]:
    """Mutation testing isolado do app/refunds.py contra uma suite. Muta a
    versao corrigida (variants/fixed), nunca a com bug: mutmut exige que o
    baseline (sem mutacao) passe, e so a versao corrigida passa de verdade.

    O placar considera so os mutantes de FUNCAO_ALVO: refunds.py tambem tem
    refund_order, que nenhuma das duas suites testa de proposito para este
    cenario, e so acrescentaria ruido ao placar."""
    with tempfile.TemporaryDirectory(prefix="testgen_mutmut_") as tmp:
        temp_dir = Path(tmp)
        app_dir = temp_dir / "app"
        app_dir.mkdir()
        base_app = config.PROJECT_ROOT / "app"
        fixed_dir = config.PROJECT_ROOT / "variants" / "fixed"
        (app_dir / "__init__.py").write_text((base_app / "__init__.py").read_text())
        (app_dir / "payments.py").write_text((base_app / "payments.py").read_text())
        (app_dir / "orders.py").write_text((fixed_dir / "orders.py").read_text())
        (app_dir / "refunds.py").write_text((fixed_dir / "refunds.py").read_text())

        tests_dir = temp_dir / "tests"
        tests_dir.mkdir()
        (tests_dir / suite_path.name).write_text(suite_path.read_text())

        (temp_dir / "setup.cfg").write_text("[mutmut]\nsource_paths=app\nonly_mutate=app/refunds.py\n")

        env = _mutmut_env()
        try:
            subprocess.run(
                [sys.executable, "-m", "mutmut", "run"],
                cwd=temp_dir, env=env, capture_output=True, text=True, timeout=timeout,
            )
            listagem = subprocess.run(
                [sys.executable, "-m", "mutmut", "results", "--all", "true"],
                cwd=temp_dir, env=env, capture_output=True, text=True, timeout=30,
            )
        except subprocess.TimeoutExpired:
            return None, []

        mutantes = []
        for linha in listagem.stdout.splitlines():
            linha = linha.strip()
            if ":" not in linha or FUNCAO_ALVO not in linha:
                continue
            nome, status = (parte.strip() for parte in linha.rsplit(":", 1))
            mutantes.append((nome, status))

        if not mutantes:
            return None, []

        # qualquer status != killed e um mutante que a suite nao pegou (survived,
        # no tests, timeout, suspicious...): pra quem le o placar, "nao foi morto"
        # e o que importa, nao o motivo exato
        sobreviventes = [nome for nome, status in mutantes if status != "killed"]
        killed = len(mutantes) - len(sobreviventes)
        score = killed / len(mutantes)
        return score, sobreviventes


def audit_suite(nome_suite: str, suite_path: Path) -> tuple[OracleAudit, float | None]:
    contra_current = runner.run_suite([suite_path], "current", measure_coverage=True)
    contra_fixed = runner.run_suite([suite_path], "fixed")
    falhou_antes = _falhou_antes(suite_path)
    fracas = analyze_file(suite_path)
    score, sobreviventes = mutation_score(suite_path)

    audit = OracleAudit(
        suite=nome_suite,
        total_testes=len(contra_current.tests),
        passou_contra_current=len(contra_current.passed),
        passou_contra_fixed=len(contra_fixed.passed),
        falhou_antes=falhou_antes,
        assercoes_fracas=fracas,
        mutation_score=score,
        mutantes_sobreviventes=sobreviventes,
    )
    return audit, contra_current.coverage_percent


def print_weak_assertions(nome_suite: str, fracas: list[WeakAssertion]) -> None:
    if not fracas:
        console.print(f"[dim]{nome_suite}: nenhuma assercao fraca detectada[/dim]")
        return
    table = Table(title=f"Assercoes fracas: {nome_suite}")
    table.add_column("linha")
    table.add_column("regra")
    table.add_column("trecho")
    for f in fracas:
        table.add_row(str(f.line), f.regra, f.trecho)
    console.print(table)


def print_survivors(nome_suite: str, audit: OracleAudit) -> None:
    if audit.mutation_score is None:
        console.print(f"[dim]{nome_suite}: mutation score nao calculado[/dim]")
        return
    if not audit.mutantes_sobreviventes:
        console.print(f"[green]{nome_suite}: nenhum mutante sobreviveu[/green]")
        return
    console.print(f"[red]{nome_suite}: mutantes sobreviventes (o teste nao percebe a mudanca):[/red]")
    for nome in audit.mutantes_sobreviventes:
        console.print(f"  - {nome}")


def print_falhou_antes(nome_suite: str, audit: OracleAudit) -> None:
    reprovados = [nome for nome, ok in audit.falhou_antes.items() if not ok]
    if not reprovados:
        console.print(f"[dim]{nome_suite}: todos os testes falham na base e passam no fixed[/dim]")
        return
    console.print(
        f"[yellow]{nome_suite}: {len(reprovados)} teste(s) passam tanto na base quanto no fixed "
        f"(nao provam a mudanca):[/yellow]"
    )
    for nome in reprovados:
        console.print(f"  - {nome}")


LEGENDA_METRICAS = {
    "falhou_antes (prova a mudanca)": (
        "por teste: falha no app com bug e passa no corrigido. Um teste que passa "
        "nos dois nao prova que a mudanca resolveu nada."
    ),
    "assercoes fracas": (
        "quantas assercoes so conferem que \"algo aconteceu\" (truthiness, mock "
        "chamado) em vez do valor certo - ver testgen/analysis.py"
    ),
    "cobertura": "% de app/refunds.py exercitado pela suite (rodando contra o app atual, com bug)",
    "mutation score": (
        "% dos mutantes (bugs simulados pelo mutmut) que a suite matou. Baixo "
        "score = a suite deixaria bugs parecidos passar sem perceber"
    ),
    "mutantes sobreviventes": "mutantes que a suite nao matou - a lista concreta por tras do mutation score",
}


def print_legenda_metricas() -> None:
    corpo = "\n".join(f"[bold]{k}[/bold]: {v}" for k, v in LEGENDA_METRICAS.items())
    console.print(Panel(corpo, title="O que cada linha da tabela mede", border_style="dim"))


def print_comparative_table(audits: dict[str, OracleAudit], coverages: dict[str, float | None]) -> None:
    table = Table(title="Comparativo from-code vs from-criteria")
    table.add_column("metrica")
    nomes = list(audits.keys())
    for nome in nomes:
        table.add_column(nome)

    def linha(rotulo: str, valores: list[str]) -> None:
        table.add_row(rotulo, *valores)

    linha("total de testes", [str(audits[n].total_testes) for n in nomes])
    linha("passou contra app/ (com bug)", [str(audits[n].passou_contra_current) for n in nomes])
    linha("passou contra fixed", [str(audits[n].passou_contra_fixed) for n in nomes])
    linha(
        "falhou_antes (prova a mudanca)",
        [f"{sum(audits[n].falhou_antes.values())}/{len(audits[n].falhou_antes)}" for n in nomes],
    )
    linha("assercoes fracas", [str(len(audits[n].assercoes_fracas)) for n in nomes])
    linha("cobertura", [f"{coverages[n]:.0f}%" if coverages[n] is not None else "n/d" for n in nomes])
    linha(
        "mutation score",
        [f"{audits[n].mutation_score:.0%}" if audits[n].mutation_score is not None else "n/d" for n in nomes],
    )
    linha("mutantes sobreviventes", [str(len(audits[n].mutantes_sobreviventes)) for n in nomes])
    console.print(table)


def print_quick_check(suites: dict[str, Path], variant: str) -> None:
    table = Table(title=f"Resultado contra a variante: {variant}")
    table.add_column("suite")
    table.add_column("passou")
    table.add_column("total")
    for nome, path in suites.items():
        r = runner.run_suite([path], variant)
        table.add_row(nome, str(len(r.passed)), str(len(r.tests)))
    console.print(table)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", type=int, required=True)
    parser.add_argument("--issue", type=int, default=42)
    parser.add_argument("--recorded", action="store_true")
    parser.add_argument("--against", choices=["current", "base", "fixed"], default=None)
    parser.add_argument("--suite", choices=["from-code", "from-criteria", "both"], default="both")
    args = parser.parse_args()

    scenario_set = load_scenario_set(args.issue, args.recorded)
    scenario = find_target_scenario(scenario_set, args.scenario)
    console.print(f"[bold]Cenario {scenario.id}[/bold]: {scenario.titulo}")
    console.print(
        "[dim]Gerando duas suites pro mesmo cenario: from-code (le so o codigo, "
        "sem saber a regra de negocio) e from-criteria (trata o \"then\" do "
        "cenario como contrato). Depois auditamos as duas contra o app com bug, "
        "o corrigido, e mutation testing.[/dim]\n"
    )

    suites: dict[str, Path] = {}
    if args.suite in ("from-code", "both"):
        suites["from-code"] = get_from_code_suite(args.recorded)
    if args.suite in ("from-criteria", "both"):
        suites["from-criteria"] = get_from_criteria_suite(scenario, args.recorded)

    if args.against:
        print_quick_check(suites, args.against)
        return

    audits: dict[str, OracleAudit] = {}
    coverages: dict[str, float | None] = {}
    for nome, path in suites.items():
        console.print(f"[bold]Auditando suite {nome}[/bold] ({path})")
        audit, cobertura = audit_suite(nome, path)
        audits[nome] = audit
        coverages[nome] = cobertura
        print_falhou_antes(nome, audit)
        print_weak_assertions(nome, audit.assercoes_fracas)
        print_survivors(nome, audit)
        console.print()

    print_comparative_table(audits, coverages)
    print_legenda_metricas()


if __name__ == "__main__":
    main()
