"""Grafo de dependencia estatico do app/ e tests_app/, a partir dos imports.
Mapeia um arquivo alterado para os testes que PODEM ser afetados, seguindo o
grafo transitivamente.

Isso superestima de proposito: um arquivo ser importado nao prova que toda
mudanca nele quebra quem o importa, so que e POSSIVEL que quebre. A
alternativa dinamica e um mapa de cobertura por teste (quais linhas cada
teste de fato executa) - mais precisa, mas exige rodar a suite inteira uma
vez antes pra existir. Quando esse mapa existe (out/coverage_map.json), ele
refina o resultado do grafo estatico; sem ele, o grafo estatico sozinho ja
da uma resposta util (so que conservadora).

# ESCALA: build_reverse_graph reconstroi o grafo inteiro a cada chamada. Num
# repositorio grande, o certo seria cachear o grafo por hash de conteudo dos
# arquivos (so reparsear o que mudou), do mesmo jeito que risk/score.py
# cacheia o escore por commit.
"""

import ast
import json
import subprocess
import sys
import tempfile
from pathlib import Path

DIRETORIOS_ANALISADOS = ("app", "tests_app")


def discover_modules(root: Path, dirs: tuple[str, ...] = DIRETORIOS_ANALISADOS) -> dict[str, Path]:
    """Nome de modulo (dotted) -> caminho do arquivo, para app/ e tests_app/."""
    registro: dict[str, Path] = {}
    for d in dirs:
        base = root / d
        if not base.exists():
            continue
        for arquivo in sorted(base.rglob("*.py")):
            partes = arquivo.relative_to(root).with_suffix("").parts
            if partes and partes[-1] == "__init__":
                partes = partes[:-1]
            if not partes:
                continue
            registro[".".join(partes)] = arquivo
    return registro


def parse_imports(path: Path) -> set[str]:
    """Nomes (dotted) que o arquivo importa - cobre tanto 'import app.x'
    quanto 'from app import x' (a segunda forma tambem vira candidato app.x,
    que e o que interessa pro grafo)."""
    arvore = ast.parse(path.read_text())
    nomes: set[str] = set()
    for node in ast.walk(arvore):
        if isinstance(node, ast.Import):
            for alias in node.names:
                nomes.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            nomes.add(node.module)
            for alias in node.names:
                nomes.add(f"{node.module}.{alias.name}")
    return nomes


def build_reverse_graph(root: Path, dirs: tuple[str, ...] = DIRETORIOS_ANALISADOS) -> dict[str, set[str]]:
    """caminho -> conjunto de caminhos que o importam direto (grafo
    invertido: o que interessa pra "quem e afetado por uma mudanca aqui")."""
    registro = discover_modules(root, dirs)
    caminho_por_dotted = {dotted: str(p.relative_to(root)) for dotted, p in registro.items()}

    reverso: dict[str, set[str]] = {c: set() for c in caminho_por_dotted.values()}
    for dotted, path in registro.items():
        caminho_importador = str(path.relative_to(root))
        for nome in parse_imports(path):
            alvo = caminho_por_dotted.get(nome)
            if alvo and alvo != caminho_importador:
                reverso.setdefault(alvo, set()).add(caminho_importador)
    return reverso


def affected_files(changed_path: str, reverse_graph: dict[str, set[str]]) -> set[str]:
    """Todos os arquivos alcancados transitivamente a partir de changed_path
    no grafo invertido (quem importa, direta ou indiretamente, esse arquivo).
    Arquivo sem ninguem dependendo dele devolve conjunto vazio, sem erro."""
    visitados: set[str] = set()
    fila = [changed_path]
    while fila:
        atual = fila.pop()
        for dependente in reverse_graph.get(atual, ()):
            if dependente not in visitados:
                visitados.add(dependente)
                fila.append(dependente)
    return visitados


def affected_tests(changed_path: str, reverse_graph: dict[str, set[str]], test_dir: str = "tests_app/") -> set[str]:
    """So a parte de affected_files que sao arquivos de teste - o que
    risk/select.py de fato usa pra decidir o que rodar."""
    alcancados = affected_files(changed_path, reverse_graph)
    testes = {a for a in alcancados if a.startswith(test_dir)}
    if changed_path.startswith(test_dir):
        testes.add(changed_path)
    return testes


def load_coverage_map(path: Path) -> dict[str, list[str]] | None:
    return json.loads(path.read_text()) if path.exists() else None


def refine_with_coverage(tests: set[str], changed_path: str, coverage_map: dict[str, list[str]] | None) -> set[str]:
    """Com o mapa dinamico disponivel, restringe aos testes que de fato
    cobrem changed_path - mas nunca esvazia o resultado: um mapa desatualizado
    nao pode fazer o teste certo sumir caladamente."""
    if coverage_map is None:
        return tests
    cobrem = {teste for teste, arquivos in coverage_map.items() if changed_path in arquivos}
    refinado = tests & cobrem
    return refinado or tests


def build_coverage_map(root: Path, out_path: Path) -> dict[str, list[str]]:
    """Comando auxiliar: roda cada arquivo de tests_app/ uma vez com
    cobertura e grava qual arquivo de app/ cada um de fato exercita.
    Granularidade por ARQUIVO de teste (nao por funcao) - mais barato de
    gerar e ja e o suficiente pro refino em risk/select.py.

    # ESCALA: um processo pytest por arquivo de teste. Um jeito mais rapido
    # em suites grandes e coverage.py com contexto dinamico
    # (--cov-context=test) numa unica execucao - troca simplicidade de
    # codigo por uma API mais avancada, o que nao compensa numa suite deste
    # tamanho.
    """
    mapa: dict[str, list[str]] = {}
    testes_dir = root / "tests_app"
    for arquivo_teste in sorted(testes_dir.glob("test_*.py")):
        rel = str(arquivo_teste.relative_to(root))
        with tempfile.TemporaryDirectory() as tmp:
            cobertura_json = Path(tmp) / "coverage.json"
            subprocess.run(
                [sys.executable, "-m", "pytest", "-q", rel, "--cov=app", f"--cov-report=json:{cobertura_json}"],
                cwd=root, capture_output=True, text=True,
            )
            if not cobertura_json.exists():
                continue
            dados = json.loads(cobertura_json.read_text())
            cobertos = [
                arq
                for arq, info in dados.get("files", {}).items()
                if info.get("summary", {}).get("covered_lines", 0) > 0
            ]
            mapa[rel] = sorted(cobertos)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(mapa, indent=2, ensure_ascii=False))
    return mapa


def main() -> None:
    import argparse

    from pr_reviewer import config

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--build-coverage-map",
        action="store_true",
        help="gera out/coverage_map.json (comando auxiliar, roda uma vez e fica cacheado)",
    )
    args = parser.parse_args()

    if args.build_coverage_map:
        destino = config.PROJECT_ROOT / "out" / "coverage_map.json"
        mapa = build_coverage_map(config.PROJECT_ROOT, destino)
        print(f"{destino} gerado com {len(mapa)} arquivos de teste")
        return

    parser.print_help()


if __name__ == "__main__":
    main()
