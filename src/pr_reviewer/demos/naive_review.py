"""Demo 1: o review ingenuo.

Este modulo existe como CONTRAEXEMPLO. Ele manda a diff crua para o modelo,
sem anotar linha, sem convencoes do time, sem orcamento e sem saida
estruturada. E a linha de base ruim da aula - nao use como referencia para
os outros modulos do projeto.

    uv run python -m pr_reviewer.demos.naive_review --pr 1
"""

import argparse

from langchain_google_genai import ChatGoogleGenerativeAI

from pr_reviewer import config
from pr_reviewer.github import get_client

GENERIC_PROMPT = "Voce e um revisor de codigo experiente. Revise o codigo abaixo e aponte problemas."


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--source", choices=["fixture", "github"], default=None)
    parser.add_argument("--repo", default=None)
    args = parser.parse_args()

    config.require_gemini_key()
    source = config.resolve_source(args.source)
    client = get_client(source, args.repo)

    pull = client.get_pull(args.pr)
    files = client.get_files(args.pr)
    raw_diff = "\n".join(f.get("patch", "") for f in files)

    llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash")
    resposta = llm.invoke(f"{GENERIC_PROMPT}\n\n{raw_diff}")
    print(resposta.content)

    print("\nAnote quantos comentarios sairam e quantos voce aplicaria de fato. Vamos comparar na Demo 3.")


if __name__ == "__main__":
    main()
