"""Demo 2: monta o pacote de contexto do PR com um orcamento de tokens que
corta por prioridade. Rode com:

    uv run python -m pr_reviewer.context --pr 1 --show-budget
"""

import argparse
import fnmatch
import re
from pathlib import Path
from typing import NamedTuple

from rich.console import Console
from rich.table import Table

from pr_reviewer import config, diff
from pr_reviewer.github import get_client
from pr_reviewer.schema import ReviewState

MAX_CONTEXT_TOKENS = 12000
MAX_CHANGED_LINES = 400
LOCKFILES = {"uv.lock", "package-lock.json", "poetry.lock", "yarn.lock"}

console = Console()

_token_llm = None


class Section(NamedTuple):
    name: str
    text: str
    tokens: int
    priority: int  # 1 intencao, 2 convencoes, 3 diff, 4 contexto sob demanda


def estimate_tokens(text: str, real: bool = False) -> int:
    """Padrao: aproximacao por caracteres. Com real=True, conta tokens de verdade."""
    if not real:
        return max(1, len(text) // 4)
    global _token_llm
    if _token_llm is None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        config.require_gemini_key()
        _token_llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash", temperature=0)
    return _token_llm.get_num_tokens(text)


def discard_reason(file: dict) -> str | None:
    """Regras fixas de descarte, independentes do orcamento."""
    filename = file["filename"]
    if Path(filename).name in LOCKFILES:
        return "lockfile"
    if "migrations/" in filename:
        return "arquivo gerado (migracao)"
    if not file.get("patch"):
        return "binario ou arquivo sem patch"
    changed = file.get("additions", 0) + file.get("deletions", 0)
    if changed > MAX_CHANGED_LINES:
        return f"mais de {MAX_CHANGED_LINES} linhas alteradas ({changed})"
    return None


FRONTMATTER = re.compile(r"^---\s*\napplyTo:\s*[\"']?([^\"'\n]+)[\"']?\s*\n---\s*\n(.*)", re.DOTALL)


def load_conventions(touched_paths: list[str]) -> list[tuple[str, str, str | None]]:
    """Le as convencoes do repo. Devolve (nome, texto, motivo_de_descarte)."""
    result: list[tuple[str, str, str | None]] = []

    general = config.FIXTURES_DIR / "repo/.github/copilot-instructions.md"
    if general.exists():
        result.append(("convencoes gerais (copilot-instructions.md)", general.read_text(), None))

    instructions_dir = config.FIXTURES_DIR / "repo/.github/instructions"
    if instructions_dir.exists():
        for path in sorted(instructions_dir.glob("*.instructions.md")):
            raw = path.read_text()
            name = f"convencoes ({path.name})"
            match = FRONTMATTER.match(raw)
            if not match:
                result.append((name, raw, None))
                continue
            pattern, body = match.group(1), match.group(2)
            if any(fnmatch.fnmatch(p, pattern) for p in touched_paths):
                result.append((name, body, None))
            else:
                result.append((name, body, f"nenhum caminho tocado casa com applyTo {pattern!r}"))
    return result


def build_sections(
    pull: dict, issue: dict | None, files: list[dict], real_tokens: bool = False
) -> tuple[list[Section], list[tuple[str, str]]]:
    """Monta as secoes candidatas na ordem de prioridade, ja aplicando os
    descartes fixos (lockfile, gerado, binario, arquivo grande demais)."""
    discarded: list[tuple[str, str]] = []
    sections: list[Section] = []

    intent_text = f"Titulo: {pull.get('title', '')}\n\n{pull.get('body') or ''}"
    if issue:
        intent_text += f"\n\nIssue vinculada #{issue.get('number')}: {issue.get('title', '')}\n{issue.get('body') or ''}"
    sections.append(Section("intencao", intent_text, estimate_tokens(intent_text, real_tokens), 1))

    touched_paths = [f["filename"] for f in files]
    for name, text, reason in load_conventions(touched_paths):
        if reason:
            discarded.append((name, reason))
            continue
        sections.append(Section(name, text, estimate_tokens(text, real_tokens), 2))

    kept_files = []
    for f in files:
        reason = discard_reason(f)
        if reason:
            discarded.append((f["filename"], reason))
            continue
        kept_files.append(f)
        text = diff.render_annotated(f["filename"], f["patch"])
        sections.append(Section(f"diff: {f['filename']}", text, estimate_tokens(text, real_tokens), 3))

    for f in kept_files:
        repo_file = config.FIXTURES_DIR / "repo" / f["filename"]
        if repo_file.exists():
            text = repo_file.read_text()
            name = f"contexto sob demanda: {f['filename']}"
            sections.append(Section(name, text, estimate_tokens(text, real_tokens), 4))

    return sections, discarded


def apply_budget(
    sections: list[Section], max_tokens: int = MAX_CONTEXT_TOKENS
) -> tuple[list[Section], list[tuple[Section, str]]]:
    """Corta secoes pela ordem inversa de prioridade ate caber no orcamento.
    A intencao (prioridade 1) nunca e cortada."""
    kept = sorted(sections, key=lambda s: s.priority)
    total = sum(s.tokens for s in kept)
    dropped: list[tuple[Section, str]] = []

    for priority in (4, 3, 2):
        if total <= max_tokens:
            break
        for s in [k for k in kept if k.priority == priority]:
            if total <= max_tokens:
                break
            kept.remove(s)
            dropped.append((s, "orcamento excedido"))
            total -= s.tokens

    return kept, dropped


def repo_total_tokens(real_tokens: bool = False) -> int:
    """Custo estimado de mandar o repositorio de fixtures inteiro, para comparacao."""
    total = 0
    repo_dir = config.FIXTURES_DIR / "repo"
    for path in repo_dir.rglob("*"):
        if not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        total += estimate_tokens(text, real_tokens)
    return total


def build_context(state: ReviewState, real_tokens: bool = False) -> dict:
    """No do grafo (e funcao central da Demo 2): monta o context_bundle a
    partir do pr_meta ja carregado em state."""
    pull = state["pr_meta"]["pull"]
    files = state["pr_meta"]["files"]
    issue = state["pr_meta"].get("issue")

    sections, discarded_fixed = build_sections(pull, issue, files, real_tokens)
    kept, discarded_budget = apply_budget(sections)

    bundle = "\n\n".join(f"=== {s.name} ===\n{s.text}" for s in kept)
    total_before = sum(s.tokens for s in sections)
    total_after = sum(s.tokens for s in kept)

    budget = {
        "sections": sections,
        "discarded_fixed": discarded_fixed,
        "kept": kept,
        "discarded_budget": discarded_budget,
        "total_before": total_before,
        "total_after": total_after,
        "folga": MAX_CONTEXT_TOKENS - total_after,
    }
    return {"context_bundle": bundle, "budget": budget}


def print_budget_table(budget: dict, real_tokens: bool) -> None:
    unidade = "tokens reais" if real_tokens else "tokens (estimativa)"
    table = Table(title=f"Orcamento de contexto ({unidade})")
    table.add_column("Secao")
    table.add_column("Tokens", justify="right")
    table.add_column("Status")
    table.add_column("Motivo")

    kept_names = {s.name for s in budget["kept"]}
    for s in budget["sections"]:
        status = "incluida" if s.name in kept_names else "descartada"
        motivo = "" if s.name in kept_names else "orcamento excedido"
        table.add_row(s.name, str(s.tokens), status, motivo)
    for nome, motivo in budget["discarded_fixed"]:
        table.add_row(nome, "-", "descartada", motivo)

    console.print(table)
    console.print(
        f"total antes do corte: {budget['total_before']} | "
        f"total depois: {budget['total_after']} | "
        f"folga: {budget['folga']} (limite: {MAX_CONTEXT_TOKENS})"
    )
    repo_total = repo_total_tokens(real_tokens)
    console.print(f"repositorio inteiro custaria aproximadamente {repo_total} {unidade}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--show-budget", action="store_true")
    parser.add_argument("--source", choices=["fixture", "github"], default=None)
    parser.add_argument("--repo", default=None)
    parser.add_argument("--real-tokens", action="store_true")
    args = parser.parse_args()

    source = config.resolve_source(args.source)
    client = get_client(source, args.repo)
    console.print(f"PR #{args.pr}")

    pull = client.get_pull(args.pr)
    files = client.get_files(args.pr)
    issue = client.get_linked_issue(args.pr, pull)

    state: ReviewState = {"pr_meta": {"pull": pull, "files": files, "issue": issue}}
    result = build_context(state, real_tokens=args.real_tokens)

    if args.show_budget:
        print_budget_table(result["budget"], args.real_tokens)
    else:
        print(result["context_bundle"])


if __name__ == "__main__":
    main()
