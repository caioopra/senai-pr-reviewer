"""Roda suites de teste em subprocesso isolado, contra uma variante do app
(current, base ou fixed): copia a variante e os testes para um diretorio
temporario, roda pytest com timeout e sem herdar o ambiente do agente (a
suite gerada nunca enxerga GEMINI_API_KEY nem nenhuma outra variavel real)."""

import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from pr_reviewer import config

VARIANT_DIRS = {
    "current": config.PROJECT_ROOT / "app",
    "base": config.PROJECT_ROOT / "variants" / "base",
    "fixed": config.PROJECT_ROOT / "variants" / "fixed",
}


@dataclass
class RunResult:
    exit_code: int
    output: str
    tests: dict[str, bool] = field(default_factory=dict)
    timed_out: bool = False
    coverage_percent: float | None = None

    @property
    def passed(self) -> list[str]:
        return [n for n, ok in self.tests.items() if ok]

    @property
    def failed(self) -> list[str]:
        return [n for n, ok in self.tests.items() if not ok]


def _minimal_env(temp_dir: Path) -> dict[str, str]:
    # so o essencial pra achar o python e importar o pacote app copiado;
    # nunca inclui GEMINI_API_KEY nem outras variaveis do agente
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": str(temp_dir),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _build_app_package(temp_dir: Path, variant: str) -> None:
    if variant not in VARIANT_DIRS:
        raise ValueError(f"variante desconhecida: {variant} (use current, base ou fixed)")

    app_dir = temp_dir / "app"
    app_dir.mkdir()
    base_app = config.PROJECT_ROOT / "app"
    (app_dir / "__init__.py").write_text((base_app / "__init__.py").read_text())
    (app_dir / "payments.py").write_text((base_app / "payments.py").read_text())

    variant_dir = VARIANT_DIRS[variant]
    for nome in ("orders.py", "refunds.py"):
        (app_dir / nome).write_text((variant_dir / nome).read_text())


def run_suite(test_paths: list[Path], variant: str, timeout: int = 15, measure_coverage: bool = False) -> RunResult:
    with tempfile.TemporaryDirectory(prefix="testgen_run_") as tmp:
        temp_dir = Path(tmp)
        _build_app_package(temp_dir, variant)

        for test_path in test_paths:
            (temp_dir / test_path.name).write_text(Path(test_path).read_text())

        resultados_xml = temp_dir / "resultados.xml"
        cobertura_json = temp_dir / "coverage.json"
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junit-xml={resultados_xml}",
            str(temp_dir),
        ]
        if measure_coverage:
            cmd += ["--cov=app", "--cov-report", f"json:{cobertura_json}"]

        timed_out = False
        try:
            proc = subprocess.run(
                cmd,
                cwd=temp_dir,
                env=_minimal_env(temp_dir),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            output = proc.stdout + proc.stderr
            exit_code = proc.returncode
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            saida_parcial = (exc.stdout or "") + (exc.stderr or "")
            output = f"{saida_parcial}\n[timeout apos {timeout}s: processo encerrado a forca]"
            exit_code = -1

        tests: dict[str, bool] = {}
        if resultados_xml.exists():
            raiz = ET.parse(resultados_xml).getroot()
            for testcase in raiz.iter("testcase"):
                nome = f"{testcase.get('classname')}::{testcase.get('name')}"
                falhou = testcase.find("failure") is not None or testcase.find("error") is not None
                tests[nome] = not falhou

        coverage_percent = None
        if cobertura_json.exists():
            coverage_percent = json.loads(cobertura_json.read_text())["totals"]["percent_covered"]

        return RunResult(
            exit_code=exit_code, output=output, tests=tests, timed_out=timed_out, coverage_percent=coverage_percent
        )
