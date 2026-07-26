"""Anotacao de diffs unificadas: mapeia cada linha do patch para o numero
real dela no arquivo novo, o que a API do GitHub exige para comentar."""

import re

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def annotate(patch: str) -> list[tuple[int, str]]:
    """Devolve (linha_no_arquivo_novo, conteudo) para linhas adicionadas ou de contexto."""
    if not patch:
        return []
    out, line = [], 0
    for raw in patch.splitlines():
        m = HUNK.match(raw)
        if m:
            line = int(m.group(1))
            continue
        if raw.startswith("-"):
            continue  # existe so no arquivo antigo, nao e comentavel
        out.append((line, raw))
        line += 1
    return out


def render_annotated(path: str, patch: str) -> str:
    """Formata a diff anotada no texto que vai para o prompt do modelo."""
    linhas = annotate(patch)
    corpo = "\n".join(f"{numero} | {conteudo}" for numero, conteudo in linhas)
    return f"{path}\n{corpo}"


def commentable_lines(patch: str) -> set[int]:
    """Linhas do arquivo novo que existem na diff e podem receber comentario."""
    return {numero for numero, _ in annotate(patch)}
