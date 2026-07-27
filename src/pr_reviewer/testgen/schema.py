"""Contratos do testgen: cenario, auditoria de oraculo e estado do loop de refino."""

from typing import Literal, TypedDict

from pydantic import BaseModel, Field


class Scenario(BaseModel):
    id: str  # formato estavel: SC-01, SC-02, ...
    titulo: str
    given: list[str]
    when: list[str]
    then: list[str]
    tipo: Literal["caminho_feliz", "alternativo", "erro", "borda"]
    criterio_origem: str  # trecho ou identificador do criterio que originou o cenario
    observabilidade: str  # como o resultado sera verificado de fora (nunca chamada de metodo)


class Ambiguity(BaseModel):
    trecho: str  # pedaco exato do criterio que ficou ambiguo
    interpretacoes: list[str]  # opcoes possiveis, escolhiveis
    impacto: str  # o que muda se escolher errado
    sugestao: str  # default sugerido, marcado como sugestao
    bloqueante: bool


class ScenarioSet(BaseModel):
    cenarios: list[Scenario]
    ambiguidades: list[Ambiguity]
    criterios_nao_cobertos: list[str]


class WeakAssertion(BaseModel):
    """Uma ocorrencia de assercao fraca encontrada pela analise AST."""

    file: str
    line: int
    regra: str  # nome da regra que detectou (ver testgen/analysis.py)
    trecho: str  # linha de codigo da assercao


class OracleAudit(BaseModel):
    suite: Literal["from-code", "from-criteria"]
    total_testes: int
    passou_contra_current: int
    passou_contra_fixed: int
    falhou_antes: dict[str, bool]  # nome do teste -> falhou na base e passou na head
    assercoes_fracas: list[WeakAssertion]
    mutation_score: float | None = None
    mutantes_sobreviventes: list[str] = Field(default_factory=list)


class HistoryEntry(BaseModel):
    """Um passo do loop de refino: o que mudou no teste e o que o runner disse."""

    iteration: int
    diff: str
    runner_output: str
    decisao: str


class RefineState(TypedDict, total=False):
    scenario: Scenario
    test_path: str
    iteration: int
    max_iterations: int
    last_error: str | None
    error_class: Literal["erro_do_teste", "erro_do_codigo", "ambiguidade_do_requisito"] | None
    history: list[HistoryEntry]
    frozen_paths: list[str]
    stop_reason: Literal["sucesso", "limite_iteracoes", "erro_repetido", "escalado"] | None
    escalation: str | None
    # campos de apoio, para levar opcoes da CLI ate cada no sem uma classe de config a parte
    allow_source_edits: bool
    show_diff: bool
    work_dir: str  # sandbox temporario com app/ e o arquivo de teste
