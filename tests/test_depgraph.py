"""Testes de risk/depgraph.py: grafo de dependencia estatico via imports."""

from pr_reviewer.risk import depgraph


def _make_project(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "__init__.py").write_text("")
    (tmp_path / "app" / "a.py").write_text("x = 1\n")
    (tmp_path / "app" / "b.py").write_text("from app import a\n\ny = a.x\n")
    (tmp_path / "app" / "c.py").write_text("z = 1  # ninguem importa este arquivo\n")

    (tmp_path / "tests_app").mkdir()
    (tmp_path / "tests_app" / "test_b.py").write_text("from app import b\n\n\ndef test_b():\n    assert b.y == 1\n")
    return tmp_path


def test_arquivo_alterado_alcanca_testes_direta_e_transitivamente(tmp_path):
    root = _make_project(tmp_path)
    grafo = depgraph.build_reverse_graph(root)

    # b.py importa a.py, e test_b.py importa b.py: mudar a.py afeta test_b.py
    # so por transitividade (a.py -> b.py -> test_b.py), nao por import direto
    afetados_por_a = depgraph.affected_tests("app/a.py", grafo)
    assert afetados_por_a == {"tests_app/test_b.py"}

    # test_b.py importa b.py direto
    afetados_por_b = depgraph.affected_tests("app/b.py", grafo)
    assert afetados_por_b == {"tests_app/test_b.py"}


def test_arquivo_sem_teste_nenhum_devolve_conjunto_vazio_sem_erro(tmp_path):
    root = _make_project(tmp_path)
    grafo = depgraph.build_reverse_graph(root)

    afetados = depgraph.affected_tests("app/c.py", grafo)
    assert afetados == set()
