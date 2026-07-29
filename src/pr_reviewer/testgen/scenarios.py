"""Demo 1: gera cenarios de teste a partir do criterio de aceitacao do ticket.

    uv run python -m pr_reviewer.testgen.scenarios --issue 42
    uv run python -m pr_reviewer.testgen.scenarios --issue 43 --strict
"""

import argparse
import json

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from pr_reviewer import config
from pr_reviewer.testgen.prompts import SCENARIOS_SYSTEM_PROMPT
from pr_reviewer.testgen.schema import Scenario, ScenarioSet

console = Console()

# ordem canonica de exibicao/numeracao: o LLM nem sempre agrupa os tipos na
# mesma ordem entre execucoes (mesmo com temperature=0), entao o id final
# (SC-01, SC-02, ...) e decidido aqui, nao pelo modelo.
TIPO_ORDEM = ["caminho_feliz", "borda", "alternativo", "erro"]
TIPO_TITULO = {
    "caminho_feliz": "Caminho feliz",
    "alternativo": "Alternativo",
    "borda": "Borda",
    "erro": "Erro",
}
# dentro do grupo "borda", prazo/tempo vem antes de valor monetario/arredondamento
BORDA_PALAVRAS_TEMPO = ("hora", "prazo", "dia", "semana")
BORDA_PALAVRAS_DINHEIRO = ("centavo", "arredond", "r$", "valor")


def _texto_cenario(c: Scenario) -> str:
    return " ".join([c.titulo, c.criterio_origem, *c.given, *c.when, *c.then]).lower()


def _chave_borda(c: Scenario) -> int:
    texto = _texto_cenario(c)
    if any(p in texto for p in BORDA_PALAVRAS_TEMPO):
        return 0
    if any(p in texto for p in BORDA_PALAVRAS_DINHEIRO):
        return 1
    return 2


def reorder_scenarios(scenario_set: ScenarioSet) -> ScenarioSet:
    """Reordena e renumera os cenarios numa ordem canonica e deterministica,
    porque a ordem que o modelo devolve pode variar entre execucoes."""
    por_tipo: dict[str, list[Scenario]] = {tipo: [] for tipo in TIPO_ORDEM}
    for c in scenario_set.cenarios:
        por_tipo.setdefault(c.tipo, []).append(c)
    por_tipo["borda"].sort(key=_chave_borda)

    ordenados = [c for tipo in TIPO_ORDEM for c in por_tipo.get(tipo, [])]
    renumerados = [c.model_copy(update={"id": f"SC-{i:02d}"}) for i, c in enumerate(ordenados, start=1)]
    return scenario_set.model_copy(update={"cenarios": renumerados})

_generator = None


def _get_generator():
    # criacao adiada: --recorded e os testes nunca precisam de GEMINI_API_KEY
    global _generator
    if _generator is None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        config.require_gemini_key()
        llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash", temperature=0)
        _generator = llm.with_structured_output(ScenarioSet, method="json_schema")
    return _generator


def load_issue(issue_number: int) -> dict:
    path = config.FIXTURES_DIR / "issues" / f"{issue_number}.json"
    return json.loads(path.read_text())


def load_recorded(issue_number: int) -> ScenarioSet:
    path = config.FIXTURES_DIR / "recorded" / f"scenarios_{issue_number}.json"
    return ScenarioSet.model_validate_json(path.read_text())


def generate_scenarios(issue: dict) -> ScenarioSet:
    generator = _get_generator()
    ticket_text = f"# {issue['title']}\n\n{issue['body']}"
    return generator.invoke([
        ("system", SCENARIOS_SYSTEM_PROMPT),
        ("human", ticket_text),
    ])


def save_scenarios(issue_number: int, scenario_set: ScenarioSet) -> None:
    out_dir = config.PROJECT_ROOT / "out" / "scenarios"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"issue_{issue_number}.json"
    path.write_text(scenario_set.model_dump_json(indent=2))


TIPO_LEGENDA = {
    "caminho_feliz": "o fluxo principal, sem erro nem caso extremo",
    "borda": "limite exato de uma regra (prazo, valor, tamanho) - onde bugs de arredondamento e off-by-one se escondem",
    "alternativo": "fluxo que o sistema deve recusar (permissao, estado invalido, item ja processado)",
    "erro": "falha de algo externo ao sistema (rede, provedor de pagamento)",
}


def print_legenda_tipos() -> None:
    corpo = "\n".join(f"[bold]{TIPO_TITULO[t]}[/bold]: {TIPO_LEGENDA[t]}" for t in TIPO_ORDEM)
    console.print(Panel(corpo, title="Tipos de cenario", border_style="dim"))


def print_scenarios(scenario_set: ScenarioSet) -> None:
    por_tipo: dict[str, list] = {tipo: [] for tipo in TIPO_ORDEM}
    for c in scenario_set.cenarios:
        por_tipo.setdefault(c.tipo, []).append(c)

    for tipo in TIPO_ORDEM:
        cenarios = por_tipo.get(tipo, [])
        if not cenarios:
            continue
        table = Table(title=f"{TIPO_TITULO[tipo]} ({len(cenarios)})")
        table.add_column("id")
        table.add_column("titulo")
        table.add_column("then")
        table.add_column("observabilidade")
        for c in cenarios:
            table.add_row(c.id, c.titulo, "\n".join(c.then), c.observabilidade)
        console.print(table)


def print_ambiguities(scenario_set: ScenarioSet) -> None:
    if not scenario_set.ambiguidades:
        return
    for a in scenario_set.ambiguidades:
        marca = "[bold red]BLOQUEANTE[/bold red]" if a.bloqueante else "[yellow]nao bloqueante[/yellow]"
        interpretacoes = "\n".join(f"  - {i}" for i in a.interpretacoes)
        corpo = (
            f"[bold]trecho:[/bold] {a.trecho}\n"
            f"[bold]interpretacoes:[/bold]\n{interpretacoes}\n"
            f"[bold]impacto:[/bold] {a.impacto}\n"
            f"[bold]sugestao:[/bold] {a.sugestao} (default sugerido)\n"
            f"{marca}"
        )
        console.print(Panel(corpo, title="Ambiguidade", border_style="red" if a.bloqueante else "yellow"))


def print_uncovered(scenario_set: ScenarioSet) -> None:
    if scenario_set.criterios_nao_cobertos:
        corpo = "\n".join(f"- {c}" for c in scenario_set.criterios_nao_cobertos)
        console.print(Panel(corpo, title="Criterios nao cobertos"))
    else:
        console.print("[dim]nenhum criterio ficou de fora[/dim]")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--recorded", action="store_true")
    args = parser.parse_args()

    if args.recorded:
        scenario_set = load_recorded(args.issue)
    else:
        issue = load_issue(args.issue)
        console.print(f"[bold]Issue #{args.issue}[/bold]: {issue['title']}")
        scenario_set = generate_scenarios(issue)
        scenario_set = reorder_scenarios(scenario_set)

    bloqueado = args.strict and bool(scenario_set.ambiguidades)

    if bloqueado:
        console.print(
            "[bold red]GERACAO BLOQUEADA[/bold red]: --strict trata qualquer ambiguidade como bloqueante."
        )
        print_ambiguities(scenario_set)
        print_uncovered(scenario_set)
        return

    print_legenda_tipos()
    print_scenarios(scenario_set)
    print_ambiguities(scenario_set)
    print_uncovered(scenario_set)

    if scenario_set.cenarios:
        save_scenarios(args.issue, scenario_set)
        console.print(
            f"[dim]{len(scenario_set.cenarios)} cenarios gravados em out/scenarios/issue_{args.issue}.json - "
            f"a Demo 2 (testgen.oracle_check) le esse arquivo pra comparar duas formas de gerar teste "
            f"pra um desses cenarios.[/dim]"
        )


if __name__ == "__main__":
    main()
