from pr_reviewer.policy import apply_policy, fingerprint
from pr_reviewer.schema import Finding


def make_finding(**overrides) -> Finding:
    base = dict(
        path="app/db.py",
        line_start=10,
        line_end=10,
        category="bug",
        severity="major",
        confidence=0.8,
        evidence="x = 1",
        rationale="explicacao",
        suggested_fix="x = 2",
    )
    base.update(overrides)
    return Finding(**base)


def test_descarta_achado_abaixo_do_limiar_de_confianca():
    f = make_finding(confidence=0.3)
    commentable = {"app/db.py": {10}}
    publicaveis, descartados = apply_policy([f], "minor", 0.7, set(), commentable)
    assert publicaveis == []
    assert descartados[0][1].startswith("abaixo do limiar de confianca")


def test_descarta_achado_em_linha_fora_da_diff():
    f = make_finding(line_end=99)
    commentable = {"app/db.py": {10}}
    publicaveis, descartados = apply_policy([f], "minor", 0.0, set(), commentable)
    assert publicaveis == []
    assert descartados[0][1] == "linha fora da diff"


def test_agrupa_achados_iguais_em_arquivos_diferentes():
    f1 = make_finding(path="app/a.py", line_start=1, line_end=1)
    f2 = make_finding(path="app/b.py", line_start=1, line_end=1)
    commentable = {"app/a.py": {1}, "app/b.py": {1}}
    publicaveis, descartados = apply_policy([f1, f2], "minor", 0.0, set(), commentable)
    assert len(publicaveis) == 1
    assert any(motivo.startswith("agrupado com") for _, motivo in descartados)


def test_achado_ja_visto_e_descartado_na_segunda_execucao():
    f = make_finding()
    commentable = {"app/db.py": {10}}
    fp = fingerprint(f)
    publicaveis, descartados = apply_policy([f], "minor", 0.0, {fp}, commentable)
    assert publicaveis == []
    assert descartados[0][1] == "ja publicado em execucao anterior"
