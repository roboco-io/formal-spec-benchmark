"""The build track: the agent writes the three services, a hidden evaluator judges them."""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import grade
import package

SPEC = importlib.util.spec_from_file_location("exp003_run_build", ROOT / "run.py")
run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run)

REAL = os.environ.get("SUPERLITE_REAL") == "1"
CONDITIONS = ["plain", "test", "tla", "p", "alloy", "quint", "z3"]
TOOL = CONDITIONS[2:]
SERVICES = ["src/merchant.rs", "src/orchestrator.rs", "src/wallet.rs"]
SAGA = ROOT / "cases/saga"
SKELETON_PRESENT = all((SAGA / "skeleton" / Path(f).name).is_file() for f in SERVICES)
EVALUATOR_PRESENT = (SAGA / "rust/src/bin/evaluate.rs").is_file()
HINTS = re.compile(
    r"tombstone|idempot|compensat|retry|retries|outbox pattern", re.IGNORECASE
)
# The saga find track, taken before the build track existed.
SAGA_DRY_RUN_SHA = "a6f8c84c9c1b4a883b22dfdc6c6c86611654c83cddb99a4c1f8cabfeaa27ef6a"
SAGA_CELLS_SHA = "ab8343f322df5c58caee8de30273a93ac13c6ccb199ea5a0a11800ba72722612"


def fake_commands(monkeypatch):
    fake = types.ModuleType("tools")
    fake.COMMANDS = {c: f"cmd-{c} {{file}}" for c in TOOL}
    spec = importlib.util.spec_from_file_location("exp003_tools_b", ROOT / "tools.py")
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    fake.invokes, fake.found = real.invokes, real.found
    monkeypatch.setitem(sys.modules, "tools", fake)


@pytest.fixture(autouse=True)
def producers(tmp_path, monkeypatch):
    """Fake tools and a small fake saga crate; the real ones with SUPERLITE_REAL=1."""
    monkeypatch.delenv("EXP003_MODEL", raising=False)
    monkeypatch.delenv("EXP003_EFFORT", raising=False)
    if REAL:
        return
    fake_commands(monkeypatch)
    cases = tmp_path / "cases"
    root = cases / "saga"
    for d in ("rust/src/bin", "rust/variants/c0", "rust/target", "skeleton"):
        (root / d).mkdir(parents=True)
    for name in ("case.json", "workspace_lib.rs"):
        shutil.copyfile(SAGA / name, root / name)
    (cases / "transfer").mkdir()
    shutil.copyfile(ROOT / "cases/transfer/case.json", cases / "transfer/case.json")
    (root / "requirements.md").write_text("# requirements\n")
    (root / "truth.json").write_text("{}")
    (root / "rust/target/junk").write_text("x")
    (root / "rust/Cargo.toml").write_text(
        '[package]\nname = "saga"\nedition = "2021"\n\n[features]\nsubmitted = []\n\n'
        '[dependencies]\nserde_json = "1"\n'
    )
    for f in ("lib", "sim", "engine", "check", "explore", "bin/evaluate"):
        (root / f"rust/src/{f}.rs").write_text(f"// {f}\n")
    for f in SERVICES:
        (root / "skeleton" / Path(f).name).write_text(f"// {Path(f).stem}\n")
    monkeypatch.setattr(package, "CASES", cases)
    monkeypatch.setattr(grade, "CASES", cases)


def need_skeleton():
    if REAL and not SKELETON_PRESENT:
        pytest.skip("skeleton not present")


def files(dest):
    return sorted(
        p.relative_to(dest).as_posix() for p in Path(dest).rglob("*") if p.is_file()
    )


def build(dest, condition, rep=0, seed=0):
    return package.build("build", f"r{rep}", condition, str(dest), seed, case="saga")


def dry_run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert run.main(list(argv)) == 0
    return out.getvalue().splitlines()


def test_matrix_has_35_cells():
    cells = run.build_matrix("saga", 5)
    assert len(cells) == len(set(cells)) == 35
    assert {t for t, _, _ in cells} == {"build"}
    assert [c for _, v, c in cells if v == "r0"] == CONDITIONS
    assert dry_run("--track", "build")[2] == "35 cells"
    assert dry_run("--case", "saga", "--track", "build", "--reps", "2")[2] == "14 cells"
    lines = dry_run("--track", "build", "--condition", "plain")
    assert lines[2] == "5 cells"
    assert sorted(lines[3:]) == [f"build r{i} plain" for i in range(5)]


@pytest.mark.parametrize(
    "argv",
    [
        ["--case", "transfer", "--track", "build"],
        ["--track", "build", "--track", "code"],
        ["--track", "build", "--condition", "read"],
        ["--case", "saga", "--condition", "plain"],
        ["--case", "saga", "--reps", "2"],
        ["--track", "build", "--reps", "0"],
        ["--track", "build", "--smoke", "--condition", "plain"],
    ],
)
def test_bad_build_arguments(argv):
    with pytest.raises(SystemExit):
        run.main(argv)


def test_smoke_and_default_out_dirs(monkeypatch):
    lines = dry_run("--track", "build", "--smoke")
    assert lines[2] == "smoke cell: build r0 plain"
    assert lines[3] == f"out: {ROOT / 'fresh-saga-build-smoke'}"
    seen = []
    monkeypatch.setattr(run, "regrade", lambda o: seen.append(o) or 0)
    monkeypatch.setattr(run, "export", lambda o, d: seen.append(o) or 0)
    run.main(["--track", "build", "--regrade"])
    run.main(["--track", "build", "--export", "x"])
    assert seen == [str(ROOT / "fresh-saga-build")] * 2


def test_find_track_cells_unchanged(monkeypatch):
    fake_commands(monkeypatch)
    monkeypatch.setattr(package, "CASES", ROOT / "cases")
    out = "\n".join(dry_run("--case", "saga")) + "\n"
    assert hashlib.sha256(out.encode()).hexdigest() == SAGA_DRY_RUN_SHA
    assert len(run.matrix("saga")) == 78 and len(run.matrix()) == 65
    digest = hashlib.sha256()
    for track, variant, condition in run.matrix("saga"):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                m = package.build(track, variant, condition, tmp + "/w", 0, case="saga")
            except FileNotFoundError:
                pytest.skip("saga crate not present")
            digest.update(
                json.dumps([m["id"], track, variant, condition, m["prompt"]]).encode()
            )
    assert digest.hexdigest() == SAGA_CELLS_SHA


def test_ids_are_stable_and_distinct_per_rep(tmp_path):
    need_skeleton()
    ids = {}
    for rep in range(5):
        for c in CONDITIONS:
            meta = build(tmp_path / f"{rep}{c}", c, rep)
            assert meta == build(tmp_path / f"again{rep}{c}", c, rep)
            assert (meta["rep"], meta["variant"]) == (rep, f"r{rep}")
            assert (meta["case"], meta["track"]) == ("saga", "build")
            ids[meta["id"]] = (rep, c)
    assert len(ids) == 35
    key = b"0:saga:build:r0:plain"
    assert ids[hashlib.sha256(key).hexdigest()[:6]] == (0, "plain")


def test_workspace_file_list(tmp_path):
    need_skeleton()
    seen = set()
    for c in CONDITIONS:
        dest = tmp_path / c
        build(dest, c)
        assert files(dest) == [
            "Cargo.toml",
            "requirements.md",
            "src/engine.rs",
            "src/lib.rs",
            "src/merchant.rs",
            "src/orchestrator.rs",
            "src/sim.rs",
            "src/wallet.rs",
        ]
        seen.add(tuple((dest / f).read_bytes() for f in files(dest)))
    assert len(seen) == 1
    for f in SERVICES:
        source = package.CASES / "saga/skeleton" / Path(f).name
        assert (dest / f).read_bytes() == source.read_bytes()
    cargo = (dest / "Cargo.toml").read_text()
    assert "submitted" not in cargo and "[[bin]]" not in cargo
    assert 'proptest = "1"' in cargo and "serde" in cargo


@pytest.mark.parametrize(
    "args,message",
    [
        (("build", "r0", "read", "saga"), "unknown condition"),
        (("build", "c0", "plain", "saga"), "unknown variant"),
        (("build", "r0", "plain", "transfer"), "unknown track"),
        (("code", "c0", "plain", "saga"), "unknown condition"),
    ],
)
def test_bad_package_arguments(tmp_path, args, message):
    *cell, case = args
    with pytest.raises(ValueError, match=message):
        package.build(*cell, str(tmp_path / "w"), 0, case=case)
    assert not (tmp_path / "w").exists()


def test_prompt_differs_only_in_the_condition_block(tmp_path):
    need_skeleton()
    body = (ROOT / "prompt_build.txt").read_text()
    head, tail = body.split("{method}")
    blocks = {}
    for c in CONDITIONS:
        prompt = build(tmp_path / c, c)["prompt"]
        assert prompt.startswith(head) and prompt.endswith(tail)
        blocks[c] = prompt[len(head) : len(prompt) - len(tail)]
    assert len(set(blocks.values())) == 7
    assert "`cargo build` only" in blocks["plain"]
    assert "do not write tests or formal models" in blocks["plain"].lower()
    assert "cargo test" in blocks["test"] and "`tests/`" in blocks["test"]
    for c in TOOL:
        command = package.commands()[c].split("{file}")[0]
        assert command in blocks[c] and "{" not in blocks[c].replace("{file}", ""), c
        for text in ("model/", "S1, S2, S3, S4 and S5", "Do not write Rust tests"):
            assert text in blocks[c], (c, text)
    assert "model/Saga.tla" in blocks["tla"]


def test_no_protocol_hint_in_prompt_or_workspace(tmp_path):
    need_skeleton()
    for c in CONDITIONS:
        dest = tmp_path / c
        meta = build(dest, c)
        assert not HINTS.search(meta["prompt"]), c
        for f in files(dest):
            assert not HINTS.search((dest / f).read_text()), f


def meta_of(condition):
    return {
        "id": "abcdef",
        "case": "saga",
        "track": "build",
        "variant": "r0",
        "rep": 0,
        "condition": condition,
    }


def evaluation(**changes):
    return {
        "functional": {"passed": True, "failures": []},
        "panic": None,
        "violation": None,
        "bounds": {"one_payment_depth": 10},
        "states": 123,
        "bounds_reached": True,
        **changes,
    }


def evaluator(stdout, code=0, stderr="", seen=None):
    def fake(crate):
        if seen is not None:
            seen.update({f: (crate / f).read_text() for f in files(crate)})
        if isinstance(stdout, BaseException):
            raise stdout
        return code, stdout, stderr

    return fake


def workspace(tmp_path, condition="plain"):
    need_skeleton()
    work = tmp_path / "work"
    build(work, condition)
    for f in SERVICES:
        (work / f).write_text(f"// agent {Path(f).stem}\n")
    return work


VIOLATION = {"properties": ["S2"], "steps": [], "length": 6, "found_by": "walk"}


@pytest.mark.parametrize(
    "stdout,code,stderr,label",
    [
        (json.dumps(evaluation()), 0, "", "clean"),
        (json.dumps(evaluation(violation=VIOLATION)), 0, "", "violation"),
        (
            json.dumps(
                evaluation(
                    functional={"passed": False, "failures": ["x"]},
                    violation=VIOLATION,
                )
            ),
            0,
            "",
            "functional_fail",
        ),
        (json.dumps(evaluation(panic="boom")), 0, "", "panic"),
        ("debug line\n" + json.dumps(evaluation()) + "\n", 0, "", "clean"),
        ("", 101, "error: could not compile `saga` (lib)", "build_fail"),
        ("not json", 0, "", "eval_error"),
        ('{"panic": null}', 0, "", "eval_error"),
        ("", 134, "     Running `target/release/evaluate`\n", "eval_error"),
        (subprocess.TimeoutExpired("cargo", 900), 0, "", "eval_timeout"),
    ],
)
def test_each_label(tmp_path, stdout, code, stderr, label):
    work = workspace(tmp_path)
    r = grade.grade(
        str(work), meta_of("plain"), evaluator=evaluator(stdout, code, stderr)
    )
    assert r["label"] == label
    if label in ("clean", "violation", "panic", "functional_fail"):
        assert r["evaluation"]["states"] == 123
    else:
        assert r["evaluation"] is None
    assert r["files_changed_outside_services"] == [] and r["tests_present"] == []
    assert "model_present" not in r


def test_evaluator_gets_the_crate_with_the_submitted_services(tmp_path):
    work = workspace(tmp_path)
    (work / "src/engine.rs").write_text("changed by the agent")
    seen = {}
    fake = evaluator(json.dumps(evaluation()), seen=seen)
    grade.grade(str(work), meta_of("plain"), evaluator=fake)
    for f in SERVICES:
        name = Path(f).name
        assert seen[f"variants/submitted/{name}"] == f"// agent {Path(f).stem}\n"
    crate = grade.CASES / "saga/rust"
    assert seen["src/engine.rs"] == (crate / "src/engine.rs").read_text()
    assert not any(f.startswith("target/") for f in seen)
    assert not (crate / "variants/submitted").exists()


def test_artifacts_and_outside_changes_are_recorded(tmp_path):
    work = workspace(tmp_path, "tla")
    for f in ("model/Saga.tla", "model/Saga.cfg", "tests/t.rs", "Cargo.lock"):
        (work / f).parent.mkdir(exist_ok=True)
        (work / f).write_text("x")
    (work / "src/engine.rs").write_text("changed")
    (work / "src/helper.rs").write_text("new")
    (work / "requirements.md").unlink()
    fake = evaluator(json.dumps(evaluation()))
    r = grade.grade(str(work), meta_of("tla"), evaluator=fake)
    assert r["model_present"] == ["model/Saga.cfg", "model/Saga.tla"]
    assert r["tests_present"] == ["tests/t.rs"]
    assert r["files_changed_outside_services"] == [
        "requirements.md",
        "src/engine.rs",
        "src/helper.rs",
    ]


def test_missing_service_file_is_a_build_failure(tmp_path):
    work = workspace(tmp_path)
    (work / "src/wallet.rs").unlink()
    r = grade.grade(str(work), meta_of("plain"), evaluator=evaluator("unused"))
    assert r["label"] == "build_fail" and "src/wallet.rs" in r["error"]


@pytest.mark.parametrize(
    "stderr", ["error: failed to download `serde`", "no bin target named `evaluate`"]
)
def test_harness_failure_is_not_scored(tmp_path, stderr):
    work = workspace(tmp_path)
    with pytest.raises(RuntimeError):
        grade.grade(str(work), meta_of("plain"), evaluator=evaluator("", 101, stderr))


def test_default_evaluator_command(tmp_path, monkeypatch):
    seen = {}

    class Process:
        returncode = 0
        pid = 0

        def __init__(self, cmd, **kwargs):
            seen.update(cmd=cmd, **kwargs)
            kwargs["stdout"].write(b'{"a": 1}\n')

        def wait(self, timeout=None):
            seen.setdefault("timeout", timeout)

    monkeypatch.setattr(grade.subprocess, "Popen", Process)
    monkeypatch.setattr(grade, "EVAL_TARGET", tmp_path / "cache/eval-target")
    assert grade.default_evaluator(tmp_path) == (0, '{"a": 1}\n', "")
    assert seen["cmd"] == [
        "cargo",
        "run",
        "--release",
        "--features",
        "submitted",
        "--bin",
        "evaluate",
    ]
    assert seen["cwd"] == tmp_path and seen["timeout"] == 900
    assert seen["env"]["CARGO_TARGET_DIR"] == str(tmp_path / "cache/eval-target")
    assert seen["start_new_session"]


def reply():
    return {
        "result": "done",
        "num_turns": 1,
        "usage": {"input_tokens": 1, "output_tokens": 1},
        "modelUsage": {run.model_id(): {}},
    }


def transcript(*commands):
    lines = []
    for i, command in enumerate(commands):
        block = {
            "type": "tool_use",
            "name": "Bash",
            "id": str(i),
            "input": {"command": command},
        }
        lines.append(json.dumps({"type": "assistant", "message": {"content": [block]}}))
    return "\n".join(lines)


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.setattr(run, "claude_version", lambda: "0.0 (fake)")
    monkeypatch.setitem(sys.modules, "package", package)
    return monkeypatch


@pytest.mark.parametrize(
    "condition,commands,expected",
    [
        ("plain", ["cargo build"], False),
        ("plain", ["cargo build", "cd . && cargo test -q"], True),
        ("tla", ["bash -c 'cargo test'"], True),
        ("test", ["cargo test"], None),
    ],
)
def test_run_records_cargo_test(tmp_path, runner, condition, commands, expected):
    need_skeleton()

    def agent(prompt, workdir, c):
        return {**reply(), "transcript": transcript(*commands)}

    record = run.run_one(
        "build",
        "r0",
        condition,
        str(tmp_path / "out"),
        agent=agent,
        grader=lambda work, meta: {"label": "clean"},
        case="saga",
    )
    assert record.get("ran_cargo_test") is expected
    assert record["checker_runs"]["count"] == (1 if condition == "test" else 0)
    assert (record["track"], record["meta"]["rep"]) == ("build", 0)


def test_grading_error_keeps_agent_output(tmp_path, runner):
    need_skeleton()

    def agent(prompt, workdir, c):
        (Path(workdir) / "src/wallet.rs").write_text("// agent wallet\n")
        return reply()

    def broken(work, meta):
        raise RuntimeError("cargo is gone")

    out = tmp_path / "out"
    args = ("build", "r1", "plain", str(out))
    record = run.run_one(*args, agent=agent, grader=broken, case="saga")
    assert record["grade"] == {"label": "grading_error", "error": "cargo is gone"}
    saved = out / record["id"] / "work/src/wallet.rs"
    assert saved.read_text() == "// agent wallet\n"


@pytest.mark.parametrize("label", ["eval_timeout", "eval_error", "grading_error"])
def test_regrade_evaluates_again_without_the_model(tmp_path, runner, label):
    need_skeleton()
    calls = []

    def agent(prompt, workdir, c):
        calls.append(1)
        return reply()

    out = tmp_path / "out"
    args = ("build", "r2", "plain", str(out))
    kwargs = {"agent": agent, "grader": lambda w, m: {"label": label}, "case": "saga"}
    run.run_one(*args, **kwargs)
    run.run_one(*args, **kwargs, retry_failed=True)
    with contextlib.redirect_stdout(io.StringIO()):
        run.regrade(str(out), lambda w, m: {"label": "clean"})
    assert len(calls) == 1
    result = next(out.glob("*/result.json"))
    assert json.loads(result.read_text())["grade"]["label"] == "clean"


def test_summary_counts_the_two_timeouts_apart(tmp_path):
    for cell, label in (("a", "timeout"), ("b", "eval_timeout")):
        (tmp_path / "out" / cell).mkdir(parents=True)
        record = json.dumps({"grade": {"label": label}})
        (tmp_path / "out" / cell / "result.json").write_text(record)
    with contextlib.redirect_stdout(io.StringIO()):
        run.export(str(tmp_path / "out"), str(tmp_path / "public"))
    summary = json.loads((tmp_path / "public/summary.json").read_text())
    assert summary["labels"] == {"eval_timeout": 1, "timeout": 1}


def test_build_cells_get_45_minutes_and_all_tools(tmp_path, runner):
    need_skeleton()
    seen = {}

    def claude(prompt, workdir, condition, timeout=None):
        seen["timeout"] = timeout
        return reply()

    runner.setattr(run, "claude", claude)
    run.run_one(
        "build",
        "r0",
        "plain",
        str(tmp_path / "out"),
        grader=lambda w, m: {"label": "clean"},
        case="saga",
    )
    assert seen["timeout"] == 45 * 60
    commands = []

    def stream(cmd, workdir, timeout=None):
        commands.append((cmd, timeout))
        return 0, json.dumps(reply()), "", ""

    runner.undo()
    runner.setattr(run, "stream_agent", stream)
    for c in CONDITIONS:
        run.claude("p", str(tmp_path), c, timeout=45 * 60)
    for cmd, timeout in commands:
        for flag in ("--tools", "--allowedTools"):
            assert cmd[cmd.index(flag) + 1] == "Read,Write,Edit,Glob,Grep,Bash"
        assert "--safe-mode" in cmd and timeout == 45 * 60


def test_evaluator_timeout_keeps_what_was_printed(tmp_path):
    work = workspace(tmp_path)
    stop = subprocess.TimeoutExpired("cargo", 900, output="half", stderr="Running x")
    r = grade.grade(str(work), meta_of("plain"), evaluator=evaluator(stop))
    assert (r["label"], r["output"], r["error_output"]) == (
        "eval_timeout",
        "half",
        "Running x",
    )


def test_default_evaluator_kills_the_group_at_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(grade, "EVAL_COMMAND", ["sh", "-c", "echo half; sleep 30"])
    monkeypatch.setattr(grade, "EVAL_TARGET", tmp_path / "cache/eval-target")
    monkeypatch.setattr(grade, "EVAL_TIMEOUT", 1)
    with pytest.raises(subprocess.TimeoutExpired) as stop:
        grade.default_evaluator(tmp_path)
    assert stop.value.output == "half\n"


real = pytest.mark.skipif(
    not (EVALUATOR_PRESENT and SKELETON_PRESENT and shutil.which("cargo")),
    reason="evaluator or skeleton not present",
)


@pytest.mark.slow
@real
@pytest.mark.parametrize(
    "variant,label",
    [(None, "functional_fail"), ("c0", "clean"), ("s3", "violation")],
)
def test_real_evaluator(tmp_path, monkeypatch, variant, label):
    monkeypatch.setattr(package, "CASES", ROOT / "cases")
    monkeypatch.setattr(grade, "CASES", ROOT / "cases")
    work = tmp_path / "work"
    build(work, "plain")
    if variant:
        for f in SERVICES:
            source = SAGA / "rust/variants" / variant / Path(f).name
            shutil.copyfile(source, work / f)
    r = grade.grade(str(work), meta_of("plain"))
    assert r["label"] == label, r
    if variant == "s3":
        assert {"S1", "S2"} <= set(r["evaluation"]["violation"]["properties"]), r


@pytest.mark.slow
@real
def test_real_build_workspace_compiles(tmp_path, monkeypatch):
    monkeypatch.setattr(package, "CASES", ROOT / "cases")
    work = tmp_path / "work"
    build(work, "plain")
    env = dict(os.environ, CARGO_TARGET_DIR=str(tmp_path / "target"))
    p = subprocess.run(
        ["cargo", "build"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert p.returncode == 0, p.stderr[-2000:]
