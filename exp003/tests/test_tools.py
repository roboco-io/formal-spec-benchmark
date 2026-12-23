import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tools

SMOKE = Path(__file__).resolve().parents[1] / "smoke"
# condition -> (smoke file, replacement that removes the violation, replacement that breaks the syntax)
CASES = {
    "tla": (
        "counter.tla",
        ("x < 3 /\\", "x < 2 /\\"),
        ("VARIABLE x", "VARIABLE VARIABLE ("),
    ),
    "p": (
        "counter.p",
        ("count < 3)", "count < 2)"),
        ("var count: int;", "var count: ;"),
    ),
    "alloy": (
        "counter.als",
        ("s.n < 3 implies", "s.n < 2 implies"),
        ("sig State", "sig sig ("),
    ),
    "quint": ("counter.qnt", ("x < 3,", "x < 2,"), ("var x: int", "var x: (")),
    "z3": ("counter.smt2", ("(< x2 3)", "(< x2 2)"), ("(check-sat)", "(check-sat")),
}


def run(condition, source, tmp_path, edit=None):
    """Copy the smoke model (and its sidecar files) to tmp_path and run it from another cwd."""
    work, cwd = tmp_path / "model", tmp_path / "elsewhere"
    work.mkdir()
    cwd.mkdir()
    for f in SMOKE.glob("counter.*"):
        shutil.copy(f, work / f.name)
    model = work / source
    if edit:
        text = model.read_text()
        assert edit[0] in text
        model.write_text(text.replace(edit[0], edit[1]))
    target = work if condition == "p" else model
    cmd = tools.COMMANDS[condition].format(file=shlex.quote(str(target)))
    p = subprocess.run(
        cmd,
        shell=True,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=280,
        check=False,
    )
    return p.stdout + p.stderr


@pytest.mark.parametrize("condition", CASES)
def test_smoke_violation_found_per_tool(condition, tmp_path):
    out = run(condition, CASES[condition][0], tmp_path)
    assert tools.found(condition, out) is True, out


@pytest.mark.parametrize("condition", CASES)
def test_found_false_on_tool_error(condition, tmp_path):
    source, _, broken = CASES[condition]
    out = run(condition, source, tmp_path, broken)
    assert tools.found(condition, out) is False, out


@pytest.mark.parametrize("condition", CASES)
def test_clean_model_is_not_found(condition, tmp_path):
    source, safe, _ = CASES[condition]
    out = run(condition, source, tmp_path, safe)
    assert tools.found(condition, out) is False, out


def test_z3_sat_inside_unsat_word():
    assert tools.found("z3", "unsat\n") is False
    assert tools.found("z3", "sat\n(\n)\n") is True
    assert tools.found("z3", '(error "line 1: unknown constant")\nsat\n') is False


def test_produces_examples():
    assert tools.found("tla", "Error: Invariant Safe is violated.") is True
    assert tools.found("quint", "[ok] No violation found") is False


def test_z3_get_model_after_unsat_keeps_later_sat():
    out = 'unsat\n(error "line 3 column 10: model is not available")\nsat\n'
    assert tools.found("z3", out) is True


def test_versions_cover_every_tool():
    v = tools.versions()
    assert set(v) == set(tools.COMMANDS) == set(CASES)
    assert all(v.values()), v


@pytest.mark.parametrize("last", ["unsat", "unknown", "timeout"])
def test_z3_last_result_decides(last):
    assert tools.found("z3", f"sat\n{last}\n") is False
    assert tools.found("z3", f"{last}\nsat\n") is True


@pytest.mark.parametrize("condition", CASES)
def test_base_command_invokes_its_checker(condition):
    assert (
        tools.invokes(condition, tools.COMMANDS[condition].format(file="model/m"))
        is True
    )
