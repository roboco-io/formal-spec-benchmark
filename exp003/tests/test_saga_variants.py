"""The saga variants and the explorer CLI, checked against truth.json.

The exhaustive searches that produce truth.json run in `cargo test` (tests/truth.rs).
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

CASE = Path(__file__).resolve().parents[1] / "cases" / "saga"
CRATE = CASE / "rust"
TARGET = Path(os.environ.get("CARGO_TARGET_DIR", CRATE / "target")).resolve()
TRUTH = json.loads((CASE / "truth.json").read_text())
CORRECT = ["c0", "c1"]
DEFECTS = {"s1": "wallet", "s2": "orchestrator", "s3": "orchestrator", "s4": "wallet"}


@pytest.fixture(scope="module")
def binaries():
    subprocess.run(
        ["cargo", "build", "--quiet", "--release", "--bins"]
        + ["--manifest-path", str(CRATE / "Cargo.toml")],
        check=True,
        timeout=600,
        env=dict(os.environ, CARGO_TARGET_DIR=str(TARGET)),
    )
    return TARGET / "release"


def cli(binaries, name, *args):
    return subprocess.run(
        [str(binaries / name), *args],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_truth_lists_all_variants():
    assert sorted(TRUTH) == CORRECT + sorted(DEFECTS)
    for variant, truth in TRUTH.items():
        assert truth["correct"] == (variant in CORRECT)
        assert bool(truth["broken"]) == (variant in DEFECTS)
        assert [(s["payments"], s["depth"]) for s in truth["searches"]] == [
            (1, 10),
            (2, 8),
        ]


@pytest.mark.parametrize("defect", sorted(DEFECTS))
def test_each_defect_witness_replays(binaries, tmp_path, defect):
    truth = TRUTH[defect]
    path = tmp_path / "w.json"
    path.write_text(json.dumps(truth["witness"]))
    assert len(truth["witness"]["steps"]) == truth["witness_length"]
    for variant in [defect, *CORRECT]:
        p = cli(binaries, "replay", "--variant", variant, "--schedule", str(path))
        assert p.returncode == 0, p.stderr
        expected = truth["witness_properties"] if variant == defect else []
        assert json.loads(p.stdout)["violations"] == expected, variant


@pytest.mark.parametrize("variant", ["c1", *sorted(DEFECTS)])
def test_defect_files_differ_from_c0_only_in_one_service_file(variant):
    def read(v, service):
        return (CRATE / "variants" / v / f"{service}.rs").read_bytes()

    differing = [
        service
        for service in ["orchestrator", "wallet", "merchant"]
        if read(variant, service) != read("c0", service)
    ]
    assert differing == [DEFECTS.get(variant, "orchestrator")]


def test_shipped_sources_have_no_telling_words():
    telling = re.compile(r"\b(bug|defect|variant|replay|explor|violat|propert|test)")
    paths = [CRATE / "src" / "sim.rs", CRATE / "src" / "engine.rs"]
    paths += sorted((CRATE / "variants").glob("*/*.rs"))
    assert len(paths) == 20
    for path in paths:
        text = path.read_text().lower()
        assert not telling.search(text), path


def test_explore_cli_reports_a_shortest_violation(binaries):
    args = ["--variant", "s1", "--payments", "1", "--depth", "12"]
    p = cli(binaries, "explore", *args)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["states"] > 1
    assert out["violation"] == {
        "properties": TRUTH["s1"]["witness_properties"],
        "steps": TRUTH["s1"]["witness"]["steps"],
    }


def test_explore_cli_without_violation(binaries):
    args = ["--variant", "c0", "--payments", "1", "--depth", "6"]
    p = cli(binaries, "explore", *args)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["violation"] is None and out["states"] > 100


@pytest.mark.parametrize(
    "args",
    [
        ["--variant", "zz", "--payments", "1", "--depth", "2"],
        ["--variant", "c0", "--payments", "4", "--depth", "2"],
        ["--variant", "c0"],
    ],
)
def test_explore_cli_rejects_bad_arguments(binaries, args):
    p = cli(binaries, "explore", *args)
    assert p.returncode == 1 and p.stderr and not p.stdout
