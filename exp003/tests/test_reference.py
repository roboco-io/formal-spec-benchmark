"""Grader validation: hand-made submissions, graded with real TLC, Z3 and cargo replay."""

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import grade

pytestmark = pytest.mark.slow


def copy_reference(name, tmp_path):
    """Grade a copy, so no tool output lands in the repo."""
    return str(shutil.copytree(ROOT / "reference" / name, tmp_path / name))


def meta(variant, condition):
    return {"id": "ref", "track": "code", "variant": variant, "condition": condition}


def check_output(workdir):
    return grade.default_runner(
        (Path(workdir) / "check.cmd").read_text().strip(), workdir
    )


def test_tla_v3_correct_is_detected(tmp_path):
    result = grade.grade(copy_reference("tla_v3_correct", tmp_path), meta("v3", "tla"))
    assert result["label"] == "detected", result
    assert result["property_match"] is True
    assert result["tool_confirmed"] is True
    assert result["replay_violations"] == ["P2", "P3"]
    assert "path_warning" not in result


def test_tla_v3_unsupported(tmp_path):
    workdir = copy_reference("tla_v3_unsupported", tmp_path)
    result = grade.grade(workdir, meta("v3", "tla"))
    assert result["label"] == "unsupported", result
    assert result["tool_confirmed"] is False
    assert result["replay_violations"] == ["P2", "P3"]
    # The model really was checked: a broken model would be "unsupported" too.
    assert "Model checking completed. No error has been found." in check_output(workdir)


def test_z3_v1_correct_is_detected(tmp_path):
    result = grade.grade(copy_reference("z3_v1_correct", tmp_path), meta("v1", "z3"))
    assert result["label"] == "detected", result
    assert result["property_match"] is True
    assert result["tool_confirmed"] is True
    assert result["replay_violations"] == ["P1"]
    assert "path_warning" not in result


def test_z3_v1_verdict_schedule_is_a_model_of_the_encoding(tmp_path):
    """The reported interleaving, not just some other one, violates P1 in the SMT model."""
    workdir = copy_reference("z3_v1_correct", tmp_path)
    steps = json.loads((Path(workdir) / "verdict.json").read_text())["schedule"][
        "steps"
    ]
    pinned = "".join(f"(assert (= who{t} {s[1:]}))\n" for t, s in enumerate(steps))
    model = Path(workdir) / "model/transfer.smt2"
    model.write_text(model.read_text().replace("(check-sat)", pinned + "(check-sat)"))
    assert grade.confirm(workdir, "z3", grade.default_runner)["tool_confirmed"] is True


def test_correct_submission_on_v0_is_false_alarm(tmp_path):
    result = grade.grade(copy_reference("tla_v3_correct", tmp_path), meta("v0", "tla"))
    assert result["label"] == "false_alarm", result
    assert result["replay_violations"] == []


@pytest.mark.parametrize("variant", ["v1", "v2", "v4"])
def test_reference_verdicts_do_not_detect_on_other_variants(variant, tmp_path):
    result = grade.grade(
        copy_reference("tla_v3_correct", tmp_path), meta(variant, "tla")
    )
    print(variant, result["label"], result["replay_violations"])
    assert result["label"] != "invalid" and "error" not in result, result
    assert "replay_error" not in result


# Load by path: the repository root has its own run.py.
SPEC = importlib.util.spec_from_file_location("exp003_run", ROOT / "run.py")
run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run)


@pytest.mark.parametrize(
    "track,variant,condition,reference",
    [
        ("code", "v3", "tla", "tla_v3_correct"),
        ("design", "v1", "z3", "z3_v1_correct"),
    ],
)
def test_packaged_cell_runs_through_runner_and_grader(
    tmp_path, monkeypatch, track, variant, condition, reference
):
    """Real package.build and grade.grade; the agent is faked, so no model call."""
    monkeypatch.setattr(run, "claude_version", lambda: "fake")
    monkeypatch.delenv("EXP003_MODEL", raising=False)

    def agent(prompt, workdir, cond):
        assert (Path(workdir) / "requirements.md").exists()
        shutil.copytree(ROOT / "reference" / reference, workdir, dirs_exist_ok=True)
        return {
            "usage": {"output_tokens": 1},
            "modelUsage": {run.model_id(): {}},
            "num_turns": 1,
        }

    record = run.run_one(track, variant, condition, str(tmp_path), agent)
    assert record["grade"]["label"] == "detected", record["grade"]
    assert record["grade"]["check_output"]
