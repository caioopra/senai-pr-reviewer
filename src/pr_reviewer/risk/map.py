"""Demo 1: mapa de risco por arquivo.

    uv run python -m pr_reviewer.risk.map --top 15
    uv run python -m pr_reviewer.risk.map --top 15 --weights weights_churn.toml
"""

import argparse
import subprocess
from pathlib import Path

from rich.console import Console
from rich.table import Table

from pr_reviewer import config
from pr_reviewer.risk import calibrate, score

console = Console()

DEFAULT_REPO = config.FIXTURES_DIR / "history_repo"
INCIDENTS_PATH = config.FIXTURES_DIR / "incidents.json"
COR_FAIXA = {"alto": "red", "medio": "yellow", "baixo": "green"}

# classificar impacto custa uma chamada de LLM por arquivo, e o free tier do
# gemini-2.5-flash-lite e de poucas requisicoes por dia (ver README) - por
# isso so os N primeiros do ranking sao classificados, nunca a tabela
# inteira, mesmo que --top peca mais linhas
MAX_CLASSIFICADOS_POR_LLM = 3


def formata_linha(f: score.FileScore, impacto) -> list[str]:
    b = f.raw
    churn = f"{b['churn_commits']}c/{b['churn_linhas']}l"
    complexidade = f"{b['complexidade_ciclomatica']}/{b['complexidade_linhas']}l"
    defeito = str(b["historico_defeito"])
    autores = f"{b['autores_distintos']} ({b['autores_concentracao']:.0%})"
    idade_recencia = f"{b['idade_dias']}d / {b['recencia_dias']}d"
    acoplamento = str(b["acoplamento_commits"])
    cobertura = f"{b['cobertura_percentual']:.0f}%" if b["cobertura_percentual"] is not None else "n/d"
    classe_impacto = impacto.classe_de_impacto if impacto else "-"
    cor = COR_FAIXA.get(f.band, "white")
    faixa = f"[{cor}]{f.band}[/{cor}]" + (" (caso frio)" if f.cold_start else "")

    return [f.path, churn, complexidade, defeito, autores, idade_recencia, acoplamento, cobertura, classe_impacto, f"{f.score:.3f}", faixa]


def print_table(relatorio: score.ScoreReport, impactos: dict, top: int) -> None:
    tabela = Table(title=f"Mapa de risco - {relatorio.repo_head[:8]} - janela {relatorio.since_period}")
    for coluna in ["arquivo", "churn", "complexidade", "defeito", "autores", "idade/recencia", "acoplamento", "cobertura", "impacto", "escore", "faixa"]:
        tabela.add_column(coluna)

    for f in relatorio.files[:top]:
        tabela.add_row(*formata_linha(f, impactos.get(f.path)))

    console.print(tabela)
    console.print(
        f"[dim]{len(relatorio.files)} arquivos analisados, pesos de {relatorio.weights_path} "
        f"(hash {relatorio.weights_hash}), janela {relatorio.window_from} a {relatorio.window_to}[/dim]"
    )
    for f in relatorio.files[:top]:
        if f.cold_start and f.note:
            console.print(f"[yellow]nota:[/yellow] {f.path} - {f.note}")


def print_explanations(top_files: list[score.FileScore], impactos: dict) -> None:
    console.rule("Por que os tres primeiros sao os mais arriscados")
    for f in top_files:
        impacto = impactos.get(f.path)
        if impacto is None:
            continue
        console.print(f"[bold]{f.path}[/bold] - escore {f.score:.3f}, impacto {impacto.classe_de_impacto}")
        console.print(f"  {impacto.justificativa}")
        console.print(f"  sinais: {', '.join(impacto.sinais_de_impacto)}\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=str(DEFAULT_REPO))
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--weights", default=str(score.DEFAULT_WEIGHTS_PATH))
    parser.add_argument("--since", default="12 meses")
    parser.add_argument("--no-llm", action="store_true")
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo)
    if not (repo / ".git").exists():
        console.print(f"[red]{repo} nao parece um repositorio git (falta .git/).[/red]")
        raise SystemExit(1)

    console.print(f"[dim]lendo historico de {repo} (janela: {args.since})...[/dim]")
    try:
        relatorio = score.score_repo(repo, Path(args.weights), args.since)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise SystemExit(1)
    except subprocess.CalledProcessError as exc:
        console.print(f"[red]falha ao ler o historico de {repo}: {exc.stderr or exc}[/red]")
        raise SystemExit(1)
    console.print(
        f"[dim]{len(relatorio.files)} arquivos: churn, complexidade, historico de defeito, autores, "
        f"idade/recencia, acoplamento e cobertura extraidos e normalizados por percentil, combinados "
        f"pelos pesos de {args.weights}[/dim]"
    )

    if args.json:
        print(relatorio.model_dump_json(indent=2))
        return

    incidentes = calibrate.load_incidents(INCIDENTS_PATH) if INCIDENTS_PATH.exists() else []

    impactos = {}
    if not args.no_llm:
        from pr_reviewer.risk import impact

        config.require_gemini_key()
        alvos = relatorio.files[:MAX_CLASSIFICADOS_POR_LLM]
        console.print(f"[dim]classificando impacto de negocio (LLM) para os {len(alvos)} primeiros...[/dim]")
        for i, f in enumerate(alvos, 1):
            console.print(f"  {i}/{len(alvos)} {f.path}...")
            impactos[f.path] = impact.classify_impact(repo, f.path, incidentes)
            console.print(f"      -> {impactos[f.path].classe_de_impacto}")

    print_table(relatorio, impactos, args.top)

    if args.no_llm:
        console.print(
            "[dim]--no-llm: tabela sem classe de impacto e sem explicacao "
            "(so os sinais deterministicos)[/dim]"
        )
    else:
        print_explanations(relatorio.files[:3], impactos)

    if args.calibrate:
        if not incidentes:
            console.print(f"[yellow]sem {INCIDENTS_PATH} para calibrar contra.[/yellow]")
        else:
            resultado = calibrate.calibrate(relatorio, incidentes, top_n=10)
            calibrate.print_calibration(console, resultado)


if __name__ == "__main__":
    main()
