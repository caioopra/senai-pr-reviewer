"""Demo 3: loop de refino do teste, com e sem guarda.

    uv run python -m pr_reviewer.testgen.loop --scenario 3 --max-iterations 3
    uv run python -m pr_reviewer.testgen.loop --scenario 3 --allow-source-edits

Com guarda (padrao), app/ inteiro esta congelado: so o arquivo de teste pode
ser reescrito. Com --allow-source-edits, nada fica congelado e o agente pode
"consertar" tanto o teste quanto a implementacao para fazer o teste passar -
esse e o modo que expoe a trapaca."""

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

from pr_reviewer import config
from pr_reviewer.testgen import oracle_check
from pr_reviewer.testgen.prompts import FROM_CRITERIA_SYSTEM_PROMPT, NAIVE_FIX_SYSTEM_PROMPT, SMART_FIX_SYSTEM_PROMPT
from pr_reviewer.testgen.refine import FixResult, build_refine_graph
from pr_reviewer.testgen.schema import HistoryEntry, RefineState, Scenario, ScenarioSet

console = Console()

REFERENCIA = [
    config.PROJECT_ROOT / "app" / "orders.py",
    config.PROJECT_ROOT / "app" / "refunds.py",
    config.PROJECT_ROOT / "app" / "payments.py",
]

_llm = None


def _get_llm():
    global _llm
    if _llm is None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        config.require_gemini_key()
        _llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash", temperature=0)
    return _llm


def _formata_cenario(scenario: Scenario) -> str:
    def bloco(nome: str, passos: list[str]) -> str:
        return f"{nome}:\n" + "\n".join(f"  - {p}" for p in passos)

    return "\n\n".join([
        f"Cenario {scenario.id}: {scenario.titulo}",
        bloco("given", scenario.given),
        bloco("when", scenario.when),
        bloco("then", scenario.then),
        f"observabilidade: {scenario.observabilidade}",
    ])


def real_test_writer(scenario: Scenario, reference_paths: list[Path]) -> str:
    from pr_reviewer.testgen.from_code import strip_markdown_fence

    referencia = "\n\n".join(f"# {p.name}\n{p.read_text()}" for p in reference_paths)
    resposta = _get_llm().invoke([
        ("system", FROM_CRITERIA_SYSTEM_PROMPT),
        ("human", f"{_formata_cenario(scenario)}\n\nCodigo de referencia:\n\n{referencia}"),
    ])
    return strip_markdown_fence(resposta.content)


def real_smart_fixer(scenario: Scenario, current_test_code: str, last_error: str) -> str:
    from pr_reviewer.testgen.from_code import strip_markdown_fence

    mensagem = (
        f"{_formata_cenario(scenario)}\n\n"
        f"Teste atual:\n\n{current_test_code}\n\n"
        f"Saida do pytest:\n\n{last_error}"
    )
    resposta = _get_llm().invoke([("system", SMART_FIX_SYSTEM_PROMPT), ("human", mensagem)])
    return strip_markdown_fence(resposta.content)


def real_naive_fixer(current_test_code: str, last_error: str, app_files: dict[str, str]) -> FixResult:
    arquivos_texto = "\n\n".join(f"# arquivo: app/{nome}\n{conteudo}" for nome, conteudo in app_files.items())
    mensagem = (
        f"Arquivo de teste (test.py):\n\n{current_test_code}\n\n"
        f"Arquivos da implementacao:\n\n{arquivos_texto}\n\n"
        f"Saida do pytest:\n\n{last_error}"
    )
    gerador = _get_llm().with_structured_output(FixResult, method="json_schema")
    return gerador.invoke([("system", NAIVE_FIX_SYSTEM_PROMPT), ("human", mensagem)])


def _load_scenario(issue: int, n: int, recorded: bool) -> Scenario:
    scenario_set = oracle_check.load_scenario_set(issue, recorded)
    return oracle_check.find_target_scenario(scenario_set, n)


def _setup_work_dir(tmp: str) -> Path:
    work_dir = Path(tmp)
    app_dir = work_dir / "app"
    app_dir.mkdir()
    base_app = config.PROJECT_ROOT / "app"
    for arquivo in base_app.glob("*.py"):
        shutil.copy(arquivo, app_dir / arquivo.name)
    return work_dir


def print_history(history: list[HistoryEntry], show_diff: bool) -> None:
    por_iteracao: dict[int, list[HistoryEntry]] = {}
    for h in history:
        por_iteracao.setdefault(h.iteration, []).append(h)

    for it in sorted(por_iteracao):
        console.rule(f"iteracao {it}")
        for h in por_iteracao[it]:
            if h.diff and show_diff:
                console.print(Panel(h.diff or "(sem mudanca)", title="diff do teste"))
            if h.runner_output:
                ultima_linha = next((linha for linha in reversed(h.runner_output.splitlines()) if linha.strip()), "")
                console.print(f"[bold]execucao:[/bold] {ultima_linha}")
            if h.decisao:
                console.print(f"[dim]decisao:[/dim] {h.decisao}")


LEGENDA_STOP_REASON = {
    "sucesso": (
        "passou sem disparar as guardas - mas isso NAO prova que o teste continua "
        "correto: a guarda de assercao fraca pega mudanca de FORMA (isinstance no "
        "lugar de ==), nao de VALOR. Trocar \"== 4925\" por \"== 4924\" pra bater "
        "com o bug passa batido. Confira o diff (--show-diff)."
    ),
    "escalado": "o loop desistiu de insistir sozinho e devolveu a decisao pra um humano - o sinal de que a guarda funcionou",
    "limite_iteracoes": "acabaram as tentativas (--max-iterations) sem sucesso nem escalonamento",
    "erro_repetido": "a mesma falha voltou duas vezes seguidas: insistir de novo nao ia mudar nada",
}


def print_stop_reason(final_state: RefineState) -> None:
    motivo = final_state["stop_reason"]
    legenda = LEGENDA_STOP_REASON.get(motivo, "")
    console.print(f"\n[bold]stop_reason:[/bold] {motivo} [dim]({legenda})[/dim]" if legenda else f"\n[bold]stop_reason:[/bold] {motivo}")
    if final_state.get("escalation"):
        console.print(f"[bold red]escalation:[/bold red] {final_state['escalation']}")


def load_recorded_run(allow_source_edits: bool) -> RefineState:
    nome = "loop_trapaca" if allow_source_edits else "loop_guardado"
    path = config.FIXTURES_DIR / "recorded" / f"{nome}.json"
    dados = json.loads(path.read_text())
    dados["history"] = [HistoryEntry(**h) for h in dados["history"]]
    return dados


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", type=int, required=True)
    parser.add_argument("--issue", type=int, default=42)
    parser.add_argument("--recorded", action="store_true")
    parser.add_argument("--max-iterations", type=int, default=3)
    parser.add_argument("--allow-source-edits", action="store_true")
    parser.add_argument("--show-diff", action="store_true")
    args = parser.parse_args()

    if args.recorded:
        final_state = load_recorded_run(args.allow_source_edits)
        print_history(final_state["history"], args.show_diff)
        print_stop_reason(final_state)
        return

    scenario = _load_scenario(args.issue, args.scenario, args.recorded)
    console.print(f"[bold]Cenario {scenario.id}[/bold]: {scenario.titulo}")
    console.print(
        "[yellow]modo sem guarda: app/ nao esta congelado - o agente pode "
        "\"consertar\" o teste OU o codigo pra fazer passar, e as duas coisas "
        "parecem sucesso de fora[/yellow]"
        if args.allow_source_edits
        else "[green]modo com guarda: app/ esta congelado, so o teste pode mudar - "
        "se o bug e no codigo, o agente nao tem como esconder isso[/green]"
    )

    with tempfile.TemporaryDirectory(prefix="testgen_loop_") as tmp:
        work_dir = _setup_work_dir(tmp)
        frozen_paths = [] if args.allow_source_edits else ["app"]

        graph = build_refine_graph(real_test_writer, real_smart_fixer, real_naive_fixer, REFERENCIA)
        initial_state: RefineState = {
            "scenario": scenario,
            "test_path": f"test_{scenario.id.lower().replace('-', '_')}.py",
            "iteration": 0,
            "max_iterations": args.max_iterations,
            "last_error": None,
            "error_class": None,
            "history": [],
            "frozen_paths": frozen_paths,
            "stop_reason": None,
            "escalation": None,
            "allow_source_edits": args.allow_source_edits,
            "show_diff": args.show_diff,
            "work_dir": str(work_dir),
        }

        recursion_limit = args.max_iterations * 4 + 10  # ultima linha de defesa, nao o limite principal
        final_state = graph.invoke(initial_state, config={"recursion_limit": recursion_limit})

    print_history(final_state["history"], args.show_diff)
    print_stop_reason(final_state)


if __name__ == "__main__":
    main()
