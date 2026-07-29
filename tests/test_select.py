"""Testes de risk/select.py: selecao e ordenacao de teste por risco e
orcamento. Testa so a logica pura (rank_affected_tests/apply_budget), sem
executar pytest de verdade - a execucao real ja e coberta manualmente pelas
Demos."""

from pr_reviewer.risk import score, select


def make_file_score(path: str, valor: float) -> score.FileScore:
    return score.FileScore(path=path, score=valor, band="alto", cold_start=False, raw={}, percentiles={})


def make_report(scores: dict[str, float]) -> score.ScoreReport:
    return score.ScoreReport(
        computed_at="2026-01-01T00:00:00",
        since_period="12 meses",
        window_from="2025-01-01T00:00:00",
        window_to="2026-01-01T00:00:00",
        weights_path="weights.toml",
        weights_hash="abc123",
        repo_head="deadbeef",
        files=[make_file_score(p, v) for p, v in scores.items()],
    )


def test_ordenacao_coloca_o_teste_de_maior_risco_antes():
    pr_files = [{"filename": "app/x.py"}, {"filename": "app/y.py"}]
    report = make_report({"app/x.py": 0.9, "app/y.py": 0.2})
    reverse_graph = {"app/x.py": {"tests_app/test_x.py"}, "app/y.py": {"tests_app/test_y.py"}}

    itens = select.rank_affected_tests(pr_files, report, reverse_graph, None, {}, {})

    assert [i.path for i in itens] == ["tests_app/test_x.py", "tests_app/test_y.py"]
    assert itens[0].risco > itens[1].risco


def test_orcamento_corta_e_o_total_selecionado_cabe_no_tempo():
    pr_files = [{"filename": f"app/f{i}.py"} for i in range(4)]
    report = make_report({f"app/f{i}.py": 0.9 - i * 0.1 for i in range(4)})
    reverse_graph = {f"app/f{i}.py": {f"tests_app/test_f{i}.py"} for i in range(4)}
    durations = {f"tests_app/test_f{i}.py": 5.0 for i in range(4)}

    itens = select.rank_affected_tests(pr_files, report, reverse_graph, None, durations, {})
    select.apply_budget(itens, budget_seconds=12.0, order_only=False)

    incluidos = [i for i in itens if i.incluido]
    assert sum(i.duracao_estimada for i in incluidos) <= 12.0
    assert len(incluidos) < len(itens)  # o orcamento corta ALGUMA coisa
    for item in itens:
        if not item.incluido:
            assert item.motivo_fora == "orcamento esgotado"


def test_order_only_nao_descarta_nenhum_teste():
    pr_files = [{"filename": f"app/f{i}.py"} for i in range(4)]
    report = make_report({f"app/f{i}.py": 0.5 for i in range(4)})
    reverse_graph = {f"app/f{i}.py": {f"tests_app/test_f{i}.py"} for i in range(4)}
    durations = {f"tests_app/test_f{i}.py": 100.0 for i in range(4)}  # orcamento minusculo nao cabe em nada

    itens = select.rank_affected_tests(pr_files, report, reverse_graph, None, durations, {})
    select.apply_budget(itens, budget_seconds=0.001, order_only=True)

    assert all(i.incluido for i in itens)
