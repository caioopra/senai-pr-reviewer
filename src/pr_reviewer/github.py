"""Cliente de dados do PR, em duas versoes atras da mesma interface: fixture
(arquivos JSON gravados, para rodar em sala sem rede) e github (API real)."""

import json
import os
import re
import sys
from pathlib import Path
from typing import Protocol

import httpx

from pr_reviewer import config

GH = "https://api.github.com"


class PRClient(Protocol):
    def get_pull(self, number: int) -> dict: ...
    def get_files(self, number: int) -> list[dict]: ...
    def get_linked_issue(self, number: int, pull: dict) -> dict | None: ...


class FixtureClient:
    """Le payloads gravados em fixtures/pr_<numero>/, no formato real da API."""

    def _dir(self, number: int) -> Path:
        return config.FIXTURES_DIR / f"pr_{number}"

    def get_pull(self, number: int) -> dict:
        path = self._dir(number) / "pull.json"
        return json.loads(path.read_text())

    def get_files(self, number: int) -> list[dict]:
        path = self._dir(number) / "files.json"
        return json.loads(path.read_text())

    def get_linked_issue(self, number: int, pull: dict) -> dict | None:
        path = self._dir(number) / "issue.json"
        if not path.exists():
            return None
        return json.loads(path.read_text())


def _headers() -> dict:
    return {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2026-03-10",
        "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
    }


def _warn_rate_limit(resp: httpx.Response) -> None:
    remaining = resp.headers.get("x-ratelimit-remaining")
    if remaining is not None and int(remaining) < 10:
        print(f"aviso: rate limit do GitHub baixo ({remaining} chamadas restantes)", file=sys.stderr)


ISSUE_REF = re.compile(r"#(\d+)")


class GitHubApiClient:
    """Chama a API real do GitHub. Precisa de GITHUB_TOKEN no ambiente."""

    def __init__(self, owner: str, repo: str):
        self.owner = owner
        self.repo = repo

    def _base(self, number: int) -> str:
        return f"{GH}/repos/{self.owner}/{self.repo}/pulls/{number}"

    def get_pull(self, number: int) -> dict:
        resp = httpx.get(self._base(number), headers=_headers())
        _warn_rate_limit(resp)
        resp.raise_for_status()
        return resp.json()

    def get_files(self, number: int) -> list[dict]:
        # o default da API e 30 arquivos por pagina, por isso paginamos
        files: list[dict] = []
        page = 1
        while True:
            resp = httpx.get(
                f"{self._base(number)}/files",
                headers=_headers(),
                params={"per_page": 100, "page": page},
            )
            _warn_rate_limit(resp)
            resp.raise_for_status()
            batch = resp.json()
            files.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        return files

    def get_linked_issue(self, number: int, pull: dict) -> dict | None:
        body = pull.get("body") or ""
        match = ISSUE_REF.search(body)
        if not match:
            return None
        issue_number = match.group(1)
        resp = httpx.get(
            f"{GH}/repos/{self.owner}/{self.repo}/issues/{issue_number}",
            headers=_headers(),
        )
        _warn_rate_limit(resp)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()


def get_client(source: str, repo: str | None = None) -> PRClient:
    """Fabrica simples: devolve a implementacao certa e avisa qual esta em uso."""
    print(f"fonte de dados: {source}")
    if source == "fixture":
        return FixtureClient()
    if source == "github":
        repo = repo or config.GITHUB_REPO
        if not repo:
            print("Faltou o repositorio. Passe --repo owner/nome ou defina GITHUB_REPO.", file=sys.stderr)
            raise SystemExit(1)
        owner, name = repo.split("/", 1)
        return GitHubApiClient(owner, name)
    raise ValueError(f"fonte desconhecida: {source}")
