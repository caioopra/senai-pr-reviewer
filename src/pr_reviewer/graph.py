"""Demo 3: o agente completo, como grafo LangGraph.

    uv run python -m pr_reviewer.graph --pr 1 --min-severity major --min-confidence 0.7
"""

import argparse
from typing import Callable

from langgraph.graph import END, START, StateGraph
from rich.console import Console
from rich.table import Table

from pr_reviewer import config, diff, policy
from pr_reviewer import publish as publish_mod
from pr_reviewer.context import build_context
from pr_reviewer.github import get_client
from pr_reviewer.review import review_node
from pr_reviewer.schema import ReviewState

console = Console()


def fetch_pr_node(state: ReviewState) -> dict:
    client = state["client"]
    pr_number = state["pr_number"]
    pull = client.get_pull(pr_number)
    files = client.get_files(pr_number)
    issue = client.get_linked_issue(pr_number, pull)
    console.print(f"[bold]PR #{pr_number}[/bold]: {pull.get('title')} ({len(files)} arquivos)")
    return {
        "pr_meta": {"pull": pull, "files": files, "issue": issue},
        "head_sha": pull.get("head", {}).get("sha", ""),
    }


def build_context_node(state: ReviewState) -> dict:
    result = build_context(state)
    budget = result["budget"]
    descartados = len(budget["discarded_fixed"]) + len(budget["discarded_budget"])
    incluidos = len(budget["kept"])
    console.print(
        f"contexto: {len(state['pr_meta']['files'])} arquivos no PR, "
        f"{incluidos} secoes incluidas, {descartados} descartadas do pacote de contexto"
    )
    return {"context_bundle": result["context_bundle"], "budget": budget}


def filter_node(state: ReviewState) -> dict:
    files = state["pr_meta"]["files"]
    commentable = {f["filename"]: diff.commentable_lines(f.get("patch") or "") for f in files}

    raw = state["findings"]
    raw_table = Table(title="Achados brutos")
    raw_table.add_column("Arquivo")
    raw_table.add_column("Linha")
    raw_table.add_column("Severidade")
    raw_table.add_column("Confianca")
    for f in raw:
        raw_table.add_row(f.path, str(f.line_end), f.severity, f"{f.confidence:.2f}")
    console.print(raw_table)

    publishable, discarded = policy.apply_policy(
        raw, state["min_severity"], state["min_confidence"], state["seen"], commentable
    )
    policy.save_seen(state["pr_number"], {policy.fingerprint(f) for f in publishable})

    if discarded:
        discard_table = Table(title="Achados descartados")
        discard_table.add_column("Arquivo")
        discard_table.add_column("Severidade")
        discard_table.add_column("Motivo")
        for f, motivo in discarded:
            discard_table.add_row(f.path, f.severity, motivo)
        console.print(discard_table)

    return {"findings": publishable, "raw_count": len(raw)}


def build_graph(review_fn: Callable[[ReviewState], dict] = review_node):
    workflow = StateGraph(ReviewState)
    workflow.add_node("fetch_pr", fetch_pr_node)
    workflow.add_node("build_context", build_context_node)
    workflow.add_node("review", review_fn)
    workflow.add_node("filter", filter_node)
    workflow.add_node("publish", publish_mod.publish_node)

    workflow.add_edge(START, "fetch_pr")
    workflow.add_edge("fetch_pr", "build_context")
    workflow.add_edge("build_context", "review")
    workflow.add_edge("review", "filter")
    workflow.add_edge("filter", "publish")
    workflow.add_edge("publish", END)
    return workflow.compile()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--min-severity", choices=["critical", "major", "minor", "nit"], default="major")
    parser.add_argument("--min-confidence", type=float, default=0.7)
    parser.add_argument("--source", choices=["fixture", "github"], default=None)
    parser.add_argument("--repo", default=None)
    parser.add_argument("--post", action="store_true")
    parser.add_argument("--reset-state", action="store_true")
    args = parser.parse_args()

    config.require_gemini_key()
    source = config.resolve_source(args.source)
    repo = args.repo or config.GITHUB_REPO

    if args.reset_state:
        policy.reset_state(args.pr)
        console.print("memoria de deduplicacao limpa para este PR")

    client = get_client(source, repo)
    seen = policy.load_seen(args.pr)

    initial_state: ReviewState = {
        "pr_number": args.pr,
        "repo": repo,
        "min_severity": args.min_severity,
        "min_confidence": args.min_confidence,
        "seen": seen,
        "source": source,
        "post": args.post,
        "client": client,
    }

    graph = build_graph()
    final_state = graph.invoke(initial_state)

    raw = final_state.get("raw_count", 0)
    published = final_state.get("comments_count", 0)
    descartados = raw - published
    console.print(f"[bold]{raw} achados gerados, {published} publicados, {descartados} descartados[/bold]")
    if raw == 0:
        console.print("[dim]silencio: nenhum achado acima do limiar, e um resultado valido[/dim]")


if __name__ == "__main__":
    main()
