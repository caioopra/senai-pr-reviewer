"""Publica o review nas linhas certas da diff, ou imprime o payload em
dry-run quando --post nao for passado."""

import os

import httpx
from rich.console import Console

from pr_reviewer import diff
from pr_reviewer.github import GH
from pr_reviewer.schema import Finding, ReviewState

console = Console()


def render_comment(finding: Finding) -> str:
    header = f"**[{finding.severity.upper()}] {finding.category}** (confianca: {finding.confidence:.0%})"
    return f"{header}\n\n{finding.rationale}\n\n```suggestion\n{finding.suggested_fix}\n```"


def build_payload(state: ReviewState, commentable: dict[str, set[int]]) -> dict:
    comments = []
    for f in state["findings"]:
        if f.line_end not in commentable.get(f.path, set()):
            console.print(
                f"[yellow]descartando achado em {f.path}:{f.line_end}, linha fora da diff[/yellow]"
            )
            continue
        comment = {"path": f.path}
        if f.line_start != f.line_end:
            comment["start_line"] = f.line_start
            comment["start_side"] = "RIGHT"
        comment["line"] = f.line_end
        comment["side"] = "RIGHT"
        comment["body"] = render_comment(f)
        comments.append(comment)

    event = (
        "REQUEST_CHANGES"
        if any(f.severity == "critical" for f in state["findings"])
        else "COMMENT"
    )

    return {
        "commit_id": state["head_sha"],
        "body": state["summary"],
        "event": event,
        "comments": comments,
    }


def publish_node(state: ReviewState) -> dict:
    files = state["pr_meta"]["files"]
    commentable = {
        f["filename"]: diff.commentable_lines(f.get("patch") or "") for f in files
    }
    payload = build_payload(state, commentable)

    source = state.get("source")
    post = state.get("post", False)

    if post and source == "fixture":
        console.print(
            "[bold red]Recusa:[/bold red] --post nao funciona com --source fixture. "
            "Use --source github com GITHUB_TOKEN e GITHUB_REPO configurados."
        )
        return {"published": False, "comments_count": 0}

    if not post:
        console.print("[bold]dry-run[/bold], payload que seria enviado:")
        console.print_json(data=payload)
        return {"published": False, "comments_count": len(payload["comments"])}

    owner, repo = state["repo"].split("/", 1)
    base = f"{GH}/repos/{owner}/{repo}/pulls/{state['pr_number']}"
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
    }
    resp = httpx.post(f"{base}/reviews", headers=headers, json=payload)
    resp.raise_for_status()
    result = resp.json()
    console.print(f"[green]Review publicado:[/green] {result.get('html_url')}")
    return {"published": True, "comments_count": len(payload["comments"])}
