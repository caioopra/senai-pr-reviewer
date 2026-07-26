"""Configuracao central: variaveis de ambiente, caminhos e fonte de dados."""

import sys
from pathlib import Path

from dotenv import load_dotenv
import os

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES_DIR = PROJECT_ROOT / "fixtures"
STATE_FILE = PROJECT_ROOT / ".pr_reviewer_state.json"

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN")
GITHUB_REPO = os.environ.get("GITHUB_REPO")


def resolve_source(explicit: str | None = None) -> str:
    """Decide fixture ou github: explicito > variaveis de ambiente > fixture."""
    if explicit:
        return explicit
    if GITHUB_TOKEN and GITHUB_REPO:
        return "github"
    return "fixture"


def require_gemini_key() -> str:
    """Falha cedo e com mensagem util quando a chave do Gemini nao existe."""
    if not GEMINI_API_KEY:
        print(
            "Faltou GEMINI_API_KEY.\n"
            "Pegue uma chave gratuita em https://aistudio.google.com/apikey\n"
            "e coloque em .env (copie .env.example para .env e preencha).",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return GEMINI_API_KEY
