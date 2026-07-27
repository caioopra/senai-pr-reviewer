"""Gerador correto de testes: escreve o teste a partir do "then" de um
cenario ja aprovado, tratando-o como contrato inegociavel. So olha o codigo
da implementacao para saber assinatura, imports e como montar o estado
inicial (nunca para saber o valor esperado)."""

from pathlib import Path

from pr_reviewer import config
from pr_reviewer.testgen.from_code import strip_markdown_fence
from pr_reviewer.testgen.prompts import FROM_CRITERIA_SYSTEM_PROMPT
from pr_reviewer.testgen.schema import Scenario

_writer = None


def _get_writer():
    # criacao adiada: --recorded e os testes nunca precisam de GEMINI_API_KEY
    global _writer
    if _writer is None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        config.require_gemini_key()
        _writer = ChatGoogleGenerativeAI(model="gemini-2.5-flash", temperature=0)
    return _writer


def _formata_cenario(scenario: Scenario) -> str:
    def bloco(nome: str, passos: list[str]) -> str:
        return f"{nome}:\n" + "\n".join(f"  - {p}" for p in passos)

    return "\n\n".join([
        f"Cenario {scenario.id}: {scenario.titulo}",
        bloco("given", scenario.given),
        bloco("when", scenario.when),
        bloco("then", scenario.then),
        f"observabilidade: {scenario.observabilidade}",
    ])


def generate_from_criteria(scenario: Scenario, reference_paths: list[Path]) -> str:
    referencia = "\n\n".join(f"# {p.name}\n{p.read_text()}" for p in reference_paths)
    writer = _get_writer()
    resposta = writer.invoke([
        ("system", FROM_CRITERIA_SYSTEM_PROMPT),
        ("human", f"{_formata_cenario(scenario)}\n\nCodigo de referencia:\n\n{referencia}"),
    ])
    return strip_markdown_fence(resposta.content)


def load_recorded(scenario_id: str) -> str:
    path = config.FIXTURES_DIR / "recorded" / f"from_criteria_{scenario_id}.py"
    return path.read_text()


def save_suite(scenario_id: str, codigo_teste: str) -> Path:
    out_dir = config.PROJECT_ROOT / "out" / "suites" / "from_criteria"
    out_dir.mkdir(parents=True, exist_ok=True)
    destino = out_dir / f"test_{scenario_id.lower().replace('-', '_')}.py"
    destino.write_text(codigo_teste)
    return destino
