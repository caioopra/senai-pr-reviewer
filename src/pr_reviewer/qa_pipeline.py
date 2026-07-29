"""Demo 3: pipeline de QA unico, roteado pela faixa de risco.

    uv run python -m pr_reviewer.qa_pipeline --pr 1 --profile auto
    uv run python -m pr_reviewer.qa_pipeline --pr 1 --profile alto --no-llm

Seis etapas (LangGraph), sempre nesta ordem, mas nao todas rodam em toda
faixa - o roteamento pula etapas por faixa (baixo pula cobertura_de_aceitacao
e auditar_rede; medio pula so auditar_rede; alto roda as seis):

    classificar_risco -> review -> cobertura_de_aceitacao ->
    selecionar_testes -> auditar_rede -> publicar

# ESCALA: cada execucao roda do inicio ao fim, sincrona, num processo so. Com
# volume real (varios PRs por minuto), o certo nao e enfileirar execucoes do
# MESMO PR (a segunda invalida o resultado da primeira antes dela terminar,
# ja que o commit mudou) - e cancelar a execucao anterior daquele PR
# especifico e comecar a nova, mantendo so a mais recente por PR na fila.

# ESCALA: a deduplicacao de publicacao (out/qa_published.json) e um arquivo
# local por maquina. Com mais de um worker processando PRs, isso precisa
# virar estado compartilhado (banco/cache distribuido) - dois workers no
# mesmo PR ao mesmo tempo com arquivo local podem publicar duas vezes.
"""

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

from langgraph.graph import END, START, StateGraph
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from typing_extensions import TypedDict

from pr_reviewer import config, diff, telemetry
from pr_reviewer.context import build_context, estimate_tokens
from pr_reviewer.prompts import REVIEWER_SYSTEM_PROMPT
from pr_reviewer.risk import calibrate, depgraph, score, select as select_mod
from pr_reviewer.schema import Finding, ReviewResult

console = Console()

DEFAULT_RISK_REPO = config.FIXTURES_DIR / "history_repo"
PUBLISHED_STATE_FILE = config.PROJECT_ROOT / "out" / "qa_published.json"
BUDGET_POR_FAIXA = {"baixo": 15, "medio": 60, "alto": 120}
PROFUNDIDADE_POR_FAIXA = {"baixo": "superficial", "medio": "padrao", "alto": "profundo"}
BAND_RANK = {"baixo": 0, "medio": 1, "alto": 2}
LIMIAR_MUTATION_SCORE = 0.5


def anuncia_etapa(nome: str) -> None:
    """Marca no terminal a entrada em cada etapa do grafo, em tempo real -
    sem isso, quem esta assistindo so ve silencio ate o comentario final
    aparecer de uma vez, e nao da pra explicar o roteamento acontecendo."""
    console.rule(f"[bold cyan]etapa: {nome}[/bold cyan]")


class QAState(TypedDict, total=False):
    pr_number: int
    risk_repo: str
    weights_path: str
    requested_profile: str
    no_llm: bool
    pr_meta: dict
    band: str
    band_forced: bool
    band_calculada: str
    band_scores: dict
    review_findings: list
    review_depth: str
    degraded: list[str]
    coverage_notes: list[str]
    escalations: list[str]
    selected_tests: list[str]
    test_summary: dict
    mutation_summary: dict | None
    telemetry_steps: list[dict]
    comment_body: str
    published: bool
    comments_count: int


# --------------------------------------------------------------------------
# fixture do PR: mesmo diretorio usado por risk/select.py (Demo 2), so que
# aqui tambem le pull.json/issue.json (formato FixtureClient) pra reusar
# pr_reviewer.context.build_context sem duplicar a montagem do pacote
# --------------------------------------------------------------------------


def load_pr_meta(pr_number: int) -> dict:
    import json

    base = config.FIXTURES_DIR / "risk_prs" / f"pr_{pr_number}"
    if not base.exists():
        raise SystemExit(f"{base} nao existe - nao ha fixture pra este numero de PR")
    pull = json.loads((base / "pull.json").read_text())
    files = json.loads((base / "files.json").read_text())
    issue_path = base / "issue.json"
    issue = json.loads(issue_path.read_text()) if issue_path.exists() else None
    return {"pull": pull, "files": files, "issue": issue}


# --------------------------------------------------------------------------
# etapa 1: classificar_risco - deterministica, sem LLM
# --------------------------------------------------------------------------


def classificar_risco_node(state: QAState) -> dict:
    anuncia_etapa("classificar_risco (deterministica, sem LLM)")
    t0 = time.monotonic()
    console.print(f"[dim]lendo mapa de risco de {state['risk_repo']}...[/dim]")
    report = score.score_repo(Path(state["risk_repo"]), Path(state["weights_path"]))
    escore_por_arquivo = {f.path: f.score for f in report.files}
    band_por_arquivo = {f.path: f.band for f in report.files}

    arquivos = [f["filename"] for f in state["pr_meta"]["files"]]
    scores_tocados = {a: escore_por_arquivo.get(a) for a in arquivos}
    for arquivo in arquivos:
        escore = escore_por_arquivo.get(arquivo)
        faixa = band_por_arquivo.get(arquivo)
        if escore is None:
            console.print(f"  {arquivo}: fora do mapa de risco (nao rastreado em {state['risk_repo']})")
        else:
            console.print(f"  {arquivo}: escore {escore:.3f} ({faixa})")

    bandas_tocadas = [band_por_arquivo[a] for a in arquivos if a in band_por_arquivo]
    banda_calculada = max(bandas_tocadas, key=lambda b: BAND_RANK[b]) if bandas_tocadas else "medio"

    forcada = state["requested_profile"] != "auto"
    banda_final = state["requested_profile"] if forcada else banda_calculada

    decisao = f"banda: {banda_final}"
    if forcada:
        decisao += f" (forcada via --profile, o escore indicaria {banda_calculada})"
    else:
        decisao += f" (pelo escore - pior arquivo tocado entre {len(arquivos)})"
    console.print(f"[bold]{decisao}[/bold]")

    passos = list(state.get("telemetry_steps", []))
    passos.append({"etapa": "classificar_risco", "duracao": time.monotonic() - t0, "decisao": decisao})
    return {
        "band": banda_final,
        "band_forced": forcada,
        "band_calculada": banda_calculada,
        "band_scores": scores_tocados,
        "telemetry_steps": passos,
    }


# --------------------------------------------------------------------------
# etapa 2: review - a unica etapa que pode usar LLM (exceto na banda baixa,
# que e superficial/deterministica por definicao, faixa alguma dependencia
# de modelo)
# --------------------------------------------------------------------------

PADRAO_RETORNO_SILENCIOSO = re.compile(r"-\s*raise \w+.*\n(?:[^\n]*\n)*?\+\s*return None\b")


def deterministic_review(pr_files: list[dict]) -> list[Finding]:
    """Checagem estrutural simples, sem LLM: usada na banda baixa (sempre) e
    em qualquer banda quando --no-llm degrada a etapa. Detecta um padrao
    unico e concreto (raise virou "return None") em vez de fingir que
    substitui uma revisao de verdade."""
    achados = []
    for f in pr_files:
        patch = f.get("patch") or ""
        if not PADRAO_RETORNO_SILENCIOSO.search(patch):
            continue
        linhas = diff.annotate(patch)
        linha = next((n for n, c in linhas if "return None" in c), linhas[-1][0] if linhas else 1)
        achados.append(
            Finding(
                path=f["filename"],
                line_start=linha,
                line_end=linha,
                category="bug",
                severity="major",
                confidence=0.6,
                evidence="return None",
                rationale=(
                    "checagem estrutural (sem LLM): um raise virou 'return None' - "
                    "chamadores que esperam um dict de retorno quebram silenciosamente"
                ),
                suggested_fix="manter o erro explicito ou implementar de verdade, nao silenciar com None",
            )
        )
    return achados


_reviewer_llm = None


def _get_review_llm():
    global _reviewer_llm
    if _reviewer_llm is None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        config.require_gemini_key()
        llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash-lite", temperature=0)
        _reviewer_llm = llm.with_structured_output(ReviewResult, method="json_schema")
    return _reviewer_llm


def review_node(state: QAState) -> dict:
    # ESCALA: uma chamada de LLM que estoura o limite do provedor (429, como
    # vimos ao validar isto contra o free tier do gemini-2.5-flash-lite) hoje
    # propaga o erro e derruba o pipeline inteiro. Em producao, o certo e
    # retentativa com espera crescente (exponential backoff) nos limites do
    # provedor, nao so deixar a excecao subir.
    depth = PROFUNDIDADE_POR_FAIXA[state["band"]]
    anuncia_etapa(f"review (profundidade: {depth})")
    t0 = time.monotonic()
    degradado = list(state.get("degraded", []))
    tokens_entrada = tokens_saida = 0

    if depth == "superficial" or state["no_llm"]:
        if state["no_llm"] and depth != "superficial":
            degradado.append(f"review ({depth} -> deterministico, sem chamada de modelo)")
            console.print(f"[yellow]--no-llm: pulando chamada de modelo, review cai pra checagem estrutural[/yellow]")
        findings = deterministic_review(state["pr_meta"]["files"])
        decisao = f"review deterministico ({depth}): {len(findings)} achado(s)"
    else:
        console.print("[dim]montando pacote de contexto (diff anotada + convencoes)...[/dim]")
        contexto = build_context({"pr_meta": state["pr_meta"]})
        context_bundle = contexto["context_bundle"]
        system_prompt = REVIEWER_SYSTEM_PROMPT

        if depth == "profundo":
            from pr_reviewer.risk import impact as impact_mod

            arquivos_tocados = [f["filename"] for f in state["pr_meta"]["files"]]
            mais_arriscado = max(arquivos_tocados, key=lambda a: state["band_scores"].get(a) or 0)
            console.print(f"[dim]profundo: chamando risk.impact.classify_impact para {mais_arriscado} (1a chamada de LLM)...[/dim]")
            incidentes = calibrate.load_incidents(config.FIXTURES_DIR / "incidents.json")
            avaliacao = impact_mod.classify_impact(Path(state["risk_repo"]), mais_arriscado, incidentes)
            console.print(f"  classe de impacto: {avaliacao.classe_de_impacto} - {avaliacao.justificativa}")
            context_bundle += (
                f"\n\n=== impacto de negocio: {mais_arriscado} ===\n"
                f"classe: {avaliacao.classe_de_impacto}\njustificativa: {avaliacao.justificativa}\n"
                f"sinais: {', '.join(avaliacao.sinais_de_impacto)}"
            )
            tokens_entrada += estimate_tokens(context_bundle)

        console.print("[dim]chamando o modelo de review (2a chamada de LLM na banda alta)...[/dim]" if depth == "profundo" else "[dim]chamando o modelo de review...[/dim]")
        result = _get_review_llm().invoke([("system", system_prompt), ("human", context_bundle)])
        findings = result.findings
        tokens_entrada += estimate_tokens(context_bundle)
        tokens_saida += estimate_tokens(result.summary + "".join(f.rationale for f in findings))
        decisao = f"review {depth} via llm: {len(findings)} achado(s)"

    console.print(f"[bold]{decisao}[/bold]")
    for achado in findings:
        console.print(escape(f"  [{achado.severity}] {achado.path}:{achado.line_end} - {achado.rationale}"))

    passos = list(state.get("telemetry_steps", []))
    passos.append(
        {
            "etapa": "review",
            "duracao": time.monotonic() - t0,
            "tokens_entrada": tokens_entrada,
            "tokens_saida": tokens_saida,
            "decisao": decisao,
        }
    )
    return {"review_findings": findings, "review_depth": depth, "degraded": degradado, "telemetry_steps": passos}


# --------------------------------------------------------------------------
# etapa 3: cobertura_de_aceitacao - deterministica. Na banda media, verifica
# cobertura de teste dos arquivos tocados; na alta, verifica se o proprio PR
# tocou algum teste que cubra o que ele mudou (checagem ESTRUTURAL: existe
# teste relacionado E o PR o tocou - nao confere o CONTEUDO do cenario, isso
# ficaria pro testgen da Aula 2).
# --------------------------------------------------------------------------

LIMIAR_COBERTURA_BAIXA = 60.0


def cobertura_de_aceitacao_node(state: QAState) -> dict:
    if state["band"] == "medio":
        anuncia_etapa("cobertura_de_aceitacao (banda media: verificacao de cobertura)")
    else:
        anuncia_etapa("cobertura_de_aceitacao (banda alta: verificacao de cenario de aceitacao)")
    t0 = time.monotonic()
    notas: list[str] = []
    escalonamentos = list(state.get("escalations", []))
    arquivos_app = [f["filename"] for f in state["pr_meta"]["files"] if f["filename"].startswith("app/")]

    if state["band"] == "medio":
        from pr_reviewer.risk import signals as risk_signals

        repo_path = Path(state["risk_repo"])
        for arquivo in arquivos_app:
            cobertura = risk_signals.coverage(repo_path, arquivo)
            if cobertura is None:
                nota = f"{arquivo}: sem relatorio de cobertura"
                notas.append(nota)
            elif cobertura < LIMIAR_COBERTURA_BAIXA:
                nota = f"{arquivo}: cobertura baixa ({cobertura:.0f}%)"
                notas.append(nota)
            else:
                nota = f"{arquivo}: cobertura ok ({cobertura:.0f}%)"
            console.print(f"  {nota}")
        decisao = f"verificacao de cobertura: {len(notas)} nota(s)"
    else:  # alto
        arquivos_teste_no_pr = {f["filename"] for f in state["pr_meta"]["files"] if f["filename"].startswith("tests_app/")}
        grafo = depgraph.build_reverse_graph(config.PROJECT_ROOT)
        for arquivo in arquivos_app:
            testes_relacionados = depgraph.affected_tests(arquivo, grafo)
            if not testes_relacionados:
                notas.append(f"{arquivo}: nenhum teste em tests_app/ cobre este arquivo")
                escalonamentos.append(f"{arquivo}: risco alto e nao existe NENHUM teste de aceitacao cobrindo o arquivo")
                console.print(f"  [red]{arquivo}: sem nenhum teste relacionado - escalando[/red]")
            elif not (testes_relacionados & arquivos_teste_no_pr):
                notas.append(f"{arquivo}: tem teste(s), mas o PR nao tocou nenhum deles")
                escalonamentos.append(f"{arquivo}: risco alto e o PR nao tocou nenhum teste de aceitacao relacionado")
                console.print(f"  [yellow]{arquivo}: tem teste(s) ({', '.join(sorted(testes_relacionados))}), mas o PR nao tocou nenhum - escalando[/yellow]")
            else:
                console.print(f"  [green]{arquivo}: PR tocou teste relacionado[/green]")
        decisao = f"verificacao de cenario de aceitacao: {len(notas)} nota(s)"

    console.print(f"[bold]{decisao}[/bold]" + (f", {len(escalonamentos)} escalonamento(s)" if escalonamentos else ""))

    passos = list(state.get("telemetry_steps", []))
    passos.append({"etapa": "cobertura_de_aceitacao", "duracao": time.monotonic() - t0, "decisao": decisao})
    return {"coverage_notes": notas, "escalations": escalonamentos, "telemetry_steps": passos}


# --------------------------------------------------------------------------
# etapa 4: selecionar_testes - reusa risk/select.py inteiro (Demo 2), so que
# com orcamento decidido pela faixa em vez de um --budget explicito
# --------------------------------------------------------------------------


def selecionar_testes_node(state: QAState) -> dict:
    anuncia_etapa("selecionar_testes (reusa a Demo 2 inteira)")
    t0 = time.monotonic()
    _, overrides = select_mod.load_pr_fixture(state["pr_number"])
    pr_files = state["pr_meta"]["files"]

    console.print("[dim]1/5 mapeando arquivos do diff para testes afetados via grafo de dependencia...[/dim]")
    risk_report = score.score_repo(Path(state["risk_repo"]), Path(state["weights_path"]))
    grafo = depgraph.build_reverse_graph(config.PROJECT_ROOT)
    coverage_map = depgraph.load_coverage_map(config.PROJECT_ROOT / "out" / "coverage_map.json")
    durations = select_mod.load_durations()
    detections = select_mod.load_detections()

    itens = select_mod.rank_affected_tests(pr_files, risk_report, grafo, coverage_map, durations, detections)
    total = len(select_mod.all_test_files())
    console.print(f"  {len(itens)}/{total} arquivos de teste afetados")

    console.print("[dim]2/5 ordenando por risco do arquivo, historico de deteccao e duracao...[/dim]")
    for item in itens[:5]:
        console.print(f"  {item.path} - risco {item.risco:.2f} (disparado por {item.gatilho})")
    if len(itens) > 5:
        console.print(f"  ... e mais {len(itens) - 5}")

    budget = BUDGET_POR_FAIXA[state["band"]]
    console.print(f"[dim]3/5 cortando pelo orcamento da banda {state['band']} ({budget}s)...[/dim]")
    select_mod.apply_budget(itens, budget, order_only=False)
    selecionados = [i for i in itens if i.incluido]
    cortados = len(itens) - len(selecionados)
    console.print(f"  {len(selecionados)}/{len(itens)} cabem no orcamento" + (f" ({cortados} cortado(s))" if cortados else ""))

    console.print(f"[dim]4/5 executando {len(selecionados)} teste(s) selecionado(s)...[/dim]")
    resultados = select_mod.run_tests([i.path for i in selecionados], overrides)
    falharam = []
    for item in selecionados:
        passou, duracao_real = resultados.get(item.path, (True, 0.0))
        durations[item.path] = duracao_real
        status = "passou" if passou else "falhou"
        console.print(f"  {item.path}: {status} ({duracao_real:.2f}s)")
        if not passou:
            detections[item.path] = detections.get(item.path, 0) + 1
            falharam.append(item.path)
    select_mod.save_durations(durations)
    select_mod.save_detections(detections)

    resumo = {
        "total_arquivos_teste": total,
        "afetados": len(itens),
        "selecionados": len(selecionados),
        "budget_segundos": budget,
        "falharam": falharam,
        "gatilhos": {i.gatilho for i in selecionados},
    }
    decisao = f"{len(selecionados)}/{len(itens)} testes selecionados (orcamento {budget}s), {len(falharam)} falha(s)"
    console.print(f"[dim]5/5 resultado:[/dim] [bold]{decisao}[/bold]")

    passos = list(state.get("telemetry_steps", []))
    passos.append({"etapa": "selecionar_testes", "duracao": time.monotonic() - t0, "decisao": decisao})
    return {
        "selected_tests": [i.path for i in selecionados],
        "test_summary": resumo,
        "telemetry_steps": passos,
    }


# --------------------------------------------------------------------------
# etapa 5: auditar_rede - so na banda alta. Mutation testing (mutmut) sobre
# o arquivo de app/ mais arriscado tocado pelo diff, contra os testes que o
# risk/select.py selecionou pra ele - a mesma tecnica da Aula 2
# (testgen/oracle_check.py), generalizada pra qualquer arquivo em vez de so
# app/refunds.py.
# --------------------------------------------------------------------------


def _mutmut_env() -> dict[str, str]:
    import os

    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "LANG": "C.UTF-8"}


def mutate_file(app_file_rel: str, test_paths: list[str], timeout: int = 90) -> tuple[float | None, list[str]]:
    with tempfile.TemporaryDirectory(prefix="qa_mutmut_") as tmp:
        temp_dir = Path(tmp)
        app_dir = temp_dir / "app"
        app_dir.mkdir()
        for arquivo in (config.PROJECT_ROOT / "app").glob("*.py"):
            shutil.copy(arquivo, app_dir / arquivo.name)

        tests_dir = temp_dir / "tests"
        tests_dir.mkdir()
        shutil.copy(config.PROJECT_ROOT / "tests_app" / "conftest.py", tests_dir / "conftest.py")
        for rel in test_paths:
            origem = config.PROJECT_ROOT / rel
            shutil.copy(origem, tests_dir / origem.name)

        nome_arquivo = Path(app_file_rel).name
        (temp_dir / "setup.cfg").write_text(f"[mutmut]\nsource_paths=app\nonly_mutate=app/{nome_arquivo}\n")

        env = _mutmut_env()
        try:
            subprocess.run(
                [sys.executable, "-m", "mutmut", "run"], cwd=temp_dir, env=env, capture_output=True, text=True, timeout=timeout
            )
            listagem = subprocess.run(
                [sys.executable, "-m", "mutmut", "results", "--all", "true"],
                cwd=temp_dir, env=env, capture_output=True, text=True, timeout=30,
            )
        except subprocess.TimeoutExpired:
            return None, []

        mutantes = []
        for linha in listagem.stdout.splitlines():
            linha = linha.strip()
            if ":" not in linha:
                continue
            nome, status = (parte.strip() for parte in linha.rsplit(":", 1))
            mutantes.append((nome, status))

        if not mutantes:
            return None, []

        sobreviventes = [nome for nome, status in mutantes if status != "killed"]
        score_calculado = (len(mutantes) - len(sobreviventes)) / len(mutantes)
        return score_calculado, sobreviventes


def auditar_rede_node(state: QAState) -> dict:
    anuncia_etapa("auditar_rede (so na banda alta: mutation testing)")
    t0 = time.monotonic()
    arquivos_app_no_pr = [f["filename"] for f in state["pr_meta"]["files"] if f["filename"].startswith("app/")]
    escalonamentos = list(state.get("escalations", []))

    if not arquivos_app_no_pr:
        decisao = "nenhum arquivo de app/ no diff - mutation testing pulado"
        console.print(f"[dim]{decisao}[/dim]")
        resumo = None
    else:
        alvo = max(arquivos_app_no_pr, key=lambda a: state["band_scores"].get(a) or 0)
        testes_do_alvo = [
            t for t in state["selected_tests"] if alvo in state["test_summary"].get("gatilhos", set()) or True
        ]
        # so os testes cujo arquivo de app correspondente e o alvo (por nome:
        # tests_app/test_x.py testa app/x.py) - heuristica simples e visivel
        base = Path(alvo).stem
        testes_do_alvo = [t for t in state["selected_tests"] if Path(t).stem == f"test_{base}"]
        if not testes_do_alvo:
            testes_do_alvo = state["selected_tests"]

        console.print(
            f"[dim]mutando {alvo} (o arquivo de maior risco no diff) e rodando "
            f"{len(testes_do_alvo)} teste(s) contra cada mutante (mutmut, isso demora alguns segundos)...[/dim]"
        )
        mscore, sobreviventes = mutate_file(alvo, testes_do_alvo)
        resumo = {"arquivo": alvo, "mutation_score": mscore, "sobreviventes": sobreviventes, "testes_usados": testes_do_alvo}

        if mscore is None:
            decisao = f"mutation testing em {alvo}: nao foi possivel calcular (timeout ou sem mutantes)"
        else:
            decisao = f"mutation testing em {alvo}: score {mscore:.0%}, {len(sobreviventes)} sobrevivente(s)"
            if mscore < LIMIAR_MUTATION_SCORE:
                escalonamentos.append(
                    f"{alvo}: mutation score {mscore:.0%} abaixo do limiar ({LIMIAR_MUTATION_SCORE:.0%}) - "
                    "a suite selecionada nao prova a mudanca com confianca"
                )
        console.print(f"[bold]{decisao}[/bold]")
        for nome in sobreviventes[:5]:
            console.print(f"  mutante sobrevivente: {nome}")

    passos = list(state.get("telemetry_steps", []))
    passos.append({"etapa": "auditar_rede", "duracao": time.monotonic() - t0, "decisao": decisao})
    return {"mutation_summary": resumo, "escalations": escalonamentos, "telemetry_steps": passos}


# --------------------------------------------------------------------------
# etapa 6: publicar - UM comentario consolidado (nunca um por etapa), com
# deduplicacao por fingerprint reaproveitando o padrao de idempotencia da
# Aula 1 (policy.py), so que a chave aqui e o pipeline inteiro, nao achado a
# achado.
# --------------------------------------------------------------------------


def render_comment(state: QAState) -> str:
    partes = [f"## Relatorio do pipeline de QA - PR #{state['pr_number']}\n"]
    faixa_nota = f"**faixa de risco**: {state['band']}"
    if state["band_forced"]:
        faixa_nota += f" (forcada via --profile; o escore indicaria **{state['band_calculada']}**)"
    partes.append(faixa_nota)

    findings = state.get("review_findings", [])
    partes.append(f"\n### Review ({state['review_depth']})\n{len(findings)} achado(s):")
    for f in findings:
        partes.append(f"- **[{f.severity}]** {f.path}:{f.line_end} - {f.rationale}")

    if state.get("coverage_notes"):
        partes.append("\n### Cobertura / cenario de aceitacao")
        for nota in state["coverage_notes"]:
            partes.append(f"- {nota}")

    resumo_testes = state.get("test_summary", {})
    if resumo_testes:
        partes.append(
            f"\n### Testes selecionados\n{resumo_testes['selecionados']}/{resumo_testes['afetados']} "
            f"testes rodados (orcamento {resumo_testes['budget_segundos']}s), "
            f"{len(resumo_testes.get('falharam', []))} falha(s)"
        )

    mutacao = state.get("mutation_summary")
    if mutacao:
        partes.append(
            f"\n### Mutation testing\n{mutacao['arquivo']}: score "
            f"{mutacao['mutation_score']:.0%}" if mutacao["mutation_score"] is not None else "n/d"
        )

    if state.get("escalations"):
        partes.append("\n### Escalonamento humano")
        for e in state["escalations"]:
            partes.append(f"- {e}")

    if state.get("degraded"):
        partes.append("\n### Degradado (--no-llm)")
        for d in state["degraded"]:
            partes.append(f"- {d}")

    return "\n".join(partes)


def load_published() -> dict[str, list[str]]:
    import json

    return json.loads(PUBLISHED_STATE_FILE.read_text()) if PUBLISHED_STATE_FILE.exists() else {}


def save_published(dados: dict[str, list[str]]) -> None:
    import json

    PUBLISHED_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    PUBLISHED_STATE_FILE.write_text(json.dumps(dados, indent=2, ensure_ascii=False))


def publicar_node(state: QAState) -> dict:
    anuncia_etapa("publicar (UM comentario consolidado, nunca um por etapa)")
    t0 = time.monotonic()
    corpo = render_comment(state)
    fingerprint = hashlib.sha256(f"{state['pr_number']}|{state['band']}|{corpo}".encode()).hexdigest()

    publicados = load_published()
    ja_publicado = fingerprint in publicados.get(str(state["pr_number"]), [])

    if ja_publicado:
        decisao = "idempotencia: fingerprint identico ja publicado antes, pulando"
        publicado, comments_count = False, 0
    else:
        publicados.setdefault(str(state["pr_number"]), []).append(fingerprint)
        save_published(publicados)
        decisao = "publicado (dry-run: nenhuma chamada de rede, so o payload consolidado)"
        publicado, comments_count = True, 1
    console.print(f"[bold]{decisao}[/bold]")

    passos = list(state.get("telemetry_steps", []))
    passos.append({"etapa": "publicar", "duracao": time.monotonic() - t0, "decisao": decisao})
    return {"comment_body": corpo, "published": publicado, "comments_count": comments_count, "telemetry_steps": passos}


# --------------------------------------------------------------------------
# grafo: seis etapas fixas na ordem do slide, roteamento pula etapas por
# faixa (nao reordena, so decide se uma etapa roda)
# --------------------------------------------------------------------------


def rota_apos_review(state: QAState) -> str:
    return "selecionar_testes" if state["band"] == "baixo" else "cobertura_de_aceitacao"


def rota_apos_selecionar(state: QAState) -> str:
    return "auditar_rede" if state["band"] == "alto" else "publicar"


def build_qa_graph(review_fn: Callable[[QAState], dict] = review_node):
    workflow = StateGraph(QAState)
    workflow.add_node("classificar_risco", classificar_risco_node)
    workflow.add_node("review", review_fn)
    workflow.add_node("cobertura_de_aceitacao", cobertura_de_aceitacao_node)
    workflow.add_node("selecionar_testes", selecionar_testes_node)
    workflow.add_node("auditar_rede", auditar_rede_node)
    workflow.add_node("publicar", publicar_node)

    workflow.add_edge(START, "classificar_risco")
    workflow.add_edge("classificar_risco", "review")
    workflow.add_conditional_edges(
        "review", rota_apos_review, {"cobertura_de_aceitacao": "cobertura_de_aceitacao", "selecionar_testes": "selecionar_testes"}
    )
    workflow.add_edge("cobertura_de_aceitacao", "selecionar_testes")
    workflow.add_conditional_edges("selecionar_testes", rota_apos_selecionar, {"auditar_rede": "auditar_rede", "publicar": "publicar"})
    workflow.add_edge("auditar_rede", "publicar")
    workflow.add_edge("publicar", END)
    return workflow.compile()


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--profile", choices=["auto", "baixo", "medio", "alto"], default="auto")
    parser.add_argument("--no-llm", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="default: o pipeline nunca publica de verdade nesta demo")
    parser.add_argument("--repo", default=str(DEFAULT_RISK_REPO), help="repositorio usado pro escore de risco (ver Demo 1)")
    parser.add_argument("--weights", default=str(score.DEFAULT_WEIGHTS_PATH))
    args = parser.parse_args()

    if not args.no_llm:
        config.require_gemini_key()

    pr_meta = load_pr_meta(args.pr)
    console.print(f"[bold]PR #{args.pr}[/bold]: {pr_meta['pull'].get('title')} ({len(pr_meta['files'])} arquivos)")
    for f in pr_meta["files"]:
        console.print(f"  {f['filename']}")

    initial_state: QAState = {
        "pr_number": args.pr,
        "risk_repo": args.repo,
        "weights_path": args.weights,
        "requested_profile": args.profile,
        "no_llm": args.no_llm,
        "pr_meta": pr_meta,
        "degraded": [],
        "escalations": [],
        "telemetry_steps": [],
    }

    graph = build_qa_graph()
    inicio = time.monotonic()
    final_state = graph.invoke(initial_state)
    duracao_total = time.monotonic() - inicio

    console.rule("[bold]resultado final[/bold]")
    console.print(
        f"[bold]faixa: {final_state['band']}[/bold]"
        + (f" (forcada, escore indicaria {final_state['band_calculada']})" if final_state["band_forced"] else " (pelo escore)")
    )
    console.print(f"etapas percorridas: {' -> '.join(p['etapa'] for p in final_state['telemetry_steps'])}")

    if final_state.get("degraded"):
        console.print(f"[yellow]degradado por --no-llm: {'; '.join(final_state['degraded'])}[/yellow]")

    console.print(Panel(escape(final_state["comment_body"]), title="Comentario consolidado (payload de publicacao)"))
    console.print(
        f"published={final_state['published']} comments_count={final_state['comments_count']} "
        f"(dry-run: esta demo nunca publica de verdade, so imprime o payload)"
    )

    destino, registro = telemetry.save_run(
        args.pr, final_state["band"], final_state["telemetry_steps"], final_state["comments_count"]
    )
    telemetry.print_summary(registro)
    console.print(f"[dim]telemetria completa em {destino}[/dim]")
    console.print(f"[dim]tempo total do pipeline: {duracao_total:.2f}s[/dim]")


if __name__ == "__main__":
    main()
