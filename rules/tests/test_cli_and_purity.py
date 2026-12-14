import ast
import json
from pathlib import Path

import pytest

import allowance_rules
from allowance_rules.cli import main

SRC = Path(allowance_rules.__file__).parent


def write(tmp: Path, name: str, data: object) -> Path:
    path = tmp / name
    path.write_text(json.dumps(data))
    return path


POLICY = {
    "monthly_cap_cents": 7000,
    "agents": [
        {
            "agent_id": "claude",
            "name": "Claude Code",
            "monthly_limit_cents": 5000,
            "per_resource_limit_cents": 2000,
            "ask_above_cents": 1000,
            "kinds": ["server", "database"],
        }
    ],
}


EXAMPLES = Path(__file__).parents[1] / "examples"


def test_explain_a_gpu_machine(capsys: pytest.CaptureFixture[str]) -> None:
    assert json.loads((EXAMPLES / "policy.json").read_text()) == POLICY
    assert main(["explain", str(EXAMPLES / "policy.json"), str(EXAMPLES / "gpu.json")]) == 0
    out = capsys.readouterr().out
    assert out.startswith(
        "DENY: gpu NC24ads_A100_v4 in swedencentral at €3,177.40 a month (€104.46 a day) for Claude Code (claude)"
    )
    assert "KIND_NOT_ALLOWED" in out and "room left: €50 a month" in out


def test_bad_files_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["explain", str(write(tmp_path, "p.json", {"x": 1})), str(tmp_path / "missing.json")]) == 2
    bad = dict(POLICY, monthly_cap_cents=-1)
    assert main(["explain", str(write(tmp_path, "p.json", bad)), str(tmp_path / "r.json")]) == 2
    assert main(["explain", str(write(tmp_path, "p.json", POLICY)), str(write(tmp_path, "r.json", {"now": "x"}))]) == 2
    assert "not valid" in capsys.readouterr().err


@pytest.mark.parametrize("module", sorted(p.name for p in SRC.glob("*.py") if p.name != "cli.py"))
def test_no_clock_no_network_no_disk(module: str) -> None:
    tree = ast.parse((SRC / module).read_text())
    imported = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
    imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"time", "socket", "urllib", "http", "os", "random", "pathlib", "io"}
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not calls & {"now", "today", "utcnow", "open"}
