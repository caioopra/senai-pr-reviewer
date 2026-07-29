"""Fixtures compartilhadas da suite do agente (tests/, nao tests_app/)."""

import subprocess
from pathlib import Path

import pytest


def _run_git(repo: Path, *args: str, env: dict[str, str] | None = None) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env, text=True)


def _build_git_repo(base: Path, commits: list[dict]) -> Path:
    """Monta um repositorio git minimo e deterministico: cada commit e um
    dict {"files": {caminho: conteudo}, "message": str, "date": ISO8601,
    "author": nome opcional}. Usado pelos testes de risk/signals.py e
    risk/score.py, que precisam de historico git de verdade mas nao podem
    depender de fixtures/history_repo (gerado, fora do versionamento)."""
    repo = base / "repo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, capture_output=True)
    _run_git(repo, "config", "commit.gpgsign", "false")
    _run_git(repo, "config", "user.email", "teste@teste.dev")
    _run_git(repo, "config", "user.name", "teste")

    for commit in commits:
        for rel, conteudo in commit["files"].items():
            destino = repo / rel
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(conteudo)
        autor = commit.get("author", "teste")
        env = {
            "GIT_AUTHOR_NAME": autor,
            "GIT_AUTHOR_EMAIL": f"{autor}@teste.dev",
            "GIT_AUTHOR_DATE": commit["date"],
            "GIT_COMMITTER_NAME": autor,
            "GIT_COMMITTER_EMAIL": f"{autor}@teste.dev",
            "GIT_COMMITTER_DATE": commit["date"],
            "PATH": __import__("os").environ.get("PATH", "/usr/bin:/bin"),
            "HOME": __import__("os").environ.get("HOME", "/tmp"),
        }
        _run_git(repo, "add", ".", env=env)
        _run_git(repo, "commit", "-q", "-m", commit["message"], env=env)

    return repo


@pytest.fixture
def make_git_repo(tmp_path):
    """Devolve uma factory: make_git_repo(commits) -> Path do repo pronto."""
    contador = {"n": 0}

    def _factory(commits: list[dict]) -> Path:
        contador["n"] += 1
        return _build_git_repo(tmp_path / f"repo_{contador['n']}", commits)

    return _factory
