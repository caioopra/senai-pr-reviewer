"""Analise estatica (AST) de assercoes fracas em um arquivo de teste pytest.

Cada regra e simples e de proposito: nao tenta entender a intencao do teste,
so reconhece padroes sintaticos conhecidos por nao provar nada."""

import ast
from pathlib import Path

from pr_reviewer.testgen.schema import WeakAssertion

MOCK_ASSERT_METODOS = {
    "assert_called",
    "assert_called_once",
    "assert_called_with",
    "assert_called_once_with",
    "assert_not_called",
    "assert_any_call",
}


def _trecho(source_lines: list[str], node: ast.AST) -> str:
    return source_lines[node.lineno - 1].strip()


def _so_compara_com_none(node: ast.Assert) -> bool:
    """Ex: `assert resultado is None` ou `assert resultado == None`: nao
    prova nada quando o valor esperado nao e None."""
    test = node.test
    return (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], (ast.Is, ast.IsNot, ast.Eq, ast.NotEq))
        and len(test.comparators) == 1
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value is None
    )


def _so_verifica_truthiness(node: ast.Assert) -> bool:
    """Ex: `assert resultado` em vez de `assert resultado == valor_esperado`:
    confirma que algo nao e "falsy", nao que o valor esta certo."""
    test = node.test
    return not isinstance(test, ast.Compare)


def _compara_com_chamada_da_mesma_funcao(node: ast.Assert) -> bool:
    """Ex: `assert calcular(x) == calcular(x)`: compara o resultado consigo
    mesmo, sempre verdadeiro, nunca verifica o valor certo."""
    test = node.test
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1):
        return False
    esquerda, direita = test.left, test.comparators[0]
    if not (isinstance(esquerda, ast.Call) and isinstance(direita, ast.Call)):
        return False
    return ast.dump(esquerda.func) == ast.dump(direita.func)


def _assercao_sobre_mock(node: ast.Call) -> bool:
    """Ex: `mock.refund.assert_called()`: confirma que algo foi chamado, nao
    confirma com quais valores nem o efeito produzido."""
    return isinstance(node.func, ast.Attribute) and node.func.attr in MOCK_ASSERT_METODOS


def analyze_file(path: str | Path) -> list[WeakAssertion]:
    """Roda todas as regras contra um arquivo de teste e devolve as ocorrencias."""
    path = Path(path)
    source_text = path.read_text()
    source_lines = source_text.splitlines()
    tree = ast.parse(source_text)

    ocorrencias: list[WeakAssertion] = []
    file_label = str(path)

    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            if _so_compara_com_none(node):
                regra = "so_compara_com_none"
            elif _compara_com_chamada_da_mesma_funcao(node):
                regra = "compara_com_chamada_da_mesma_funcao"
            elif _so_verifica_truthiness(node):
                regra = "so_verifica_truthiness"
            else:
                continue
            ocorrencias.append(
                WeakAssertion(file=file_label, line=node.lineno, regra=regra, trecho=_trecho(source_lines, node))
            )
        elif isinstance(node, ast.Call) and _assercao_sobre_mock(node):
            ocorrencias.append(
                WeakAssertion(file=file_label, line=node.lineno, regra="assercao_sobre_mock", trecho=_trecho(source_lines, node))
            )

    return ocorrencias
