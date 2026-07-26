from pr_reviewer.diff import annotate, commentable_lines


def test_annotate_dois_hunks_devolve_linhas_corretas():
    patch = (
        "@@ -1,2 +1,3 @@\n"
        " a\n"
        "+b\n"
        " c\n"
        "@@ -10,2 +11,2 @@\n"
        "-d\n"
        "+e\n"
    )
    assert annotate(patch) == [(1, " a"), (2, "+b"), (3, " c"), (11, "+e")]


def test_annotate_so_remocoes_nao_gera_linha_comentavel():
    patch = "@@ -1,2 +1,0 @@\n-a\n-b\n"
    assert annotate(patch) == []
    assert commentable_lines(patch) == set()


def test_annotate_patch_none_ou_vazio_nao_quebra():
    assert annotate(None) == []
    assert annotate("") == []


def test_commentable_lines_inclui_contexto_e_adicoes():
    patch = "@@ -1,1 +1,2 @@\n a\n+b\n"
    assert commentable_lines(patch) == {1, 2}
