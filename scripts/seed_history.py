"""Gera um repositorio git sintetico e deterministico em fixtures/history_repo/,
com ~300 commits ao longo de ~18 meses, varios autores e mensagens realistas.

Por que um repositorio sintetico: o historico do proprio pr-reviewer e curto
demais, de um autor so, feito no mesmo dia - um mapa de risco calculado sobre
ele seria inutil (ver README, secao Aula 3).

Padroes plantados de proposito (usados pelas Demos 1 e pela calibracao):
  A = app/pricing.py       ponto quente: muito churn, varios autores, varios
                            commits de correcao, complexidade media
  B = app/inventory.py     grande e complexo, mas quase sem churn e um autor
                            so - "grande" nao e o mesmo que "perigoso"
  C = app/notifications.py churn baixo, complexidade muito alta, cobertura
                            baixa - o arquivo que muda de posicao ao trocar
                            de arquivo de pesos ao vivo
  D = app/export.py        adicionado nos ultimos commits, sem passado -
                            caso frio
  E = app/config.py        muito churn, complexidade nula, nenhum bug - churn
                            sozinho engana

Rodar de novo APAGA fixtures/history_repo/ e recria do zero: e um artefato
100% gerado, nunca edite os arquivos dele a mao.

    uv run python scripts/seed_history.py
"""

import random
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

SEED = 42
PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPO_DIR = PROJECT_ROOT / "fixtures" / "history_repo"
REAL_APP_DIR = PROJECT_ROOT / "app"

# data fixa (nao datetime.now()): garante que rodar o seed em qualquer dia
# produz o mesmo repositorio, byte a byte (criterio de pronto #4)
END_DATE = datetime(2026, 1, 10, 17, 30, 0)
TOTAL_DIAS = 550  # ~18 meses
START_DATE = END_DATE - timedelta(days=TOTAL_DIAS)
TARGET_TOTAL_COMMITS = 300

AUTHORS = [
    ("Marina Souza", "marina.souza@acme.dev"),
    ("Diego Alves", "diego.alves@acme.dev"),
    ("Priya Nair", "priya.nair@acme.dev"),
    ("Thiago Lima", "thiago.lima@acme.dev"),
    ("Helena Cardoso", "helena.cardoso@acme.dev"),
    ("Rafael Costa", "rafael.costa@acme.dev"),
    ("Ana Beatriz", "ana.beatriz@acme.dev"),
]

FIX_VERBS = ["corrige", "resolve", "conserta"]
FEAT_VERBS = ["adiciona", "implementa", "inclui"]
REFACTOR_VERBS = ["refatora", "simplifica", "reorganiza"]
CHORE_VERBS = ["ajusta", "atualiza", "revisa"]
DOCS_VERBS = ["documenta", "descreve"]
TEST_VERBS = ["adiciona teste para", "cobre caso de"]

VERBS_POR_CATEGORIA = {
    "fix": FIX_VERBS,
    "feat": FEAT_VERBS,
    "refactor": REFACTOR_VERBS,
    "chore": CHORE_VERBS,
    "docs": DOCS_VERBS,
    "test": TEST_VERBS,
}


@dataclass
class FilePlan:
    path: str  # relativo a REPO_DIR
    role: str | None
    num_commits: int
    author_idx: list[int]
    fix_ratio: float
    window: tuple[int, int]  # offset em dias, (inicio, fim)
    topics: list[str]
    outras_categorias: list[str] = field(default_factory=lambda: ["feat", "chore", "refactor"])


FILE_PLANS = [
    FilePlan(
        path="app/pricing.py",
        role="A",
        num_commits=42,
        author_idx=[0, 1, 2, 3, 4],
        fix_ratio=0.35,
        window=(0, TOTAL_DIAS),
        topics=["calculo de desconto", "arredondamento de imposto", "cupom expirado", "desconto maximo", "preco com imposto"],
    ),
    FilePlan(
        path="app/inventory.py",
        role="B",
        num_commits=6,
        author_idx=[5],
        fix_ratio=0.0,
        window=(0, 90),
        topics=["reserva por prioridade", "transferencia entre depositos", "expiracao de reserva", "baixa de estoque"],
    ),
    FilePlan(
        path="app/notifications.py",
        role="C",
        num_commits=9,
        author_idx=[2, 4],
        fix_ratio=0.0,
        window=(0, TOTAL_DIAS),
        topics=["escolha de canal", "template de mensagem", "retentativa de envio", "opt-out de canal"],
    ),
    FilePlan(
        path="app/export.py",
        role="D",
        num_commits=2,
        author_idx=[6],
        fix_ratio=0.0,
        window=(TOTAL_DIAS - 12, TOTAL_DIAS),
        topics=["exportacao em csv", "nome do cliente na exportacao"],
    ),
    FilePlan(
        path="app/config.py",
        role="E",
        num_commits=34,
        author_idx=[0, 3, 5, 6],
        fix_ratio=0.0,
        window=(0, TOTAL_DIAS),
        topics=["janela de cancelamento", "canais de notificacao", "feature flag de exportacao", "taxa de estorno padrao", "limite de tentativas"],
        outras_categorias=["chore", "feat"],
    ),
    FilePlan(
        path="app/orders.py",
        role=None,
        num_commits=20,
        author_idx=[0, 1, 6],
        fix_ratio=0.25,
        window=(0, TOTAL_DIAS),
        topics=["cancelamento de pedido", "status do pedido", "janela de 24 horas"],
    ),
    FilePlan(
        path="app/refunds.py",
        role=None,
        num_commits=16,
        author_idx=[1, 2],
        fix_ratio=0.3,
        window=(0, TOTAL_DIAS),
        topics=["calculo de estorno", "taxa de processamento", "integracao com provedor"],
    ),
    FilePlan(
        path="app/payments.py",
        role=None,
        num_commits=9,
        author_idx=[3],
        fix_ratio=0.1,
        window=(0, TOTAL_DIAS),
        topics=["contrato do provedor de pagamento", "erro de comunicacao"],
    ),
]

# commits que tocam dois arquivos juntos, para o sinal de acoplamento
COUPLING_PLANS = [
    (("app/config.py", "app/pricing.py"), 5, "chore", ["config e desconto"]),
    (("app/config.py", "app/notifications.py"), 4, "chore", ["config e canal de envio"]),
    (("app/config.py", "app/orders.py"), 3, "chore", ["config e janela de cancelamento"]),
    (("app/pricing.py", "app/orders.py"), 4, "feat", ["preco no fluxo de pedido"]),
    (("app/refunds.py", "app/payments.py"), 3, "feat", ["estorno no provedor de pagamento"]),
    (("app/notifications.py", "app/orders.py"), 2, "refactor", ["aviso de status do pedido"]),
]

FILLER_FILES = [
    ("README.md", "docs", "documentacao do projeto"),
    ("CHANGELOG.md", "chore", "changelog de release"),
    ("pyproject.toml", "chore", "dependencias"),
    (".github/workflows/ci.yml", "chore", "pipeline de ci"),
    ("docs/adr/0001-warehouses.md", "docs", "decisao de arquitetura de depositos"),
]

# cobertura sintetica: le como se fosse um relatorio real do pytest-cov.
# export.py fica de fora de proposito (arquivo novo, ainda sem relatorio).
COVERAGE = {
    "app/pricing.py": 74.0,
    "app/inventory.py": 88.0,
    "app/notifications.py": 31.0,
    "app/config.py": 95.0,
    "app/orders.py": 68.0,
    "app/refunds.py": 71.0,
    "app/payments.py": 40.0,
}

MARKER_PREFIX = "# hist:"
_marker_counter = 0


def touch(path: Path, note: str, initial: str | None = None) -> None:
    """Aplica uma edicao pequena e real (nao um commit vazio): remove a
    marca da edicao anterior e acrescenta uma nova, gerando linhas
    alteradas de verdade a cada commit sem arriscar quebrar sintaxe. O
    contador garante que a marca muda sempre, mesmo quando duas mensagens
    sorteadas em sequencia para o mesmo arquivo saem identicas."""
    global _marker_counter
    _marker_counter += 1

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(initial if initial is not None else f"# {path.name}\n")

    linhas = [l for l in path.read_text().splitlines() if not l.startswith(MARKER_PREFIX)]
    linhas.append(f"{MARKER_PREFIX} [{_marker_counter}] {note}")
    path.write_text("\n".join(linhas) + "\n")


def message_for(category: str, topic: str) -> str:
    verbo = rng.choice(VERBS_POR_CATEGORIA[category])
    return f"{category}: {verbo} {topic}"


def run_git(*args: str, env: dict[str, str] | None = None) -> None:
    subprocess.run(["git", "-C", str(REPO_DIR), *args], check=True, capture_output=True, env=env, text=True)


def commit(files: list[Path], when: datetime, author_idx: int, message: str) -> None:
    nome, email = AUTHORS[author_idx]
    iso = when.strftime("%Y-%m-%dT%H:%M:%S")
    env = {
        "GIT_AUTHOR_NAME": nome,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_AUTHOR_DATE": iso,
        "GIT_COMMITTER_NAME": nome,
        "GIT_COMMITTER_EMAIL": email,
        "GIT_COMMITTER_DATE": iso,
        "PATH": __import__("os").environ.get("PATH", "/usr/bin:/bin"),
        "HOME": __import__("os").environ.get("HOME", "/tmp"),
    }
    run_git("add", *(str(f.relative_to(REPO_DIR)) for f in files), env=env)
    run_git("commit", "-q", "-m", message, env=env)


def build_events() -> list[dict]:
    """Monta todos os eventos (dia, arquivos, categoria, autor, mensagem) e
    devolve ordenados por dia. O calendario e sorteado com uma semente fixa,
    entao rodar duas vezes produz exatamente o mesmo repositorio."""
    eventos = []

    for plano in FILE_PLANS:
        inicio, fim = plano.window
        dias = sorted(rng.sample(range(inicio, fim + 1), k=min(plano.num_commits, fim - inicio + 1)))
        while len(dias) < plano.num_commits:
            dias.append(rng.randint(inicio, fim))
        dias.sort()
        for dia in dias:
            e_fix = rng.random() < plano.fix_ratio
            categoria = "fix" if e_fix else rng.choice(plano.outras_categorias)
            topico = rng.choice(plano.topics)
            eventos.append(
                {
                    "dia": dia,
                    "arquivos": [plano.path],
                    "categoria": categoria,
                    "autor": rng.choice(plano.author_idx),
                    "mensagem": message_for(categoria, topico),
                }
            )

    for arquivos, quantidade, categoria, topicos in COUPLING_PLANS:
        for _ in range(quantidade):
            dia = rng.randint(0, TOTAL_DIAS)
            topico = rng.choice(topicos)
            eventos.append(
                {
                    "dia": dia,
                    "arquivos": list(arquivos),
                    "categoria": categoria,
                    "autor": rng.randrange(len(AUTHORS)),
                    "mensagem": message_for(categoria, topico),
                }
            )

    restante = max(0, TARGET_TOTAL_COMMITS - 1 - len(eventos))  # -1 pelo commit inicial
    for _ in range(restante):
        arquivo, categoria, topico = rng.choice(FILLER_FILES)
        dia = rng.randint(0, TOTAL_DIAS)
        eventos.append(
            {
                "dia": dia,
                "arquivos": [arquivo],
                "categoria": categoria,
                "autor": rng.randrange(len(AUTHORS)),
                "mensagem": message_for(categoria, topico),
            }
        )

    eventos.sort(key=lambda e: e["dia"])
    return eventos


def seed_initial_commit() -> None:
    """Um commit inicial com sete dos oito modulos (tudo menos export.py,
    que so aparece perto do fim - e o arquivo novo sem historico)."""
    app_dir = REPO_DIR / "app"
    app_dir.mkdir(parents=True)
    (app_dir / "__init__.py").write_text((REAL_APP_DIR / "__init__.py").read_text())
    for nome in ("orders.py", "refunds.py", "payments.py", "pricing.py", "inventory.py", "notifications.py", "config.py"):
        (app_dir / nome).write_text((REAL_APP_DIR / nome).read_text())

    (REPO_DIR / ".gitignore").write_text("__pycache__/\n*.pyc\n")

    arquivos = [app_dir / "__init__.py"] + [app_dir / n for n in (
        "orders.py", "refunds.py", "payments.py", "pricing.py", "inventory.py", "notifications.py", "config.py"
    )] + [REPO_DIR / ".gitignore"]
    commit(arquivos, START_DATE, author_idx=0, message="feat: inicia o acme/orders-api")


def seed_coverage_report() -> None:
    import json

    dados = {"files": {caminho: {"summary": {"percent_covered": pct}} for caminho, pct in COVERAGE.items()}}
    path = REPO_DIR / "coverage.json"
    path.write_text(json.dumps(dados, indent=2, ensure_ascii=False))
    when = END_DATE - timedelta(days=1)
    commit([path], when, author_idx=0, message="chore: adiciona relatorio de cobertura")


def main() -> None:
    global rng
    rng = random.Random(SEED)

    if REPO_DIR.exists():
        shutil.rmtree(REPO_DIR)
    REPO_DIR.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(REPO_DIR)], check=True, capture_output=True)
    # repositorio 100% sintetico e descartavel (nao e o historico real do
    # projeto): desliga assinatura de commit so aqui, localmente, pra rodar
    # sem depender de uma chave gpg configurada na maquina de quem gera
    run_git("config", "commit.gpgsign", "false")
    run_git("config", "user.name", "seed_history")
    run_git("config", "user.email", "seed_history@acme.dev")

    seed_initial_commit()

    eventos = build_events()
    contagem: dict[str, int] = {}
    for evento in eventos:
        when = START_DATE + timedelta(days=evento["dia"], hours=rng.randint(8, 19), minutes=rng.randint(0, 59))
        arquivos = []
        for rel in evento["arquivos"]:
            caminho = REPO_DIR / rel
            touch(caminho, evento["mensagem"])
            arquivos.append(caminho)
            contagem[rel] = contagem.get(rel, 0) + 1
        commit(arquivos, when, evento["autor"], evento["mensagem"])

    seed_coverage_report()

    total = int(subprocess.run(
        ["git", "-C", str(REPO_DIR), "rev-list", "--count", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip())

    print(f"repositorio sintetico gerado em {REPO_DIR}")
    print(f"total de commits: {total}")
    print(f"periodo: {START_DATE.date()} a {END_DATE.date()}")
    print("commits por arquivo (sem contar o commit inicial nem os de acoplamento):")
    for plano in FILE_PLANS:
        print(f"  {plano.role or '-'}  {plano.path:<28} {contagem.get(plano.path, 0):>3} commits")


if __name__ == "__main__":
    main()
