"""Auxiliar opcional (Exercicio 3): pega os ultimos N commits deste
repositorio que tocaram app/ ou tests_app/ e verifica se o grafo de
dependencia (risk/depgraph.py) teria apontado, como afetado, o mesmo teste
que o proprio commit historico tocou junto.

Simplificacao deliberada: o ideal seria "commits que quebraram um teste em
CI", mas isso exige historico de execucao de CI que este projeto nao tem.
Em vez disso, o proxy usado e "o commit tocou app/X e tests_app/test_X
juntos" - se o grafo aponta o mesmo teste como afetado por X, a selecao
teria pegado certo; senao, foi um miss do grafo estatico (a mesma
limitacao documentada em depgraph.py: ele superestima, mas pode tambem
deixar passar acoplamento que so aparece no commit, nao no import).

    uv run python -m pr_reviewer.risk.replay --commits 10
"""

import argparse
import subprocess

from rich.console import Console
from rich.table import Table

from pr_reviewer import config
from pr_reviewer.risk import depgraph

console = Console()


def recent_commits(repo, n: int, paths: tuple[str, ...] = ("app", "tests_app")) -> list[str]:
    saida = subprocess.run(
        ["git", "-C", str(repo), "log", f"-{n}", "--format=%H", "--", *paths],
        check=True, capture_output=True, text=True,
    ).stdout
    return [linha for linha in saida.splitlines() if linha.strip()]


def changed_files(repo, sha: str) -> list[str]:
    saida = subprocess.run(
        ["git", "-C", str(repo), "show", "--name-only", "--format=", sha],
        check=True, capture_output=True, text=True,
    ).stdout
    return [linha for linha in saida.splitlines() if linha.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--commits", type=int, default=10)
    parser.add_argument("--repo", default=str(config.PROJECT_ROOT))
    args = parser.parse_args()

    grafo = depgraph.build_reverse_graph(config.PROJECT_ROOT)
    commits = recent_commits(args.repo, args.commits)

    tabela = Table(title=f"Replay: ultimos {len(commits)} commits que tocaram app/ ou tests_app/")
    tabela.add_column("commit")
    tabela.add_column("app/ tocado")
    tabela.add_column("teste tocado no commit")
    tabela.add_column("grafo teria selecionado?")

    algum_relevante = False
    for sha in commits:
        arquivos = changed_files(args.repo, sha)
        tocados_app = [a for a in arquivos if a.startswith("app/")]
        tocados_teste = [a for a in arquivos if a.startswith("tests_app/")]
        if not tocados_app or not tocados_teste:
            continue
        algum_relevante = True

        previstos: set[str] = set()
        for arquivo in tocados_app:
            previstos |= depgraph.affected_tests(arquivo, grafo)

        acertou = bool(previstos & set(tocados_teste))
        status = "[green]sim[/green]" if acertou else "[red]nao (miss do grafo)[/red]"
        tabela.add_row(sha[:8], ", ".join(tocados_app), ", ".join(tocados_teste), status)

    if not algum_relevante:
        console.print(
            "[yellow]nenhum dos commits analisados toca app/ e tests_app/ ao mesmo tempo - "
            "aumente --commits ou rode num repositorio com mais historico.[/yellow]"
        )
        return

    console.print(tabela)


if __name__ == "__main__":
    main()
