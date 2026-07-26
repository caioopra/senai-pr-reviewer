"""Contrato de saida do review e o estado do grafo."""

from typing import Literal, TypedDict

from pydantic import BaseModel, Field


class Finding(BaseModel):
    path: str
    line_start: int
    line_end: int
    category: Literal["bug", "seguranca", "performance", "manutenibilidade", "teste"]
    severity: Literal["critical", "major", "minor", "nit"]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: str  # trecho literal da diff que sustenta o achado
    rationale: str  # por que isso e um problema neste PR
    suggested_fix: str  # o patch, nao o conselho


class ReviewResult(BaseModel):
    summary: str
    findings: list[Finding]


class ReviewState(TypedDict, total=False):
    pr_number: int
    repo: str
    head_sha: str
    pr_meta: dict
    annotated_diff: str
    context_bundle: str
    findings: list[Finding]
    published: bool
    summary: str
    budget: dict
    # campos de apoio, para levar as opcoes da CLI e o cliente ate cada no
    # sem precisar de uma classe de configuracao a parte
    min_severity: str
    min_confidence: float
    seen: set[str]
    source: str
    post: bool
    client: object
    raw_count: int
    comments_count: int
