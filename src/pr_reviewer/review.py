"""No de review: manda o pacote de contexto para o modelo e exige saida
estruturada no formato de ReviewResult."""

from langchain_google_genai import ChatGoogleGenerativeAI

from pr_reviewer import config
from pr_reviewer.prompts import REVIEWER_SYSTEM_PROMPT
from pr_reviewer.schema import ReviewResult, ReviewState

_reviewer = None


def _get_reviewer():
    # criacao adiada para nao exigir GEMINI_API_KEY so por importar o modulo
    # (os testes do grafo, por exemplo, trocam este no por um fake)
    global _reviewer
    if _reviewer is None:
        config.require_gemini_key()
        llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash-lite", temperature=0)
        _reviewer = llm.with_structured_output(ReviewResult, method="json_schema")
    return _reviewer


def review_node(state: ReviewState) -> dict:
    reviewer = _get_reviewer()
    result = reviewer.invoke([
        ("system", REVIEWER_SYSTEM_PROMPT),
        ("human", state["context_bundle"]),
    ])
    return {"summary": result.summary, "findings": result.findings}
