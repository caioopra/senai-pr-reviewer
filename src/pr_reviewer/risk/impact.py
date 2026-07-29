"""Classificacao de impacto de negocio: a UNICA parte do bloco 1 com LLM -
o modelo classifica e explica, nunca produz numero de escore (o escore e
sempre deterministico, ver risk/score.py).

Recebe o codigo do arquivo, o README, os ADRs (quando existirem) e os
incidentes historicos relacionados, e devolve classe de impacto, uma
justificativa curta e os sinais de impacto que sustentam a classificacao."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from pr_reviewer import config

IMPACT_SYSTEM_PROMPT = """Voce classifica o IMPACTO DE NEGOCIO de um arquivo de codigo, nunca um
escore numerico (isso e sempre calculado de forma deterministica, fora do
seu alcance). Analise o codigo, o README do projeto, os ADRs (se houver) e
os incidentes historicos relacionados, e devolva:

- classe_de_impacto: critico, alto, medio ou baixo - o quanto uma falha
  neste arquivo afeta o negocio, nao o quao provavel e a falha
- justificativa: curta, citando o que no material (codigo, readme, adr ou
  incidente) sustenta a classificacao
- sinais_de_impacto: escolha entre os que se aplicam:
    criticidade_de_fluxo: o arquivo fica no caminho principal do negocio
      (ex: pagamento, pedido), nao num fluxo auxiliar
    dado_sensivel: manipula dado financeiro, pessoal ou de saude
    raio_de_alcance: uma falha aqui afeta muitos clientes ou pedidos de uma vez
    reversibilidade: e dificil ou impossivel desfazer o efeito de um bug aqui
    obrigacao_externa: existe obrigacao contratual, legal ou regulatoria
      envolvida (ex: prazo de estorno, LGPD)

Nao invente incidente ou trecho de codigo que nao esteja no material
fornecido. Sem material suficiente para uma dimensao, nao cite essa
dimensao na justificativa."""


class ImpactAssessment(BaseModel):
    classe_de_impacto: Literal["critico", "alto", "medio", "baixo"]
    justificativa: str
    sinais_de_impacto: list[
        Literal["criticidade_de_fluxo", "dado_sensivel", "raio_de_alcance", "reversibilidade", "obrigacao_externa"]
    ]


_classificador = None


def _get_classifier():
    # criacao adiada: importar risk/impact.py nao deve exigir GEMINI_API_KEY
    # (os testes do pipeline, por exemplo, trocam isso por um FakeLLM)
    global _classificador
    if _classificador is None:
        from langchain_google_genai import ChatGoogleGenerativeAI

        config.require_gemini_key()
        llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash-lite", temperature=0)
        _classificador = llm.with_structured_output(ImpactAssessment, method="json_schema")
    return _classificador


def _read_if_exists(path: Path) -> str:
    return path.read_text() if path.exists() else ""


def gather_material(repo: Path, file_path: str, incidents: list[dict]) -> str:
    """Monta o material que vai pro modelo: codigo do arquivo, README, ADRs
    (se existirem) e os incidentes que ja citaram esse arquivo."""
    codigo = (repo / file_path).read_text()
    readme = _read_if_exists(repo / "README.md")

    adr_dir = repo / "docs" / "adr"
    adrs = ""
    if adr_dir.exists():
        adrs = "\n\n".join(f"# {p.name}\n{p.read_text()}" for p in sorted(adr_dir.glob("*.md")))

    relacionados = [i for i in incidents if file_path in i.get("arquivos", [])]
    incidentes_texto = "\n".join(f"- {i['data']}: {i['descricao']}" for i in relacionados)
    if not incidentes_texto:
        incidentes_texto = "nenhum incidente registrado para este arquivo"

    partes = [f"Arquivo: {file_path}\n\n```python\n{codigo}\n```"]
    if readme:
        partes.append(f"README do projeto:\n\n{readme}")
    if adrs:
        partes.append(f"ADRs:\n\n{adrs}")
    partes.append(f"Incidentes historicos relacionados:\n\n{incidentes_texto}")
    return "\n\n---\n\n".join(partes)


def classify_impact(repo: Path, file_path: str, incidents: list[dict]) -> ImpactAssessment:
    material = gather_material(repo, file_path, incidents)
    classificador = _get_classifier()
    return classificador.invoke([("system", IMPACT_SYSTEM_PROMPT), ("human", material)])
