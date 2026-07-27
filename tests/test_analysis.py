"""Cobre as regras de analise AST de assercoes fracas (testgen/analysis.py).
Nao chama modelo nenhum: so parseia arquivos de teste sinteticos."""

from pr_reviewer.testgen.analysis import analyze_file


def _escreve(tmp_path, codigo: str):
    caminho = tmp_path / "test_amostra.py"
    caminho.write_text(codigo)
    return caminho


def test_detecta_assercao_que_so_compara_com_none(tmp_path):
    caminho = _escreve(tmp_path, "def test_x():\n    resultado = 1\n    assert resultado is None\n")
    achados = analyze_file(caminho)
    assert [a.regra for a in achados] == ["so_compara_com_none"]


def test_detecta_assercao_sobre_mock(tmp_path):
    caminho = _escreve(tmp_path, "def test_x():\n    provider.refund.assert_called()\n")
    achados = analyze_file(caminho)
    assert [a.regra for a in achados] == ["assercao_sobre_mock"]


def test_detecta_assercao_que_compara_com_chamada_da_mesma_funcao(tmp_path):
    caminho = _escreve(tmp_path, "def test_x():\n    assert calcular(1) == calcular(1)\n")
    achados = analyze_file(caminho)
    assert [a.regra for a in achados] == ["compara_com_chamada_da_mesma_funcao"]


def test_nao_acusa_falso_positivo_em_assercao_com_valor_literal(tmp_path):
    caminho = _escreve(tmp_path, "def test_x():\n    resultado = calcular(5025)\n    assert resultado == 4925\n")
    achados = analyze_file(caminho)
    assert achados == []
