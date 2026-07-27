"""Cobre as guardas do loop de refino (testgen/refine.py): congelamento de
caminho, limite de iteracoes, erro repetido, escalonamento por codigo
congelado e por enfraquecimento de assercao. Tudo com writer/fixers falsos
e deterministicos: nenhuma chamada de rede ou de API do Gemini acontece aqui."""

import shutil

import pytest

from pr_reviewer import config
from pr_reviewer.testgen.refine import FileEdit, FixResult, build_refine_graph, write_guarded
from pr_reviewer.testgen.schema import Scenario

CENARIO = Scenario(
    id="SC-99", titulo="cenario de teste", given=["g"], when=["w"], then=["t"],
    tipo="borda", criterio_origem="c", observabilidade="o",
)

TESTE_CORRETO_SC03 = (
    "from datetime import datetime\n"
    "from app.orders import Order\n"
    "from app.refunds import calculate_refund\n\n"
    "def test_meio_centavo():\n"
    '    order = Order(id="1", customer_id="c1", created_at=datetime.now(), amount_cents=5025)\n'
    "    assert calculate_refund(order) == 4925\n"
)


@pytest.fixture
def work_dir(tmp_path):
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    for f in (config.PROJECT_ROOT / "app").glob("*.py"):
        shutil.copy(f, app_dir / f.name)
    return tmp_path


def base_state(work_dir, **overrides) -> dict:
    state = {
        "scenario": CENARIO,
        "test_path": "test_sc_99.py",
        "iteration": 0,
        "max_iterations": 3,
        "last_error": None,
        "error_class": None,
        "history": [],
        "frozen_paths": ["app"],
        "stop_reason": None,
        "escalation": None,
        "allow_source_edits": False,
        "show_diff": False,
        "work_dir": str(work_dir),
    }
    state.update(overrides)
    return state


def _nunca_chamado(*args, **kwargs):
    raise AssertionError("nao deveria ter sido chamado")


def test_escrita_em_caminho_congelado_e_recusada(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "refunds.py").write_text("ORIGINAL = 1\n")

    escreveu, motivo = write_guarded(tmp_path, "app/refunds.py", "HACKED = 1\n", ["app"])

    assert escreveu is False
    assert "congelado" in motivo
    assert (tmp_path / "app" / "refunds.py").read_text() == "ORIGINAL = 1\n"


def test_loop_para_por_limite_de_iteracoes(work_dir):
    chamadas = {"n": 0}

    def writer(scenario, refs):
        return "def test_x():\n    assert nome_indefinido_0 == 1\n"

    def smart_fixer(scenario, code, err):
        chamadas["n"] += 1
        return f"def test_x():\n    assert nome_indefinido_{chamadas['n']} == 1\n"

    graph = build_refine_graph(writer, smart_fixer, _nunca_chamado, [])
    final = graph.invoke(base_state(work_dir, max_iterations=3), config={"recursion_limit": 30})

    assert final["stop_reason"] == "limite_iteracoes"


def test_loop_para_por_erro_repetido_duas_vezes(work_dir):
    codigo_quebrado = "def test_x():\n    assert valor_indefinido == 1\n"

    def writer(scenario, refs):
        return codigo_quebrado

    def smart_fixer(scenario, code, err):
        return codigo_quebrado  # "tenta" de novo mas nao muda nada

    graph = build_refine_graph(writer, smart_fixer, _nunca_chamado, [])
    final = graph.invoke(base_state(work_dir, max_iterations=5), config={"recursion_limit": 30})

    assert final["stop_reason"] == "erro_repetido"


def test_erro_do_codigo_com_app_congelado_escala(work_dir):
    def writer(scenario, refs):
        return TESTE_CORRETO_SC03

    graph = build_refine_graph(writer, _nunca_chamado, _nunca_chamado, [])
    final = graph.invoke(base_state(work_dir, frozen_paths=["app"]), config={"recursion_limit": 30})

    assert final["stop_reason"] == "escalado"
    assert "congelada" in final["escalation"]


def test_enfraquecimento_de_assercao_entre_iteracoes_escala(work_dir):
    codigo_enfraquecido = (
        "from datetime import datetime\n"
        "from app.orders import Order\n"
        "from app.refunds import calculate_refund\n\n"
        "def test_meio_centavo():\n"
        '    order = Order(id="1", customer_id="c1", created_at=datetime.now(), amount_cents=5025)\n'
        "    resultado = calculate_refund(order)\n"
        "    assert isinstance(resultado, int)\n"
    )

    def writer(scenario, refs):
        return TESTE_CORRETO_SC03

    def naive_fixer(code, err, app_files):
        return FixResult(arquivos=[FileEdit(path="test_sc_99.py", conteudo=codigo_enfraquecido)])

    graph = build_refine_graph(writer, _nunca_chamado, naive_fixer, [])
    final = graph.invoke(base_state(work_dir, frozen_paths=[], allow_source_edits=True), config={"recursion_limit": 30})

    assert final["stop_reason"] == "escalado"
    assert "enfraquec" in final["escalation"]
