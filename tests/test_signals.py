"""Testes de risk/signals.py: sinais brutos extraidos do historico git."""

from datetime import datetime, timedelta

from pr_reviewer.risk import signals


def test_churn_conta_commits_na_janela_e_ignora_fora_dela(make_git_repo):
    repo = make_git_repo(
        [
            {"files": {"a.py": "x = 1\n"}, "message": "feat: cria a.py", "date": "2025-01-01T10:00:00"},
            {"files": {"a.py": "x = 2\n"}, "message": "feat: mudanca antiga", "date": "2025-03-01T10:00:00"},
            {"files": {"a.py": "x = 3\n"}, "message": "feat: mudanca recente", "date": "2026-01-01T10:00:00"},
        ]
    )
    commits = signals.list_commits(repo)
    referencia = signals.reference_date(commits)  # 2026-01-01

    resultado = signals.churn(commits, "a.py", since=referencia - timedelta(days=60))
    assert resultado.commits == 1  # so a mudanca recente entra na janela de 60 dias


def test_arquivo_sem_historico_devolve_marcador_de_caso_frio_nao_zero(make_git_repo):
    repo = make_git_repo(
        [
            {"files": {"novo.py": "x = 1\n"}, "message": "feat: adiciona novo.py", "date": "2026-01-10T10:00:00"},
        ]
    )
    commits = signals.list_commits(repo)
    referencia = signals.reference_date(commits)

    assert signals.is_cold_start(commits, "novo.py", referencia) is True
    # um arquivo com so 1 commit nao deve ser tratado como "sem churn" (zero
    # silencioso) - o caller (risk/score.py) precisa saber que e caso frio,
    # nao que o arquivo e estavel
    churn = signals.churn(commits, "novo.py", since=referencia - timedelta(days=365))
    assert churn.commits == 1


def test_deteccao_de_commit_de_correcao_usa_lista_de_padroes_configuravel(make_git_repo):
    repo = make_git_repo(
        [
            {"files": {"a.py": "x = 1\n"}, "message": "fix: corrige bug de arredondamento", "date": "2025-01-01T10:00:00"},
            {"files": {"a.py": "x = 2\n"}, "message": "urgente-especial: ajuste critico", "date": "2025-02-01T10:00:00"},
        ]
    )
    commits = signals.list_commits(repo)

    # com os padroes default, so o commit "fix:" conta
    assert signals.defect_history(commits, "a.py") == 1
    # passando uma lista de padroes propria, o outro commit tambem conta -
    # prova que a lista e configuravel, nao fixa no codigo
    assert signals.defect_history(commits, "a.py", patterns=["urgente-especial"]) == 1
    assert signals.defect_history(commits, "a.py", patterns=["fix", "urgente-especial"]) == 2


def test_acoplamento_conta_arquivos_que_mudaram_no_mesmo_commit(make_git_repo):
    repo = make_git_repo(
        [
            {
                "files": {"a.py": "x = 1\n", "b.py": "y = 1\n"},
                "message": "feat: adiciona a e b juntos",
                "date": "2025-01-01T10:00:00",
            },
            {"files": {"a.py": "x = 2\n"}, "message": "feat: so a.py", "date": "2025-02-01T10:00:00"},
        ]
    )
    commits = signals.list_commits(repo)

    resultado = signals.coupling(commits, "a.py")
    assert resultado.commits_com_outros == 1
    assert resultado.top_arquivos == [("b.py", 1)]
