"""Testes de risk/score.py: normalizacao por percentil e combinacao por pesos."""

import hashlib

from pr_reviewer.risk import score


def test_normalizacao_por_percentil_e_insensivel_a_outlier_extremo():
    pool_normal = [float(i) for i in range(1, 21)]  # 1..20
    pool_com_outlier = pool_normal + [1_000_000.0]

    # o rank dos valores normais quase nao muda por causa de UM outlier
    # extremo (so um denominador levemente maior) - bem diferente do que
    # aconteceria normalizando por valor bruto, onde o outlier esmagaria
    # todo o resto pra perto de zero
    rank_baixo_sem = score.percentile_rank(2.0, pool_normal)
    rank_alto_sem = score.percentile_rank(19.0, pool_normal)
    rank_baixo_com = score.percentile_rank(2.0, pool_com_outlier)
    rank_alto_com = score.percentile_rank(19.0, pool_com_outlier)

    assert rank_alto_com > rank_baixo_com  # ordem preservada
    assert abs(rank_baixo_sem - rank_baixo_com) < 0.05
    assert abs(rank_alto_sem - rank_alto_com) < 0.05


def test_trocar_arquivo_de_pesos_muda_a_ordem_do_ranking(make_git_repo, tmp_path):
    repo = make_git_repo(
        [
            {"files": {"hot.py": "x = 0\ny = 0\nz = 0\n"}, "message": "feat: cria hot.py", "date": "2025-01-01T10:00:00"},
        ]
        + [
            {
                "files": {"hot.py": f"x = {i}\ny = 0\nz = 0\n"},
                "message": f"fix: ajuste {i}",
                "date": f"2025-06-{(i % 27) + 1:02d}T10:00:00",
            }
            for i in range(1, 20)
        ]
        + [
            {
                "files": {
                    "complex.py": (
                        "def f(a, b, c, d):\n"
                        "    if a:\n"
                        "        if b:\n"
                        "            for i in range(c):\n"
                        "                while d:\n"
                        "                    if a and b or c:\n"
                        "                        d -= 1\n"
                        "    return a\n"
                    )
                },
                "message": "feat: cria complex.py",
                "date": "2025-01-01T10:00:00",
            }
        ]
    )

    pesos_churn = tmp_path / "weights_churn.toml"
    pesos_churn.write_text(
        "churn = 1.0\ncomplexidade = 0.0\nhistorico_defeito = 0.0\nautores = 0.0\n"
        "idade_recencia = 0.0\nacoplamento = 0.0\ncobertura = 0.0\n"
    )
    pesos_complexidade = tmp_path / "weights_complexidade.toml"
    pesos_complexidade.write_text(
        "churn = 0.0\ncomplexidade = 1.0\nhistorico_defeito = 0.0\nautores = 0.0\n"
        "idade_recencia = 0.0\nacoplamento = 0.0\ncobertura = 0.0\n"
    )

    relatorio_churn = score.score_repo(repo, pesos_churn, use_cache=False)
    relatorio_complexidade = score.score_repo(repo, pesos_complexidade, use_cache=False)

    assert relatorio_churn.files[0].path == "hot.py"  # churn manda: hot.py na frente
    assert relatorio_complexidade.files[0].path == "complex.py"  # complexidade manda: complex.py na frente


def test_hash_dos_pesos_e_gravado_junto_com_o_escore(make_git_repo, tmp_path):
    repo = make_git_repo(
        [
            {"files": {"a.py": "x = 1\n"}, "message": "feat: cria a.py", "date": "2025-01-01T10:00:00"},
            {"files": {"a.py": "x = 2\n"}, "message": "fix: ajusta a.py", "date": "2025-02-01T10:00:00"},
        ]
    )
    pesos = tmp_path / "weights.toml"
    pesos.write_text("churn = 1.0\ncomplexidade = 1.0\nhistorico_defeito = 1.0\nautores = 1.0\n")

    relatorio = score.score_repo(repo, pesos, use_cache=False)

    esperado = hashlib.sha256(pesos.read_bytes()).hexdigest()[:16]
    assert relatorio.weights_hash == esperado
