import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import package

REAL = os.environ.get("SUPERLITE_REAL") == "1"
TOOL_CONDITIONS = ["tla", "p", "alloy", "quint", "z3"]
LEAK = re.compile(r"(?<![A-Za-z0-9])v[0-4](?![A-Za-z0-9])")

FAKE_LIB = """pub mod check;
pub mod store;
pub mod v0;
pub mod v1;
pub mod v2;
pub mod v3;
pub mod v4;

use serde::Deserialize;

/// One transfer request.
#[derive(Debug, Clone, Deserialize)]
pub struct Request {
    pub id: String,
    #[serde(rename = "from")]
    pub source: String,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Outcome {
    Applied,
    Rejected,
}

pub fn run(variant: &str) -> Outcome {
    match variant { "v1" => Outcome::Applied, _ => Outcome::Rejected }
}
"""

FAKE_CARGO = """[package]
name = "transfer"
version = "0.1.0"
edition = "2021"
default-run = "replay"

[dependencies]
serde = { version = "1", features = ["derive"] }
serde_json = "1"

[[bin]]
name = "replay"
path = "src/bin/replay.rs"
"""


@pytest.fixture(autouse=True)
def producers(tmp_path, monkeypatch):
    """Fake case tree and tools.COMMANDS; the real ones with SUPERLITE_REAL=1."""
    if REAL:
        return
    root = tmp_path / "cases" / "transfer"
    for d in ("rust/src/bin", "rust/tests", "design"):
        (root / d).mkdir(parents=True)
    (root / "requirements.md").write_text("# requirements\n")
    real = Path(package.__file__).parent / "cases/transfer/case.json"
    shutil.copyfile(real, root / "case.json")
    (root / "rust/Cargo.toml").write_text(FAKE_CARGO)
    (root / "rust/src/lib.rs").write_text(FAKE_LIB)
    (root / "rust/src/store.rs").write_text("pub trait Store {}\n")
    (root / "rust/src/check.rs").write_text("// check\n")
    (root / "rust/src/bin/replay.rs").write_text("fn main() {}\n")
    (root / "rust/tests/witness.rs").write_text("// witness\n")
    for i in range(5):
        (root / f"rust/src/v{i}.rs").write_text(f"// service body {'abcde'[i]}\n")
        (root / f"design/v{i}.md").write_text(f"# design {'abcde'[i]}\n")
    fake = types.ModuleType("tools")
    fake.COMMANDS = {c: f"fake-{c} check {{file}}" for c in TOOL_CONDITIONS}
    monkeypatch.setitem(sys.modules, "tools", fake)
    monkeypatch.setattr(package, "CASES", tmp_path / "cases")


def files(dest):
    return sorted(
        p.relative_to(dest).as_posix() for p in Path(dest).rglob("*") if p.is_file()
    )


def build(tmp_path, track, variant, condition, name="w", seed=7):
    dest = tmp_path / name
    return package.build(track, variant, condition, str(dest), seed), dest


def test_code_workspace_files(tmp_path):
    _, dest = build(tmp_path, "code", "v2", "tla")
    assert files(dest) == [
        "Cargo.toml",
        "requirements.md",
        "src/lib.rs",
        "src/service.rs",
        "src/store.rs",
    ]
    src = package.CASES / "transfer/rust/src/v2.rs"
    assert (dest / "src/service.rs").read_text() == src.read_text()
    lib = (dest / "src/lib.rs").read_text()
    assert re.findall(r"\bmod (\w+)", lib) == ["store", "service"]
    assert "pub struct Request" in lib and "pub enum Outcome" in lib
    assert "fn run" not in lib
    cargo = (dest / "Cargo.toml").read_text()
    assert "[[bin]]" not in cargo and "replay" not in cargo
    assert 'name = "transfer"' in cargo and "serde_json" in cargo


def test_design_workspace_files(tmp_path):
    _, dest = build(tmp_path, "design", "v3", "alloy")
    assert files(dest) == ["design.md", "requirements.md"]
    assert (dest / "design.md").read_text() == (
        package.CASES / "transfer/design/v3.md"
    ).read_text()


@pytest.mark.parametrize("track", ["code", "design"])
def test_no_variant_id_in_workspace_or_prompt(tmp_path, track):
    for i in range(5):
        meta, dest = build(tmp_path, track, f"v{i}", "z3", name=f"w{i}")
        assert not LEAK.search(meta["prompt"])
        for f in files(dest):
            assert not LEAK.search(f) and not LEAK.search((dest / f).read_text()), f


def test_id_is_deterministic_for_seed(tmp_path):
    a, _ = build(tmp_path, "code", "v2", "tla", name="a")
    b, _ = build(tmp_path, "code", "v2", "tla", name="b")
    c, _ = build(tmp_path, "code", "v2", "tla", name="c", seed=8)
    assert a["id"] == b["id"] != c["id"]
    assert re.fullmatch(r"[0-9a-f]{6}", a["id"])
    assert set(a) == {"id", "case", "track", "variant", "condition", "prompt"}
    assert a["case"] == "transfer"
    assert (a["track"], a["variant"], a["condition"]) == ("code", "v2", "tla")


def test_prompt_differs_only_in_tool_block(tmp_path):
    body = (Path(package.__file__).parent / "prompt.txt").read_text()
    for name, text in package.load_case("transfer")["prompt"].items():
        body = body.replace("{" + name + "}", text)
    head, tail = body.split("{tool}")
    blocks = []
    for track in ("code", "design"):
        conditions = TOOL_CONDITIONS + ["read"] + (["test"] if track == "code" else [])
        for c in conditions:
            prompt = build(tmp_path, track, "v1", c, name=f"{track}-{c}")[0]["prompt"]
            assert prompt.startswith(head) and prompt.endswith(tail)
            block = prompt[len(head) : len(prompt) - len(tail)]
            assert 2 <= len(block.strip().splitlines()) <= 3
            blocks.append((c, block))
    assert len(set(blocks)) == 7 == len({b for _, b in blocks})


def test_tool_blocks_carry_the_invocation(tmp_path):
    commands = package.commands()
    for c in TOOL_CONDITIONS:
        prompt = build(tmp_path, "code", "v0", c, name=c)[0]["prompt"]
        assert commands[c].split("{file}")[0] in prompt and "{file}" not in prompt
    z3 = build(tmp_path, "code", "v0", "z3", name="z")[0]["prompt"]
    assert "`sat` means a violation exists" in z3
    assert "cargo test" in build(tmp_path, "code", "v0", "test", name="t")[0]["prompt"]
    assert "requirements.md" in z3 and "verdict.json" in z3


def test_p_and_quint_blocks_match_how_the_tool_is_run(tmp_path):
    p = build(tmp_path, "code", "v0", "p", name="p")[0]["prompt"]
    # P's command changes into the project directory, so it must not be a source file.
    assert (
        "model/Transfer.p" not in p
        and ".pproj" in p
        and "write the model to `model/`" in p
    )
    quint = build(tmp_path, "code", "v0", "quint", name="q")[0]["prompt"]
    assert "`module transfer`" in quint and "`val` `inv`" in quint
    # The grader confirms a test claim only from a failing `cargo test`.
    test = build(tmp_path, "code", "v0", "test", name="t")[0]["prompt"]
    assert "a test that FAILS when the service breaks the property" in test
    assert (
        "`check.cmd` is exactly `cargo test`" in test
        and "for `no_violation`, all tests pass" in test
    )


def test_p_block_changes_into_the_model_directory(tmp_path, monkeypatch):
    monkeypatch.delitem(
        sys.modules, "tools", raising=False
    )  # the real command, not the fake
    prompt = build(tmp_path, "code", "v0", "p")[0]["prompt"]
    assert "cd model/ && " in prompt and "cd model/Transfer.p" not in prompt


def test_checker_blocks_require_running_the_checker(tmp_path):
    for c in TOOL_CONDITIONS:
        prompt = build(tmp_path, "code", "v0", c, name=c)[0]["prompt"]
        assert (
            "must run this checker itself" in prompt
            and "not print a saved result" in prompt
        ), c
    z3 = build(tmp_path, "code", "v0", "z3", name="z")[0]["prompt"]
    assert "exactly one `(check-sat)` and no other result lines" in z3


def test_prompt_states_how_the_grader_reruns_the_check(tmp_path):
    for c in TOOL_CONDITIONS + ["test", "read"]:
        prompt = build(tmp_path, "code", "v0", c, name=c)[0]["prompt"]
        assert (
            "fresh copy of the working folder with a limit of 300 seconds" in prompt
        ), c
        assert "set a fixed seed in the command or in the test" in prompt, c
    p = build(tmp_path, "code", "v0", "p", name="p2")[0]["prompt"]
    assert "`--seed`" in p
    quint = build(tmp_path, "code", "v0", "quint", name="q2")[0]["prompt"]
    # With --seed alone `quint run` tries a single sample.
    assert "`--seed`" in quint and "`--max-samples`" in quint
    test = build(tmp_path, "code", "v0", "test", name="t2")[0]["prompt"]
    assert "do not change `src/` or `Cargo.toml`" in test and "`tests/`" in test


def test_proptest_is_a_dev_dependency_in_every_code_workspace(tmp_path):
    manifests = set()
    for c in TOOL_CONDITIONS + ["test", "read"]:
        _, dest = build(tmp_path, "code", "v0", c, name=c)
        manifests.add((dest / "Cargo.toml").read_text())
    assert len(manifests) == 1
    assert re.search(
        r'^\[dev-dependencies\]\nproptest = "1"$', manifests.pop(), re.MULTILINE
    )


@pytest.mark.parametrize(
    "args,message",
    [
        (("design", "v0", "test"), "test needs track code"),
        (("docs", "v0", "tla"), "unknown track"),
        (("code", "v5", "tla"), "unknown variant"),
        (("code", "v0", "coq"), "unknown condition"),
    ],
)
def test_bad_arguments_raise_and_write_nothing(tmp_path, args, message):
    dest = tmp_path / "w"
    with pytest.raises(ValueError, match=message):
        package.build(*args, str(dest), 1)
    assert not dest.exists()


def test_non_empty_dest_is_refused(tmp_path):
    (tmp_path / "w").mkdir()
    (tmp_path / "w/old.rs").write_text("x")
    with pytest.raises(ValueError, match="not empty"):
        build(tmp_path, "code", "v0", "tla")


@pytest.mark.slow
@pytest.mark.skipif(
    not (package.CASES / "transfer/rust/src/v4.rs").exists()
    or not shutil.which("cargo"),
    reason="rust crate not present",
)
def test_code_workspace_compiles(tmp_path, monkeypatch):
    monkeypatch.setattr(package, "CASES", Path(package.__file__).parent / "cases")
    monkeypatch.setitem(
        sys.modules, "tools", types.SimpleNamespace(COMMANDS={"tla": "tlc {file}"})
    )
    for i in range(5):
        _, dest = build(tmp_path, "code", f"v{i}", "tla", name=f"w{i}")
        (dest / "tests").mkdir()
        (dest / "tests/prop.rs").write_text(
            "use proptest::prelude::*;\nproptest! { #[test] fn t(x in 0..2u8) { prop_assert!(x < 2); } }\n"
        )
        env = dict(os.environ, CARGO_TARGET_DIR=str(tmp_path / "target"))
        p = subprocess.run(
            ["cargo", "check", "--tests"],
            cwd=dest,
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        assert p.returncode == 0, p.stderr[-2000:]
