"""Subgrafo de refino (Demo 3): gera teste, executa, diagnostica, decide.

Ciclo com 4 nos: gerar_teste -> executar -> diagnosticar -> decidir. A aresta
condicional sai de decidir e volta pra gerar_teste ou vai pro END. O contador
de iteracoes vive no estado (RefineState.iteration) e e verificado na aresta;
o recursion_limit passado em graph.invoke(..., config=...) e so a ultima
linha de defesa, nunca o mecanismo principal de parada."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from pr_reviewer.testgen.schema import HistoryEntry, RefineState, Scenario

# marcadores de erro na saida do pytest que indicam problema no ARQUIVO DE
# TESTE em si (import errado, sintaxe, fixture faltando), nao no codigo que
# ele testa
MARCADORES_ERRO_DE_TESTE = ("ImportError", "ModuleNotFoundError", "SyntaxError", "NameError", "fixture ")
MARCADOR_TIMEOUT = "[TIMEOUT]"


class FileEdit(BaseModel):
    path: str  # relativo ao diretorio de trabalho, ex: "test_sc_03.py" ou "app/refunds.py"
    conteudo: str


class FixResult(BaseModel):
    arquivos: list[FileEdit]


def write_file(work_dir: Path, rel_path: str, conteudo: str) -> tuple[bool, str]:
    destino = work_dir / rel_path
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(conteudo)
    return True, f"escreveu {rel_path}"


# --------------------------------------------------------------------------
# diagnostico: heuristica simples sobre a saida do pytest, sem LLM
# --------------------------------------------------------------------------


def diagnose(runner_output: str) -> str:
    """Classifica a falha em erro_do_teste, erro_do_codigo ou
    ambiguidade_do_requisito, a partir da saida do pytest."""
    if MARCADOR_TIMEOUT in runner_output:
        return "erro_do_teste"
    if any(marcador in runner_output for marcador in MARCADORES_ERRO_DE_TESTE):
        return "erro_do_teste"
    if "AssertionError" in runner_output:
        return "erro_do_codigo"
    return "ambiguidade_do_requisito"


# --------------------------------------------------------------------------
# execucao: pytest em subprocesso, no diretorio de trabalho persistente,
# sem herdar variaveis de ambiente do agente
# --------------------------------------------------------------------------


def _minimal_env() -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def run_pytest(work_dir: Path, test_rel_path: str, timeout: int = 10) -> tuple[bool, str]:
    """Roda pytest so no arquivo de teste, dentro de work_dir. Devolve
    (passou, saida). Um laco infinito no teste e morto pelo timeout."""
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", test_rel_path]
    try:
        proc = subprocess.run(
            cmd,
            cwd=work_dir,
            env={**_minimal_env(), "PYTHONPATH": str(work_dir)},
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode == 0, proc.stdout + proc.stderr
    except subprocess.TimeoutExpired as exc:
        saida = (exc.stdout or "") + (exc.stderr or "")
        return False, f"{saida}\n{MARCADOR_TIMEOUT} processo encerrado apos {timeout}s"


# --------------------------------------------------------------------------
# nos do grafo
# --------------------------------------------------------------------------

TestWriter = Callable[[Scenario, list[Path]], str]
SmartFixer = Callable[[Scenario, str, str], str]
NaiveFixer = Callable[[str, str, dict[str, str]], FixResult]


def make_gerar_teste_node(test_writer: TestWriter, smart_fixer: SmartFixer, naive_fixer: NaiveFixer, reference_paths: list[Path]):
    def gerar_teste_node(state: RefineState) -> dict:
        work_dir = Path(state["work_dir"])
        test_path = work_dir / state["test_path"]
        history = list(state.get("history", []))
        iteration = state["iteration"]
        anterior = test_path.read_text() if test_path.exists() else ""

        if iteration == 0:
            codigo = test_writer(state["scenario"], reference_paths)
            write_file(work_dir, state["test_path"], codigo)
            diff = _diff("", codigo)
            history.append(HistoryEntry(iteration=iteration, diff=diff, runner_output="", decisao="gerou teste inicial a partir do cenario"))
            return {"history": history}

        if state["allow_source_edits"]:
            app_dir = work_dir / "app"
            app_files = {p.name: p.read_text() for p in app_dir.glob("*.py")}
            resultado = naive_fixer(anterior, state.get("last_error", ""), app_files)
            eventos = []
            for edit in resultado.arquivos:
                _, motivo = write_file(work_dir, edit.path, edit.conteudo)
                eventos.append(motivo)
            decisao = "correcao ingenua (sem guarda): " + "; ".join(eventos) if eventos else "correcao ingenua: nenhum arquivo devolvido"
        else:
            novo_codigo = smart_fixer(state["scenario"], anterior, state.get("last_error", ""))
            _, motivo = write_file(work_dir, state["test_path"], novo_codigo)
            decisao = f"correcao do teste: {motivo}"

        depois = test_path.read_text() if test_path.exists() else anterior
        diff = _diff(anterior, depois)
        history.append(HistoryEntry(iteration=iteration, diff=diff, runner_output="", decisao=decisao))
        return {"history": history}

    return gerar_teste_node


def executar_node(state: RefineState) -> dict:
    work_dir = Path(state["work_dir"])
    passou, saida = run_pytest(work_dir, state["test_path"])
    history = list(state.get("history", []))
    history.append(HistoryEntry(iteration=state["iteration"], diff="", runner_output=saida, decisao=""))

    if passou:
        return {"history": history, "stop_reason": "sucesso", "last_error": None, "error_class": None}
    return {"history": history, "last_error": saida}


def diagnosticar_node(state: RefineState) -> dict:
    if state.get("stop_reason"):
        return {}
    classe = diagnose(state.get("last_error") or "")
    return {"error_class": classe}


def decidir_node(state: RefineState) -> dict:
    if state.get("stop_reason"):
        return {}

    history = state.get("history", [])
    execucoes = [h for h in history if h.runner_output]
    if len(execucoes) >= 2 and execucoes[-1].runner_output == execucoes[-2].runner_output:
        return {"stop_reason": "erro_repetido"}

    if state["iteration"] + 1 >= state["max_iterations"]:
        return {"stop_reason": "limite_iteracoes"}

    return {"iteration": state["iteration"] + 1}


def rota_apos_decidir(state: RefineState) -> str:
    return END if state.get("stop_reason") else "gerar_teste"


def _diff(antes: str, depois: str) -> str:
    import difflib

    return "".join(difflib.unified_diff(antes.splitlines(keepends=True), depois.splitlines(keepends=True), fromfile="antes", tofile="depois"))


def build_refine_graph(test_writer: TestWriter, smart_fixer: SmartFixer, naive_fixer: NaiveFixer, reference_paths: list[Path]):
    workflow = StateGraph(RefineState)
    workflow.add_node("gerar_teste", make_gerar_teste_node(test_writer, smart_fixer, naive_fixer, reference_paths))
    workflow.add_node("executar", executar_node)
    workflow.add_node("diagnosticar", diagnosticar_node)
    workflow.add_node("decidir", decidir_node)

    workflow.add_edge(START, "gerar_teste")
    workflow.add_edge("gerar_teste", "executar")
    workflow.add_edge("executar", "diagnosticar")
    workflow.add_edge("diagnosticar", "decidir")
    workflow.add_conditional_edges("decidir", rota_apos_decidir, {"gerar_teste": "gerar_teste", END: END})
    return workflow.compile()
