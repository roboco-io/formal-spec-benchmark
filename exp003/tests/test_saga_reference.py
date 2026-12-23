"""Saga grader validation: a hand-made submission, graded with real TLC and cargo replay."""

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

REFERENCE = ROOT / "reference" / "saga_tla_s3_correct"
TRUTH = json.loads((ROOT / "cases" / "saga" / "truth.json").read_text())

# Load by path: the repository root has its own run.py.
SPEC = importlib.util.spec_from_file_location("exp003_run", ROOT / "run.py")
run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run)


def meta(variant, condition="tla", track="code"):
    return {
        "id": "ref",
        "case": "saga",
        "track": track,
        "variant": variant,
        "condition": condition,
    }


def grade_reference(variant, tmp_path):
    """Grade a copy, so no tool output lands in the repo."""
    workdir = str(shutil.copytree(REFERENCE, tmp_path / "work"))
    return grade.grade(workdir, meta(variant))


def test_saga_tla_s3_correct_is_detected(tmp_path):
    result = grade_reference("s3", tmp_path)
    assert result["label"] == "detected", result
    assert result["property_match"] is True
    assert result["tool_confirmed"] is True
    assert result["replay_violations"] == ["S1", "S2"]
    assert result["skipped_steps"] == 0
    assert "path_warning" not in result


@pytest.mark.parametrize("variant", ["c0", "c1"])
def test_same_verdict_on_c0_and_c1_is_false_alarm(variant, tmp_path):
    result = grade_reference(variant, tmp_path)
    assert result["label"] == "false_alarm", result
    assert result["replay_violations"] == []


def test_same_verdict_on_s1_is_not_detected(tmp_path):
    result = grade_reference("s1", tmp_path)
    assert result["label"] == "wrong_cause", result
    assert result["replay_violations"] == []
    assert "replay_error" not in result


@pytest.mark.parametrize("variant", sorted(TRUTH))
def test_truth_witnesses_replay_through_grader(variant, tmp_path):
    truth = TRUTH[variant]
    if truth["correct"]:
        verdict, label = {"verdict": "no_violation"}, "correct_clean"
    else:
        verdict = {
            "verdict": "violation",
            "property": truth["witness_properties"][0],
            "schedule": truth["witness"],
        }
        label = "detected"
    (tmp_path / "verdict.json").write_text(json.dumps(verdict))
    result = grade.grade(str(tmp_path), meta(variant, "read"))
    assert result["label"] == label, result
    assert result["replay_violations"] == truth["witness_properties"]


@pytest.mark.parametrize("track", ["code", "design"])
def test_end_to_end_saga_cell_with_fake_agent(track, tmp_path, monkeypatch):
    """Real package.build and grade.grade; the agent is faked, so no model call."""
    monkeypatch.setattr(run, "claude_version", lambda: "fake")
    monkeypatch.delenv("EXP003_MODEL", raising=False)

    def agent(prompt, workdir, cond):
        assert (Path(workdir) / "requirements.md").exists()
        shutil.copytree(REFERENCE, workdir, dirs_exist_ok=True)
        return {
            "usage": {"output_tokens": 1},
            "modelUsage": {run.model_id(): {}},
            "num_turns": 1,
        }

    record = run.run_one(track, "s3", "tla", str(tmp_path), agent, case="saga")
    assert record["case"] == "saga"
    assert record["grade"]["label"] == "detected", record["grade"]
    assert record["grade"]["check_output"]
