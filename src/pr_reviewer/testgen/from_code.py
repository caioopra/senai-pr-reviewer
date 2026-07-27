"""Gerador ingenuo de testes: pede teste direto do codigo, sem cenario e sem
regra de negocio.

CONTRAEXEMPLO PEDAGOGICO: este modulo existe para mostrar o que da errado
quando se gera teste a partir do codigo em vez de a partir do criterio de
aceitacao (from_criteria.py). Nao e o padrao recomendado.
"""

from pathlib import Path

from pr_reviewer import config
from pr_reviewer.testgen.prompts import FROM_CODE_SYSTEM_PROMPT

_writer = None


def _get_writer():
    # criacao adiada: --recorded e os testes nunca precisam de GEMINI_API_KEY
    global _writer
    if _writer is None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        config.require_gemini_key()
        _writer = ChatGoogleGenerativeAI(model="gemini-2.5-flash", temperature=0)
    return _writer


def strip_markdown_fence(texto: str) -> str:
    """Tira o cercado de markdown (```python ... ```) se o modelo devolver um."""
    texto = texto.strip()
    if texto.startswith("```"):
        linhas = texto.splitlines()[1:]
        if linhas and linhas[-1].strip().startswith("```"):
            linhas = linhas[:-1]
        texto = "\n".join(linhas)
    return texto.strip() + "\n"


def generate_from_code(module_path: Path) -> str:
    """Le o modulo de implementacao e devolve o texto do teste gerado."""
    codigo = module_path.read_text()
    writer = _get_writer()
    resposta = writer.invoke([
        ("system", FROM_CODE_SYSTEM_PROMPT),
        ("human", f"Arquivo: {module_path.name}\n\n{codigo}"),
    ])
    return strip_markdown_fence(resposta.content)


def load_recorded(module_name: str) -> str:
    path = config.FIXTURES_DIR / "recorded" / f"from_code_{module_name}.py"
    return path.read_text()


def save_suite(module_name: str, codigo_teste: str) -> Path:
    out_dir = config.PROJECT_ROOT / "out" / "suites" / "from_code"
    out_dir.mkdir(parents=True, exist_ok=True)
    destino = out_dir / f"test_{module_name}.py"
    destino.write_text(codigo_teste)
    return destino
