"""Calibracao do mapa de risco contra incidentes historicos reais (ou, aqui,
ficticios): confere quantos arquivos que ja causaram incidente aparecem no
topo do ranking, e explica os que ficaram de fora - o slide 10 virando
comando (usado por risk/map.py --calibrate)."""

import json
from dataclasses import dataclass
from pathlib import Path

from pr_reviewer.risk.score import ScoreReport


@dataclass
class IncidentCheck:
    path: str
    hit: bool
    rank: int | None
    score: float | None
    piores_sinais: list[tuple[str, float]]  # so preenchido quando hit=False


@dataclass
class CalibrationResult:
    top_n: int
    total_incident_files: int
    hits: int
    checks: list[IncidentCheck]


def load_incidents(path: Path) -> list[dict]:
    return json.loads(path.read_text())


def incident_files(incidents: list[dict]) -> list[str]:
    """Arquivos distintos citados nos incidentes, na ordem em que aparecem."""
    vistos: list[str] = []
    for incidente in incidents:
        for arquivo in incidente["arquivos"]:
            if arquivo not in vistos:
                vistos.append(arquivo)
    return vistos


def calibrate(report: ScoreReport, incidents: list[dict], top_n: int = 10) -> CalibrationResult:
    por_caminho = {f.path: f for f in report.files}
    posicao = {f.path: i + 1 for i, f in enumerate(report.files)}

    checks: list[IncidentCheck] = []
    for caminho in incident_files(incidents):
        escore = por_caminho.get(caminho)
        if escore is None:
            # arquivo do incidente nem aparece no repositorio analisado
            # (renomeado, removido, ou incidentes.json aponta pra outro repo)
            checks.append(IncidentCheck(path=caminho, hit=False, rank=None, score=None, piores_sinais=[]))
            continue

        rank = posicao[caminho]
        hit = rank <= top_n
        piores: list[tuple[str, float]] = []
        if not hit:
            piores = sorted(escore.percentiles.items(), key=lambda item: item[1])[:3]

        checks.append(IncidentCheck(path=caminho, hit=hit, rank=rank, score=escore.score, piores_sinais=piores))

    return CalibrationResult(
        top_n=top_n,
        total_incident_files=len(checks),
        hits=sum(1 for c in checks if c.hit),
        checks=checks,
    )


def print_calibration(console, resultado: CalibrationResult) -> None:
    console.rule("Calibracao contra incidentes historicos")
    console.print(
        f"[bold]{resultado.hits}/{resultado.total_incident_files}[/bold] "
        f"arquivos de incidente estao no top {resultado.top_n} do ranking"
    )
    for c in resultado.checks:
        if c.hit:
            console.print(f"  [green]OK[/green]     {c.path} (posicao {c.rank}, escore {c.score:.3f})")
        elif c.rank is not None:
            sinais = ", ".join(f"{nome}={valor:.2f}" for nome, valor in c.piores_sinais)
            console.print(
                f"  [red]FALTOU[/red] {c.path} (posicao {c.rank}, escore {c.score:.3f}) "
                f"- sinais mais baixos: {sinais}"
            )
        else:
            console.print(f"  [red]FALTOU[/red] {c.path} - arquivo nao encontrado no repositorio analisado")
