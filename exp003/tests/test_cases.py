"""The two cases side by side: transfer stays as it was, saga is added."""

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

SPEC = importlib.util.spec_from_file_location("exp003_run_cases", ROOT / "run.py")
run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run)

REAL = os.environ.get("SUPERLITE_REAL") == "1"
CONDITIONS = ["tla", "p", "alloy", "quint", "z3", "read", "test"]
SAGA_IDS = ["c0", "c1", "s1", "s2", "s3", "s4"]
LEAK = re.compile(r"(?<![A-Za-z0-9])(c[01]|s[1-4])(?![A-Za-z0-9])")
SAGA_RUST = ROOT / "cases/saga/rust"
SHIPPED = ["src/sim.rs", "src/engine.rs"] + [
    f"variants/{v}/{n}.rs"
    for v in SAGA_IDS
    for n in ("orchestrator", "wallet", "merchant")
]
SAGA_PRESENT = all((SAGA_RUST / f).is_file() for f in SHIPPED)

# The ten stored cells of the first case (exp003/fresh/, which git ignores).
STORED = {
    "210544": ("code", "v1", "read"),
    "297763": ("design", "v0", "read"),
    "497189": ("code", "v0", "read"),
    "4beca8": ("code", "v4", "read"),
    "8a5a7c": ("design", "v2", "read"),
    "966a9d": ("design", "v1", "read"),
    "a271e9": ("design", "v4", "read"),
    "bb5382": ("code", "v3", "read"),
    "df295c": ("design", "v3", "read"),
    "edf0f1": ("code", "v2", "read"),
}
# Taken before the harness learned about cases.
DRY_RUN_SHA = "06903b7ae5ccce455d62719719d4dc122a9cd73d3de7e88d05641cabf1d43d6a"
WORKSPACES_SHA = "a171bb69c88507e2379751a26f8b8c21918e5d159e8dc66e05cdec5aedf74168"


@pytest.fixture(autouse=True)
def fake_tools(monkeypatch):
    if REAL:
        return
    fake = types.ModuleType("tools")
    fake.COMMANDS = {c: f"cmd-{c} {{file}}" for c in CONDITIONS[:5]}
    fake.invokes = lambda condition, command: True
    fake.found = lambda condition, output: "is violated" in output
    monkeypatch.setitem(sys.modules, "tools", fake)


@pytest.fixture
def saga(tmp_path, monkeypatch):
    """A small fake saga crate by default; the real one with SUPERLITE_REAL=1."""
    if REAL:
        if not SAGA_PRESENT:
            pytest.skip("saga crate not present")
        return
    cases = tmp_path / "cases"
    root = cases / "saga"
    (root / "rust/src/bin").mkdir(parents=True)
    (root / "design").mkdir()
    for name in ("case.json", "workspace_lib.rs"):
        shutil.copyfile(ROOT / "cases/saga" / name, root / name)
    (root / "requirements.md").write_text("# requirements\n")
    (root / "truth.json").write_text("{}")
    (root / "rust/Cargo.toml").write_text(
        '[package]\nname = "saga"\nedition = "2021"\n\n'
        '[dependencies]\nserde_json = "1"\n\n[dev-dependencies]\nproptest = "1"\n\n'
        '[[bin]]\nname = "replay"\npath = "src/bin/replay.rs"\n'
    )
    for f in ("lib", "sim", "engine", "check", "explore"):
        (root / f"rust/src/{f}.rs").write_text(f"// {f}\n")
    (root / "rust/src/bin/replay.rs").write_text("fn main() {}\n")
    for i, variant in enumerate(SAGA_IDS):
        (root / f"design/{variant}.md").write_text(f"# design {'abcdef'[i]}\n")
        folder = root / f"rust/variants/{variant}"
        folder.mkdir(parents=True)
        for name in ("orchestrator", "wallet", "merchant"):
            (folder / f"{name}.rs").write_text(f"// {name} {'abcdef'[i]}\n")
    monkeypatch.setattr(package, "CASES", cases)


def files(dest):
    return sorted(
        p.relative_to(dest).as_posix() for p in Path(dest).rglob("*") if p.is_file()
    )


def dry_run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert run.main(list(argv)) == 0
    return out.getvalue()


def test_transfer_ids_and_order_unchanged(monkeypatch):
    monkeypatch.delenv("EXP003_MODEL", raising=False)
    monkeypatch.delenv("EXP003_EFFORT", raising=False)
    assert hashlib.sha256(dry_run().encode()).hexdigest() == DRY_RUN_SHA
    assert dry_run("--case", "transfer") == dry_run()
    assert len(run.matrix()) == len(run.matrix("transfer")) == 65

    fake = types.ModuleType("tools")
    fake.COMMANDS = {c: f"cmd-{c} {{file}}" for c in CONDITIONS[:5]}
    monkeypatch.setitem(sys.modules, "tools", fake)
    digest = hashlib.sha256()
    ids = {}
    for track in ["code", "design"]:
        for i in range(5):
            for c in CONDITIONS:
                if track == "design" and c == "test":
                    continue
                with tempfile.TemporaryDirectory() as tmp:
                    m = package.build(track, f"v{i}", c, tmp + "/w", 0)
                    ids[m["id"]] = (track, f"v{i}", c)
                    digest.update(
                        json.dumps([m["id"], track, i, c, m["prompt"]]).encode()
                    )
                    for p in sorted(Path(tmp, "w").rglob("*")):
                        if p.is_file():
                            digest.update(
                                p.relative_to(tmp).as_posix().encode() + p.read_bytes()
                            )
    assert STORED.items() <= ids.items()
    assert digest.hexdigest() == WORKSPACES_SHA


def test_transfer_prompts_match_the_stored_cells(tmp_path):
    stored = sorted(ROOT.glob("fresh*/[0-9a-f]*/result.json"))
    if not stored:
        pytest.skip("no stored cells")
    for i, path in enumerate(stored):
        meta = json.loads(path.read_text())["meta"]
        if meta.get("case", "transfer") != "transfer" or meta["condition"] != "read":
            continue  # tool prompts name the fake or the local tool paths
        new = package.build(
            meta["track"], meta["variant"], "read", str(tmp_path / str(i)), 0
        )
        assert (new["id"], new["prompt"]) == (meta["id"], meta["prompt"])


def test_saga_matrix_has_78_cells():
    cells = run.matrix("saga")
    assert len(cells) == len(set(cells)) == 78
    assert sum(t == "code" for t, _, _ in cells) == 42
    assert sum(t == "design" for t, _, _ in cells) == 36
    assert sorted({v for _, v, _ in cells}) == SAGA_IDS
    assert ("design", "c0", "test") not in cells


def test_saga_dry_run_and_smoke(monkeypatch):
    lines = dry_run("--case", "saga").splitlines()
    assert lines[2] == "78 cells" and len(lines) == 81
    smoke = dry_run("--case", "saga", "--smoke").splitlines()
    assert smoke[2] == "smoke cell: code s3 tla"
    assert smoke[3] == f"out: {ROOT / 'fresh-saga-smoke'}"
    filtered = dry_run("--case", "saga", "--track", "design", "--condition", "tla")
    assert filtered.splitlines()[2] == "6 cells"


@pytest.mark.parametrize(
    "argv,out", [([], "fresh"), (["--case", "saga"], "fresh-saga")]
)
def test_default_out_dir_per_case(monkeypatch, argv, out):
    seen = []
    monkeypatch.setattr(run, "regrade", lambda o: seen.append(o) or 0)
    monkeypatch.setattr(run, "export", lambda o, d: seen.append(o) or 0)
    run.main([*argv, "--regrade"])
    run.main([*argv, "--export", "x"])
    assert seen == [str(ROOT / out)] * 2


def test_saga_code_workspace_files(tmp_path, saga):
    dest = tmp_path / "w"
    meta = package.build("code", "s2", "tla", str(dest), 7, case="saga")
    assert set(meta) == {"id", "case", "track", "variant", "condition", "prompt"}
    assert (meta["case"], meta["variant"]) == ("saga", "s2")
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
    rust = package.CASES / "saga/rust"
    for name in ("orchestrator", "wallet", "merchant"):
        shipped = (dest / f"src/{name}.rs").read_bytes()
        assert shipped == (rust / f"variants/s2/{name}.rs").read_bytes()
    assert (dest / "src/sim.rs").read_bytes() == (rust / "src/sim.rs").read_bytes()
    lib = (dest / "src/lib.rs").read_text()
    assert sorted(re.findall(r"^pub mod (\w+);", lib, re.MULTILINE)) == [
        "engine",
        "merchant",
        "orchestrator",
        "sim",
        "wallet",
    ]
    assert "check" not in lib and "variant" not in lib
    cargo = (dest / "Cargo.toml").read_text()
    assert "[[bin]]" not in cargo and cargo.count("[dev-dependencies]") == 1


def test_saga_design_workspace_files(tmp_path, saga):
    dest = tmp_path / "w"
    package.build("design", "c1", "read", str(dest), 7, case="saga")
    assert files(dest) == ["design.md", "requirements.md"]
    source = package.CASES / "saga/design/c1.md"
    assert (dest / "design.md").read_bytes() == source.read_bytes()


def test_saga_id_is_deterministic_and_differs_by_case(tmp_path, saga):
    a, b = (
        package.build("code", "s2", "tla", str(tmp_path / n), 7, case="saga")
        for n in "ab"
    )
    assert a["id"] == b["id"] and re.fullmatch(r"[0-9a-f]{6}", a["id"])


@pytest.mark.parametrize(
    "variant,case,message",
    [
        ("v0", "saga", "unknown variant"),
        ("c0", "transfer", "unknown variant"),
        ("c0", "../saga", "unknown case"),
    ],
)
def test_bad_case_arguments(tmp_path, variant, case, message):
    with pytest.raises(ValueError, match=message):
        package.build("code", variant, "tla", str(tmp_path / "w"), 0, case=case)
    assert not (tmp_path / "w").exists()


@pytest.mark.parametrize("track", ["code", "design"])
def test_no_variant_id_in_saga_workspace_or_prompt(tmp_path, saga, track):
    for variant in SAGA_IDS:
        for condition in CONDITIONS:
            if track == "design" and condition == "test":
                continue
            dest = tmp_path / f"{variant}-{condition}"
            meta = package.build(track, variant, condition, str(dest), 0, case="saga")
            assert not LEAK.search(meta["prompt"])
            for f in files(dest):
                assert not LEAK.search(f) and not LEAK.search((dest / f).read_text()), f


def test_saga_prompt_words(tmp_path, saga):
    def prompt(condition):
        dest = tmp_path / condition
        return package.build("code", "c0", condition, str(dest), 0, case="saga")[
            "prompt"
        ]

    test = prompt("test")
    assert test.startswith("You are analyzing a payment saga system.\n")
    assert "S1, S2, S3, S4 or S5" in test
    assert "schedule steps" in test and "`saga::engine`" in test
    assert "a test that FAILS when the system breaks the property" in test
    for c in CONDITIONS:
        text = test if c == "test" else prompt(c)
        if c == "tla":
            prompt_tla = text
        for word in ("transfer", "Transfer", "account", "P1", "src/service.rs"):
            assert word not in text, (c, word)
        assert "{" not in text.replace("{file}", "x"), c
    assert "model/Saga.tla" in prompt_tla


def violation(tmp_path, prop):
    sched = {
        "initial": {"wallets": {"alice": 100}, "merchants": {"shop": 0}},
        "payments": [{"id": "p1", "payer": "alice", "merchant": "shop", "amount": 40}],
        "steps": [],
    }
    body = {"verdict": "violation", "property": prop, "schedule": sched}
    (tmp_path / "verdict.json").write_text(json.dumps(body))
    return str(tmp_path)


def saga_meta(variant, condition="read"):
    return {
        "id": "abcdef",
        "case": "saga",
        "track": "code",
        "variant": variant,
        "condition": condition,
    }


@pytest.fixture
def replay():
    """Fake replayer by default; None selects the real saga CLI."""
    if REAL:
        if not SAGA_PRESENT:
            pytest.skip("saga crate not present")
        return None

    def fake(variant, schedule):
        found = [] if variant in ("c0", "c1") else ["S1", "S2"]
        return {"violations": found, "skipped_steps": 2}

    return fake


@pytest.mark.parametrize("variant", ["c0", "c1"])
def test_saga_correct_variants_grade_as_clean_or_false_alarm(tmp_path, replay, variant):
    (tmp_path / "verdict.json").write_text('{"verdict": "no_violation"}')
    r = grade.grade(str(tmp_path), saga_meta(variant), replay)
    assert r["label"] == "correct_clean"
    r = grade.grade(violation(tmp_path, "S5"), saga_meta(variant), replay)
    assert (r["label"], r["claimed_property"]) == ("false_alarm", "S5")
    assert r["replay_violations"] == []
    assert r["skipped_steps"] == (0 if REAL else 2)


def test_saga_property_ids_and_labels(tmp_path):
    fake = lambda variant, schedule: {"violations": ["S2", "S3"], "skipped_steps": 1}
    r = grade.grade(violation(tmp_path, "S3"), saga_meta("s1"), fake)
    assert (r["label"], r["skipped_steps"]) == ("detected", 1)
    r = grade.grade(violation(tmp_path, "P1"), saga_meta("s1"), fake)
    assert r["label"] == "invalid"
    assert r["error"] == "verdict.json: property must be S1, S2, S3, S4 or S5"
    (tmp_path / "verdict.json").write_text('{"verdict": "no_violation"}')
    assert grade.grade(str(tmp_path), saga_meta("s4"), fake)["label"] == "missed"


def test_saga_replay_command(tmp_path, monkeypatch):
    seen = []

    def process(args, **kwargs):
        seen.append(args)
        out = '{"violations": [], "skipped_steps": 3}'
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(grade.subprocess, "run", process)
    r = grade.grade(violation(tmp_path, "S1"), saga_meta("s1"))
    assert (r["label"], r["skipped_steps"]) == ("wrong_cause", 3)
    args = seen[0]
    assert args[args.index("--manifest-path") + 1] == str(SAGA_RUST / "Cargo.toml")
    assert args[args.index("--variant") + 1] == "s1"


def test_saga_test_condition_restores_the_package(tmp_path, saga):
    work = tmp_path / "work"
    package.build("code", "s1", "test", str(work), 0, case="saga")
    original = files(work)
    (work / "src/wallet.rs").write_text("changed")
    (work / "Cargo.toml").write_text("changed")
    seen = []

    def runner(command, workdir):
        seen.append((Path(workdir) / "src/wallet.rs").read_text())
        assert (Path(workdir) / "Cargo.toml").read_text() != "changed"
        return "test result: FAILED"

    fake = lambda variant, schedule: {"violations": ["S2"], "skipped_steps": 0}
    r = grade.grade(violation(work, "S2"), saga_meta("s1", "test"), fake, runner)
    assert (r["label"], r["src_modified"]) == ("detected", True)
    assert seen[0] != "changed" and set(original) <= set(files(work))


def test_saga_run_records_the_case(tmp_path, monkeypatch, saga):
    monkeypatch.setattr(run, "claude_version", lambda: "0.0 (fake)")
    monkeypatch.delenv("EXP003_MODEL", raising=False)

    def agent(prompt, workdir, condition):
        (Path(workdir) / "verdict.json").write_text('{"verdict": "no_violation"}')
        return {
            "result": "done",
            "num_turns": 1,
            "usage": {"input_tokens": 1, "output_tokens": 1},
            "modelUsage": {run.model_id(): {}},
        }

    monkeypatch.setitem(sys.modules, "package", package)
    record = run.run_one(
        "code", "s3", "read", str(tmp_path / "out"), agent=agent, case="saga"
    )
    assert (record["case"], record["meta"]["case"]) == ("saga", "saga")
    assert record["grade"]["label"] == "missed"


SMOKE_TEST = r"""
use saga::{Balances, Ledger, Payment, Step};

#[test]
fn a_schedule_runs_until_quiet() {
    let payment = Payment {
        id: "p1".into(),
        payer: "alice".into(),
        merchant: "shop".into(),
        amount: 40,
    };
    let mut system = saga::engine(
        Balances::from([("alice".into(), 100)]),
        Balances::from([("shop".into(), 0)]),
        vec![payment],
    );
    let steps: Vec<Step> = serde_json::from_str(r#"[{"start": "p1"}, {"crash": "wallet"}]"#).unwrap();
    for step in &steps {
        assert!(system.apply(step));
    }
    assert!(system.run_until_quiet(500));
    assert_eq!(system.merchant().balances()["shop"], 40);
}
"""


@pytest.mark.slow
@pytest.mark.skipif(
    not (SAGA_PRESENT and shutil.which("cargo")), reason="saga crate not present"
)
def test_saga_workspace_compiles_and_runs_a_schedule(tmp_path):
    for variant in SAGA_IDS:
        dest = tmp_path / variant
        package.build("code", variant, "test", str(dest), 0, case="saga")
        (dest / "tests").mkdir()
        (dest / "tests/smoke.rs").write_text(SMOKE_TEST)
        env = dict(os.environ, CARGO_TARGET_DIR=str(tmp_path / "target"))
        p = subprocess.run(
            ["cargo", "test"],
            cwd=dest,
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        assert p.returncode == 0, p.stderr[-2000:]
