"""Politica de publicacao: limiar de severidade/confianca, agrupamento de
achados repetidos e deduplicacao entre execucoes."""

import hashlib
import json
import re

from pr_reviewer import config
from pr_reviewer.schema import Finding

SEVERITY_RANK = {"critical": 4, "major": 3, "minor": 2, "nit": 1}


def fingerprint(finding: Finding) -> str:
    """Hash estavel de path + categoria + evidence normalizada, usado para
    saber se um achado ja foi publicado numa execucao anterior."""
    normalized = re.sub(r"\s+", " ", finding.evidence).strip().lower()
    raw = f"{finding.path}|{finding.category}|{normalized}"
    return hashlib.sha256(raw.encode()).hexdigest()


def load_seen(pr_number: int) -> set[str]:
    if not config.STATE_FILE.exists():
        return set()
    data = json.loads(config.STATE_FILE.read_text())
    return set(data.get(str(pr_number), []))


def save_seen(pr_number: int, fingerprints: set[str]) -> None:
    data = {}
    if config.STATE_FILE.exists():
        data = json.loads(config.STATE_FILE.read_text())
    existing = set(data.get(str(pr_number), []))
    data[str(pr_number)] = sorted(existing | fingerprints)
    config.STATE_FILE.write_text(json.dumps(data, indent=2))


def reset_state(pr_number: int) -> None:
    if not config.STATE_FILE.exists():
        return
    data = json.loads(config.STATE_FILE.read_text())
    data.pop(str(pr_number), None)
    config.STATE_FILE.write_text(json.dumps(data, indent=2))


def apply_policy(
    findings: list[Finding],
    min_severity: str,
    min_confidence: float,
    seen: set[str],
    commentable: dict[str, set[int]],
) -> tuple[list[Finding], list[tuple[Finding, str]]]:
    """Filtra, agrupa e deduplica achados.

    Ordem: (1) linha precisa existir na diff, (2) severidade/confianca acima
    do limiar, (3) achados com mesma categoria e sugestao viram um so
    comentario, (4) descarta o que ja foi publicado antes. Devolve
    (publicaveis, descartados_com_motivo).
    """
    min_rank = SEVERITY_RANK[min_severity]
    kept: list[Finding] = []
    discarded: list[tuple[Finding, str]] = []

    for f in findings:
        lines = commentable.get(f.path, set())
        if f.line_end not in lines:
            discarded.append((f, "linha fora da diff"))
        elif SEVERITY_RANK[f.severity] < min_rank:
            discarded.append((f, f"abaixo do limiar de severidade ({min_severity})"))
        elif f.confidence < min_confidence:
            discarded.append((f, f"abaixo do limiar de confianca ({min_confidence})"))
        else:
            kept.append(f)

    grouped: list[Finding] = []
    principal_por_chave: dict[tuple[str, str], Finding] = {}
    for f in kept:
        chave = (f.category, f.suggested_fix.strip())
        principal = principal_por_chave.get(chave)
        if principal is None:
            principal_por_chave[chave] = f
            grouped.append(f)
        else:
            if f.path not in principal.rationale:
                principal.rationale += f" (mesmo padrao tambem em: {f.path})"
            discarded.append((f, f"agrupado com {principal.path}"))

    publishable: list[Finding] = []
    for f in grouped:
        fp = fingerprint(f)
        if fp in seen:
            discarded.append((f, "ja publicado em execucao anterior"))
        else:
            publishable.append(f)

    publishable.sort(key=lambda f: (SEVERITY_RANK[f.severity], f.confidence), reverse=True)
    return publishable, discarded
