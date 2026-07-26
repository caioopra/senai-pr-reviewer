"""Testa o contrato do grafo (estado flui pelos 5 nos, filtro reduz achados,
payload sai no formato certo). Nao testa a inteligencia do modelo: o no de
review e substituido por um FakeLLM deterministico, entao nenhuma chamada
de rede ou de API do Gemini acontece aqui."""

import pytest

from pr_reviewer import config
from pr_reviewer.github import FixtureClient
from pr_reviewer.graph import build_graph
from pr_reviewer.schema import Finding, ReviewResult


@pytest.fixture(autouse=True)
def isolate_state_file(tmp_path, monkeypatch):
    # os testes nao podem sujar a memoria de deduplicacao real do projeto
    monkeypatch.setattr(config, "STATE_FILE", tmp_path / "state.json")


class FakeLLM:
    def __init__(self, result: ReviewResult):
        self.result = result

    def invoke(self, messages):
        return self.result


def make_fake_review_node(result: ReviewResult):
    fake = FakeLLM(result)

    def node(state):
        r = fake.invoke([("system", ""), ("human", state["context_bundle"])])
        return {"summary": r.summary, "findings": r.findings}

    return node


def base_state(**overrides) -> dict:
    state = {
        "pr_number": 1,
        "repo": "acme/orders-api",
        "min_severity": "minor",
        "min_confidence": 0.0,
        "seen": set(),
        "source": "fixture",
        "post": False,
        "client": FixtureClient(),
    }
    state.update(overrides)
    return state


def test_estado_percorre_os_cinco_nos_e_filtro_reduz_a_lista():
    fixed_result = ReviewResult(
        summary="resumo do review",
        findings=[
            Finding(
                path="app/db.py",
                line_start=17,
                line_end=17,
                category="seguranca",
                severity="critical",
                confidence=0.95,
                evidence="query = f\"SELECT * FROM orders WHERE customer = '{customer_name}'\"",
                rationale="SQL montado por f-string",
                suggested_fix="cur = conn.execute('SELECT * FROM orders WHERE customer = ?', (customer_name,))",
            ),
            Finding(
                path="app/routes.py",
                line_start=20,
                line_end=20,
                category="teste",
                severity="minor",
                confidence=0.6,
                evidence="return jsonify(search_orders(name))",
                rationale="endpoint novo sem teste",
                suggested_fix="adicionar teste",
            ),
        ],
    )
    graph = build_graph(review_fn=make_fake_review_node(fixed_result))
    final_state = graph.invoke(base_state(min_confidence=0.7))

    assert final_state["context_bundle"]
    assert final_state["raw_count"] == 2
    # so o achado critical passa do limiar de confianca 0.7
    assert len(final_state["findings"]) == 1
    assert final_state["findings"][0].category == "seguranca"
    assert final_state["comments_count"] == 1


def test_findings_vazio_percorre_o_grafo_sem_erro():
    empty_result = ReviewResult(summary="nada a apontar", findings=[])
    graph = build_graph(review_fn=make_fake_review_node(empty_result))
    final_state = graph.invoke(base_state())

    assert final_state["raw_count"] == 0
    assert final_state["findings"] == []
    assert final_state["comments_count"] == 0
