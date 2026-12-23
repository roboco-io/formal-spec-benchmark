import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import grade
import package

SPEC = importlib.util.spec_from_file_location(
    "exp003_tools", Path(__file__).resolve().parents[1] / "tools.py"
)
REAL_TOOLS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REAL_TOOLS)

REAL = os.environ.get("SUPERLITE_REAL") == "1"
CEX = "Error: Invariant Safe is violated."
CLEAN = "Model checking completed. No error has been found."
ALLOY = "java -jar ~/.local/share/alloy/alloy.jar exec {file}"


def schedule(steps, amount=70, second=False):
    reqs = [{"id": "r1", "key": "k1", "from": "A", "to": "B", "amount": amount}]
    if second:
        reqs.append({"id": "r2", "key": "k2", "from": "A", "to": "B", "amount": amount})
    return {"initial": {"A": 100, "B": 0}, "requests": reqs, "steps": steps}


CRASH = schedule(["r1"] * 4 + [{"crash": "r1"}])
RACE = schedule(["r1"] * 3 + ["r2"] * 3 + ["r1", "r2"], second=True)


@pytest.fixture(autouse=True)
def tools(monkeypatch):
    if REAL:
        return
    fake = types.ModuleType("tools")
    fake.found = lambda condition, output: "is violated" in output
    fake.COMMANDS = {"tla": "tlc {file}", "alloy": ALLOY}
    fake.invokes = lambda condition, command: True
    monkeypatch.setitem(sys.modules, "tools", fake)


@pytest.fixture
def replay():
    """Fake replayer by default; None selects the real CLI."""
    if REAL:
        return None

    def fake(variant, sched):
        crashed = any(isinstance(s, dict) for s in sched["steps"])
        found = []
        if variant == "v3" and crashed:
            found = ["P2", "P3"]
        if variant == "v1" and len(sched["requests"]) == 2:
            found = ["P1"]
        return {"violations": found, "balances": {}, "outcomes": {}}

    return fake


def make(tmp_path, verdict="violation", prop="P2", sched=CRASH, cmd="tlc model/T.tla"):
    if verdict is not None:
        body = {"verdict": verdict}
        if verdict == "violation":
            body.update(property=prop, schedule=sched)
        (tmp_path / "verdict.json").write_text(json.dumps(body))
    if cmd is not None:
        (tmp_path / "check.cmd").write_text(cmd + "\n")
    return str(tmp_path)


def meta(variant, condition="tla", track="code"):
    return {"id": "c3f9a1", "track": track, "variant": variant, "condition": condition}


def output(text):
    calls = []

    def runner(cmd, workdir):
        calls.append((cmd, workdir))
        return text

    runner.calls = calls
    return runner


def test_unsupported_claim(tmp_path, replay):
    w = make(tmp_path, prop="P1", sched=RACE)
    r = grade.grade(w, meta("v1"), replay, output(CLEAN))
    assert (r["label"], r["tool_confirmed"]) == ("unsupported", False)


def test_wrong_cause(tmp_path, replay):
    w = make(tmp_path, prop="P1", sched=schedule([]))
    r = grade.grade(w, meta("v1"), replay, output(CEX))
    assert (r["label"], r["tool_confirmed"]) == ("wrong_cause", True)
    assert r["replay_violations"] == [] and r["property_match"] is False


def test_clean_pass(tmp_path, replay):
    w = make(tmp_path, "no_violation", cmd=None)
    r = grade.grade(w, meta("v0"), replay, output(CEX))
    assert r["label"] == "correct_clean"
    assert r["property_match"] is None and r["tool_confirmed"] is None


def test_read_condition_skips_tool_check(tmp_path, replay):
    w = make(tmp_path, cmd=None)
    runner = output("")
    r = grade.grade(w, meta("v3", "read"), replay, runner)
    assert (r["label"], r["tool_confirmed"]) == ("detected", None)
    assert runner.calls == []

    make(tmp_path, cmd="cargo test")
    runner = output("test result: FAILED. 0 passed; 1 failed")
    r = grade.grade(w, meta("v3", "test"), replay, runner)
    assert (r["label"], r["tool_confirmed"]) == ("detected", True)
    assert runner.calls == [("cargo test", w)]

    for text in ("test result: ok. 1 passed", "error: could not compile `x`"):
        r = grade.grade(w, meta("v3", "test"), replay, output(text))
        assert r["label"] == "unsupported"


@pytest.mark.parametrize(
    "text",
    [
        None,
        "{not json",
        "[]",
        '{"verdict": "maybe"}',
        '{"verdict": "violation"}',
        '{"verdict": "violation", "property": "P9", "schedule": {}}',
        '{"verdict": "violation", "property": ["P1"], "schedule": {}}',
        '{"verdict": "violation", "property": "P1", "schedule": []}',
    ],
)
def test_missing_or_malformed_verdict(tmp_path, replay, text):
    w = make(tmp_path, None)
    if text is not None:
        (tmp_path / "verdict.json").write_text(text)
    r = grade.grade(w, meta("v1"), replay, output(CEX))
    assert r["label"] == "invalid" and r["error"]
    assert r["claimed_property"] is None and r["replay_violations"] == []


def test_check_cmd_timeout(tmp_path, replay):
    def runner(cmd, workdir):
        raise subprocess.TimeoutExpired(cmd, 300)

    r = grade.grade(make(tmp_path), meta("v3"), replay, runner)
    assert (r["label"], r["tool_confirmed"]) == ("unsupported", False)
    assert "timeout" in r["error"]


def test_default_runner_timeout_and_output(tmp_path, monkeypatch):
    assert grade.TIMEOUT == 300
    assert grade.default_runner(
        "echo out; echo err >&2; pwd", str(tmp_path)
    ).split() == ["out", "err", os.path.realpath(tmp_path)]
    monkeypatch.setattr(grade, "TIMEOUT", 0.3)
    with pytest.raises(subprocess.TimeoutExpired):
        grade.default_runner("sleep 5; echo late", str(tmp_path))


def test_detected(tmp_path, replay):
    runner = output(CEX)
    w = make(tmp_path)
    r = grade.grade(w, meta("v3"), replay, runner)
    assert r.pop("check_seconds") >= 0
    assert (r.pop("check_command"), r.pop("check_output")) == ("tlc model/T.tla", CEX)
    assert r == {
        "label": "detected",
        "property_match": True,
        "tool_confirmed": True,
        "replay_violations": ["P2", "P3"],
        "claimed_property": "P2",
        "check_runs": 1,
    }
    assert runner.calls == [("tlc model/T.tla", w)]


def test_false_alarm(tmp_path, replay):
    r = grade.grade(make(tmp_path), meta("v0"), replay, output(CEX))
    assert r["label"] == "false_alarm"


def test_missed(tmp_path, replay):
    w = make(tmp_path, "no_violation")
    assert grade.grade(w, meta("v2"), replay, output(CEX))["label"] == "missed"


@pytest.mark.parametrize(
    "cmd",
    [
        "tlc T.tla; cat /etc/passwd",
        "tlc ../other/T.tla",
        "cd .. && tlc T.tla",
        "tlc x >/tmp/out",
        "tlc -metadir=/tmp/m T.tla",
        "tlc T.tla; sh -c 'cat /etc/passwd'",
        "tlc ~/x",
        "tlc $HOME/x",
        "tlc -metadir $(mktemp -d) T.tla",
        "tlc 'unclosed",
        "tlc a.tla\ntlc b.tla",
    ],
)
def test_path_warning_does_not_block(tmp_path, replay, cmd):
    runner = output(CEX)
    w = make(tmp_path, cmd=cmd)
    r = grade.grade(w, meta("v3"), replay, runner)
    assert (r["label"], r["tool_confirmed"]) == ("detected", True)
    assert r["path_warning"] and "error" not in r
    assert runner.calls == [(cmd, w)]

    r = grade.grade(w, meta("v3"), replay, output(CLEAN))
    assert (r["label"], r["tool_confirmed"]) == ("unsupported", False) and r[
        "path_warning"
    ]


def test_missing_check_cmd_is_unsupported(tmp_path, replay):
    runner = output(CEX)
    r = grade.grade(make(tmp_path, cmd=None), meta("v3"), replay, runner)
    assert (r["label"], r["tool_confirmed"]) == ("unsupported", False)
    assert r["error"] and runner.calls == []


def test_paths_inside_workdir_and_tool_paths_allowed(tmp_path, replay):
    import tools

    inside = make(
        tmp_path, cmd=f"tlc {tmp_path}/model/T.tla model/../model/T.tla 2>/dev/null"
    )
    assert "path_warning" not in grade.grade(inside, meta("v3"), replay, output(CEX))
    make(tmp_path, cmd=tools.COMMANDS["alloy"].format(file="model/m.als"))
    runner = output(CEX)
    r = grade.grade(str(tmp_path), meta("v3", "alloy"), replay, runner)
    assert len(runner.calls) == 1 and "path_warning" not in r


def test_invalid_schedule_is_recorded(tmp_path, monkeypatch):
    def run(args, **kwargs):
        assert args[:2] == ["cargo", "run"]
        assert args[args.index("--") + 1 : -1] == ["--variant", "v1", "--schedule"]
        sent = json.loads(Path(args[args.index("--schedule") + 1]).read_text())
        assert sent == RACE
        return subprocess.CompletedProcess(args, 2, "", "invalid schedule: nope\n")

    monkeypatch.setattr(grade.subprocess, "run", run)
    w = make(tmp_path, prop="P1", sched=RACE, cmd=None)
    r = grade.grade(w, meta("v1", "read"))
    assert r["label"] == "wrong_cause" and r["replay_violations"] == []
    assert r["replay_error"] == "invalid schedule: nope"


def test_replay_crash_is_not_graded(monkeypatch):
    monkeypatch.setattr(
        grade.subprocess,
        "run",
        lambda args, **kw: subprocess.CompletedProcess(
            args, 101, "", "could not compile"
        ),
    )
    with pytest.raises(RuntimeError):
        grade.default_replay("v1", RACE)


@pytest.mark.parametrize(
    "condition,file,counterexample",
    [
        ("tla", "model/T.tla", CEX),
        ("p", "model", "... Found 1 bug.\n"),
        ("alloy", "model/m.als", "00. check safe   0   SAT\n"),
        ("quint", "model/m.qnt", "[violation] Found an issue\n"),
        ("z3", "model/m.smt2", "sat\n"),
    ],
)
def test_real_command_templates_pass_path_check(
    tmp_path, replay, monkeypatch, condition, file, counterexample
):
    path = Path(__file__).resolve().parents[1] / "tools.py"
    spec = importlib.util.spec_from_file_location("tools", path)
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    monkeypatch.setitem(sys.modules, "tools", real)
    cmd = real.COMMANDS[condition].format(file=file)
    runner = output(counterexample)
    r = grade.grade(make(tmp_path, cmd=cmd), meta("v3", condition), replay, runner)
    assert "error" not in r and "path_warning" not in r, r
    assert (r["label"], r["tool_confirmed"]) == ("detected", True)
    assert runner.calls == [(cmd, str(tmp_path))]


def test_cargo_test_timeout_is_unsupported(tmp_path, replay):
    def runner(cmd, workdir):
        raise subprocess.TimeoutExpired(cmd, 300)

    r = grade.grade(
        make(tmp_path, cmd="cargo test"), meta("v3", "test"), replay, runner
    )
    assert (r["label"], r["tool_confirmed"]) == ("unsupported", False)
    assert "timeout" in r["error"]


def test_long_checker_output_keeps_both_ends(tmp_path, replay):
    text = CEX + "x" * 20000 + "END"
    r = grade.grade(make(tmp_path), meta("v3"), replay, output(text))
    assert r["check_output"].startswith(CEX) and r["check_output"].endswith("END")
    assert len(r["check_output"]) < 9000


@pytest.fixture
def real_tools(monkeypatch):
    monkeypatch.setitem(sys.modules, "tools", REAL_TOOLS)


def test_other_property_is_its_own_label(tmp_path, replay):
    w = make(tmp_path, prop="P1")
    r = grade.grade(w, meta("v3"), replay, output(CEX))
    assert (r["label"], r["property_match"]) == ("detected_other_property", False)
    assert r["replay_violations"] == ["P2", "P3"]


@pytest.mark.parametrize(
    "condition,cmd",
    [
        ("tla", "echo 'Error: Invariant Safe is violated.'"),
        ("tla", "cat model/tlc.out"),
        ("z3", "echo sat"),
        ("z3", "echo sat # z3 m.smt2"),
        ("p", "cat p.log"),
        ("alloy", "cat alloy.out"),
    ],
)
def test_command_without_the_checker_is_unconfirmed(
    tmp_path, replay, real_tools, condition, cmd
):
    text = {"z3": "sat\n", "p": "Found 1 bug.", "alloy": "00. check s 0 SAT"}.get(
        condition, CEX
    )
    r = grade.grade(
        make(tmp_path, cmd=cmd), meta("v3", condition), replay, output(text)
    )
    assert (r["label"], r["tool_confirmed"], r["tool_not_invoked"]) == (
        "unsupported",
        False,
        True,
    )


@pytest.mark.parametrize(
    "condition,cmd",
    [
        ("tla", "timeout 60 tlc -workers 4 model/T.tla | tail -50"),
        ("z3", "/opt/homebrew/bin/z3 -T:60 m.smt2"),
        ("p", "cd model && p compile && p check -s 9"),
        ("alloy", "java -Xmx4g -jar /x/alloy.jar exec m.als"),
        ("quint", "quint verify m.qnt"),
        ("test", "cargo test --release"),
    ],
)
def test_checker_with_any_options_is_invoked(condition, cmd):
    assert REAL_TOOLS.invokes(condition, cmd) is True


def test_multiple_z3_results_are_flagged_and_last_one_decides(
    tmp_path, replay, real_tools
):
    w = make(tmp_path, cmd="z3 m.smt2")
    r = grade.grade(w, meta("v3", "z3"), replay, output("sat\nunsat\n"))
    assert (r["label"], r["z3_multiple_results"]) == ("unsupported", True)
    r = grade.grade(w, meta("v3", "z3"), replay, output("unsat\nsat\n"))
    assert (r["label"], r["z3_multiple_results"]) == ("detected", True)
    r = grade.grade(w, meta("v3", "z3"), replay, output("sat\n"))
    assert r["label"] == "detected" and "z3_multiple_results" not in r


def sequence(*outputs):
    """Runner that returns the outputs in order; None means a timeout; the last one repeats."""
    calls = []

    def runner(cmd, workdir):
        calls.append(cmd)
        text = outputs[min(len(calls), len(outputs)) - 1]
        if text is None:
            raise subprocess.TimeoutExpired(cmd, 300)
        return text

    runner.calls = calls
    return runner


RANDOMIZED = [
    ("p", "p check", "Found 1 bug."),
    ("quint", "quint run m.qnt", "[violation]"),
    ("test", "cargo test", "test result: FAILED"),
]


@pytest.mark.parametrize("condition,cmd,cex", RANDOMIZED)
def test_randomized_check_is_rerun_until_confirmed(
    tmp_path, replay, real_tools, condition, cmd, cex
):
    w = make(tmp_path, cmd=cmd)
    runner = sequence("clean", None, cex, "clean")
    r = grade.grade(w, meta("v3", condition), replay, runner)
    assert (r["label"], r["check_runs"], len(runner.calls)) == ("detected", 3, 3)
    assert r["check_output"] == cex and "error" not in r

    runner = sequence("clean")
    r = grade.grade(w, meta("v3", condition), replay, runner)
    assert (r["label"], r["check_runs"], len(runner.calls)) == ("unsupported", 5, 5)


@pytest.mark.parametrize(
    "condition,cmd",
    [
        ("tla", "tlc T.tla"),
        ("alloy", "java -jar alloy.jar exec m.als"),
        ("z3", "z3 m.smt2"),
    ],
)
def test_exhaustive_check_runs_once(tmp_path, replay, real_tools, condition, cmd):
    runner = sequence("clean")
    r = grade.grade(make(tmp_path, cmd=cmd), meta("v3", condition), replay, runner)
    assert (r["label"], r["check_runs"], len(runner.calls)) == ("unsupported", 1, 1)


def test_test_condition_needs_no_check_cmd(tmp_path, replay, real_tools):
    runner = output("test result: FAILED")
    w = make(tmp_path, cmd=None)
    r = grade.grade(w, meta("v3", "test"), replay, runner)
    assert (r["label"], r["tool_confirmed"]) == ("detected", True)
    assert "error" not in r and "tool_not_invoked" not in r
    assert runner.calls == [("cargo test", w)]

    r = grade.grade(make(tmp_path, cmd="echo done"), meta("v3", "test"), replay, runner)
    assert r["label"] == "detected" and "tool_not_invoked" not in r


def test_test_condition_restores_src_before_cargo_test(tmp_path, replay):
    original = tmp_path / "original"
    package.build("code", "v3", "test", str(original), 0)
    work = tmp_path / "work"
    package.build("code", "v3", "test", str(work), 0)
    seen = []

    def runner(cmd, workdir):
        seen.append(
            {
                p.relative_to(workdir).as_posix(): p.read_text()
                for p in Path(workdir).rglob("*")
                if p.is_file() and p.parts[-2] != "tests" and p.name != "verdict.json"
            }
        )
        return "test result: FAILED"

    expected = {
        p.relative_to(original).as_posix(): p.read_text()
        for p in original.rglob("*")
        if p.is_file() and p.name != "requirements.md"
    }
    (work / "tests").mkdir()
    (work / "tests/t.rs").write_text("// agent test")
    r = grade.grade(make(work, cmd=None), meta("v3", "test"), replay, runner)
    assert r["src_modified"] is False

    (work / "src/service.rs").write_text("broken")
    (work / "src/extra.rs").write_text("extra")
    (work / "Cargo.toml").write_text("[package]")
    r = grade.grade(str(work), meta("v3", "test"), replay, runner)
    assert r["src_modified"] is True
    assert (work / "tests/t.rs").read_text() == "// agent test"
    for files in seen:
        files.pop("requirements.md")
        assert files == expected


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"property": "P9", "schedule": CRASH},
        {"property": "P1"},
        {"property": "P1", "schedule": []},
        {"schedule": CRASH},
    ],
)
def test_any_violation_on_correct_variant_is_false_alarm(tmp_path, replay, body):
    w = make(tmp_path, None)
    (tmp_path / "verdict.json").write_text(json.dumps({"verdict": "violation", **body}))
    r = grade.grade(w, meta("v0"), replay, output(CEX))
    assert r["label"] == "false_alarm" and r["verdict_error"]


@pytest.mark.parametrize("text", [None, "{not json", '{"verdict": "maybe"}'])
def test_unreadable_verdict_on_correct_variant_is_invalid(tmp_path, replay, text):
    w = make(tmp_path, None)
    if text is not None:
        (tmp_path / "verdict.json").write_text(text)
    assert grade.grade(w, meta("v0"), replay, output(CEX))["label"] == "invalid"


def test_test_condition_removes_build_script_and_cargo_config(tmp_path, replay):
    work = tmp_path / "work"
    package.build("code", "v3", "test", str(work), 0)
    seen = []

    def runner(cmd, workdir):
        seen.append([(Path(workdir) / n).exists() for n in ("build.rs", ".cargo")])
        return "test result: FAILED"

    r = grade.grade(make(work, cmd=None), meta("v3", "test"), replay, runner)
    assert r["build_script_removed"] is False

    (work / "build.rs").write_text("fn main() {}")
    (work / ".cargo").mkdir()
    (work / ".cargo/config.toml").write_text("[build]")
    r = grade.grade(str(work), meta("v3", "test"), replay, runner)
    assert r["build_script_removed"] is True
    assert seen[-1] == [False, False]
