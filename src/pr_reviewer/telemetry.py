"""Registro de execucao do pipeline de QA: simples, um json por execucao em
out/runs/<timestamp>.json.

# ESCALA: em producao isso iria para um coletor de telemetria de verdade
# (ex: OpenTelemetry, com as convencoes semanticas de IA generativa -
# gen_ai.usage.input_tokens, gen_ai.usage.output_tokens etc), nao um
# arquivo json local sem indice nem retencao.
"""

import hashlib
import json
import subprocess
import time
from pathlib import Path

from rich.console import Console

from pr_reviewer import config

console = Console()

RUNS_DIR = config.PROJECT_ROOT / "out" / "runs"

# valores ilustrativos, so para o exercicio - nao sao o preco real de nenhum
# modelo, o ponto e mostrar QUE custo e medido, nao o numero exato
CUSTO_POR_1K_TOKENS_ENTRADA = 0.0001
CUSTO_POR_1K_TOKENS_SAIDA = 0.0004


def prompt_version() -> str:
    """Hash do modulo de prompts do agente - identifica qual versao do
    prompt gerou este resultado, sem guardar o texto inteiro a cada run."""
    caminho = config.PROJECT_ROOT / "src" / "pr_reviewer" / "prompts.py"
    return hashlib.sha256(caminho.read_bytes()).hexdigest()[:12]


def estimar_custo(tokens_entrada: int, tokens_saida: int) -> float:
    return (tokens_entrada / 1000) * CUSTO_POR_1K_TOKENS_ENTRADA + (tokens_saida / 1000) * CUSTO_POR_1K_TOKENS_SAIDA


def head_sha(repo: Path) -> str:
    resultado = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True)
    return resultado.stdout.strip() or "sem-commit"


def build_record(pr_number: int, profile: str, etapas: list[dict], achados_publicados: int) -> dict:
    etapas_completas = []
    for etapa in etapas:
        completa = dict(etapa)
        completa.setdefault("tokens_entrada", 0)
        completa.setdefault("tokens_saida", 0)
        completa["custo_estimado"] = round(estimar_custo(completa["tokens_entrada"], completa["tokens_saida"]), 6)
        etapas_completas.append(completa)

    custo_total = sum(e["custo_estimado"] for e in etapas_completas)
    custo_por_achado = (custo_total / achados_publicados) if achados_publicados else custo_total

    return {
        "pr": pr_number,
        "commit": head_sha(config.PROJECT_ROOT),
        "perfil": profile,
        "versao_prompt": prompt_version(),
        "etapas": etapas_completas,
        "totais": {
            "custo_por_pr": round(custo_total, 6),
            "custo_por_achado_publicado": round(custo_por_achado, 6),
            "duracao_total": round(sum(e["duracao"] for e in etapas_completas), 3),
        },
    }


def save_run(pr_number: int, profile: str, etapas: list[dict], achados_publicados: int) -> tuple[Path, dict]:
    registro = build_record(pr_number, profile, etapas, achados_publicados)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    destino = RUNS_DIR / f"{int(time.time() * 1000)}.json"
    destino.write_text(json.dumps(registro, indent=2, ensure_ascii=False))
    return destino, registro


def print_summary(registro: dict) -> None:
    console.rule("Resumo de telemetria")
    console.print(
        f"PR #{registro['pr']} | perfil: {registro['perfil']} | "
        f"commit: {registro['commit'][:8]} | versao do prompt: {registro['versao_prompt']}"
    )
    for etapa in registro["etapas"]:
        console.print(
            f"  {etapa['etapa']:<22} {etapa['duracao']:>6.2f}s  "
            f"tokens: {etapa['tokens_entrada']}/{etapa['tokens_saida']}  "
            f"custo: ${etapa['custo_estimado']:.6f}  decisao: {etapa['decisao']}"
        )
    totais = registro["totais"]
    console.print(
        f"[bold]total: {totais['duracao_total']:.2f}s | custo por PR: ${totais['custo_por_pr']:.6f} | "
        f"custo por achado publicado: ${totais['custo_por_achado_publicado']:.6f}[/bold]"
    )
