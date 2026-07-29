"""Testes do pipeline de QA (qa_pipeline.py): roteamento por faixa,
degradacao sem modelo e idempotencia de publicacao. Usa FakeLLM (no lugar do
no de review) e isola cache/estado em tmp_path - nenhuma chamada de rede."""

import pytest

from pr_reviewer import qa_pipeline
from pr_reviewer.risk import score as score_mod
from pr_reviewer.risk import select as select_mod
from pr_reviewer.schema import Finding


@pytest.fixture(autouse=True)
def isola_estado(tmp_path, monkeypatch):
    # cada teste grava cache/estado no tmp_path, nunca no out/ real do projeto
    monkeypatch.setattr(score_mod, "CACHE_DIR", tmp_path / "risk_cache")
    monkeypatch.setattr(select_mod, "DURATIONS_CACHE", tmp_path / "test_durations.json")
    monkeypatch.setattr(select_mod, "DETECTIONS_CACHE", tmp_path / "test_detection_history.json")
    monkeypatch.setattr(qa_pipeline, "PUBLISHED_STATE_FILE", tmp_path / "qa_published.json")
    # roda pytest de verdade por subprocesso e mutation testing (mutmut) sao
    # caros e ja validados manualmente pelas Demos - aqui isolamos as duas
    # coisas caras pra manter a suite rapida e deterministica
    monkeypatch.setattr(select_mod, "run_tests", lambda paths, overrides=None: {p: (True, 0.01) for p in paths})
    monkeypatch.setattr(qa_pipeline, "mutate_file", lambda arquivo, testes, timeout=90: (0.9, []))


@pytest.fixture
def risk_repo(make_git_repo):
    arquivos_pr = ["app/pricing.py", "app/config.py", "app/notifications.py", "app/payments.py", "app/orders.py"]
    conteudo = "x = 1\ny = 2\nz = 3\n"
    commits = [{"files": {a: conteudo for a in arquivos_pr}, "message": "feat: cria modulos", "date": "2025-01-01T10:00:00"}]
    commits += [
        {
            "files": {arquivos_pr[0]: f"x = {i + 100}\ny = 2\nz = 3\n"},
            "message": f"fix: ajuste {i}",
            "date": f"2025-06-{i:02d}T10:00:00",
        }
        for i in range(1, 10)
    ]
    return make_git_repo(commits)


def make_fake_review_node(findings=None):
    def node(state):
        passos = list(state.get("telemetry_steps", []))
        passos.append({"etapa": "review", "duracao": 0.0, "decisao": "fake"})
        depth = qa_pipeline.PROFUNDIDADE_POR_FAIXA[state["band"]]
        return {"review_findings": findings or [], "review_depth": depth, "degraded": [], "telemetry_steps": passos}

    return node


def base_state(risk_repo, profile: str, no_llm: bool = False) -> qa_pipeline.QAState:
    pr_meta = qa_pipeline.load_pr_meta(1)
    return {
        "pr_number": 1,
        "risk_repo": str(risk_repo),
        "weights_path": str(score_mod.DEFAULT_WEIGHTS_PATH),
        "requested_profile": profile,
        "no_llm": no_llm,
        "pr_meta": pr_meta,
        "degraded": [],
        "escalations": [],
        "telemetry_steps": [],
    }


ETAPAS_POR_FAIXA = {
    "baixo": ["classificar_risco", "review", "selecionar_testes", "publicar"],
    "medio": ["classificar_risco", "review", "cobertura_de_aceitacao", "selecionar_testes", "publicar"],
    "alto": ["classificar_risco", "review", "cobertura_de_aceitacao", "selecionar_testes", "auditar_rede", "publicar"],
}


@pytest.mark.parametrize("faixa", ["baixo", "medio", "alto"])
def test_tres_faixas_percorrem_caminhos_diferentes_do_grafo(risk_repo, faixa):
    graph = qa_pipeline.build_qa_graph(review_fn=make_fake_review_node())
    final_state = graph.invoke(base_state(risk_repo, faixa))

    etapas = [p["etapa"] for p in final_state["telemetry_steps"]]
    assert etapas == ETAPAS_POR_FAIXA[faixa]
    assert final_state["band"] == faixa


def test_com_no_llm_o_pipeline_termina_e_produz_saida_util(risk_repo):
    # aqui usamos o review_node DE VERDADE (nao o fake): o ponto e provar que
    # ele mesmo se degrada sem chamar o modelo quando no_llm=True
    graph = qa_pipeline.build_qa_graph()
    final_state = graph.invoke(base_state(risk_repo, "medio", no_llm=True))

    assert final_state["published"] is True
    assert final_state["comment_body"]  # saida util, nao vazia
    assert any("review" in d for d in final_state["degraded"])
    assert final_state["review_depth"] == "padrao"


def test_rodar_duas_vezes_o_mesmo_pr_nao_duplica_publicacao(risk_repo):
    graph = qa_pipeline.build_qa_graph(review_fn=make_fake_review_node())
    estado_inicial = base_state(risk_repo, "medio")

    primeira = graph.invoke(dict(estado_inicial))
    segunda = graph.invoke(dict(estado_inicial))

    assert primeira["published"] is True
    assert primeira["comments_count"] == 1
    assert segunda["published"] is False
    assert segunda["comments_count"] == 0


def test_faixa_alta_escalona_quando_pr_nao_toca_teste_de_aceitacao(risk_repo):
    graph = qa_pipeline.build_qa_graph(review_fn=make_fake_review_node())
    final_state = graph.invoke(base_state(risk_repo, "alto"))

    # o PR fixture (fixtures/risk_prs/pr_1) so toca app/, nunca tests_app/ -
    # na faixa alta isso e sempre um escalonamento
    assert final_state["escalations"]


def test_findings_do_review_aparecem_no_comentario_consolidado(risk_repo):
    achado = Finding(
        path="app/payments.py", line_start=1, line_end=1, category="bug", severity="major",
        confidence=0.9, evidence="x", rationale="motivo de teste", suggested_fix="y",
    )
    graph = qa_pipeline.build_qa_graph(review_fn=make_fake_review_node([achado]))
    final_state = graph.invoke(base_state(risk_repo, "baixo"))

    assert "motivo de teste" in final_state["comment_body"]
