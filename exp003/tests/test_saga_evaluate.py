"""The build-track evaluator: functional checks, search and random walks."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow

CASE = Path(__file__).resolve().parents[1] / "cases" / "saga"
CRATE = CASE / "rust"
SKELETON = CASE / "skeleton"
TARGET = Path(os.environ.get("CARGO_TARGET_DIR", CRATE / "target")).resolve()
TRUTH = json.loads((CASE / "truth.json").read_text())
SERVICES = ["orchestrator", "wallet", "merchant"]
BOUNDS = {
    "one_payment_depth": 10,
    "two_payment_depth": 8,
    "walks": 300,
    "state_cap": 3_000_000,
}


def evaluate(crate, target, *args):
    """Evaluates at the default bounds."""
    report = evaluate_with_bounds(crate, target, *args)
    assert report["bounds"] == BOUNDS
    return report


def evaluate_with_bounds(crate, target, *args):
    p = subprocess.run(
        ["cargo", "run", "--quiet", "--release", "--bin", "evaluate"]
        + ["--manifest-path", str(crate / "Cargo.toml"), *args],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
        env=dict(os.environ, CARGO_TARGET_DIR=str(target)),
    )
    assert p.returncode == 0, p.stderr
    report = json.loads(p.stdout)
    keys = ["functional", "panic", "violation", "bounds", "states", "bounds_reached"]
    assert list(report) == keys
    return report


@pytest.fixture(scope="module")
def submit(tmp_path_factory):
    """Evaluates three service files in a copy of the crate."""
    crate = tmp_path_factory.mktemp("copy") / "rust"
    shutil.copytree(CRATE, crate, ignore=shutil.ignore_patterns("target", "submitted"))
    folder = crate / "variants" / "submitted"
    folder.mkdir()

    def run(source, **replaced):
        for service in SERVICES:
            text = replaced.get(service) or (source / f"{service}.rs").read_text()
            (folder / f"{service}.rs").write_text(text)
        return evaluate(crate, TARGET / "submitted", "--features", "submitted")

    return run


@pytest.mark.parametrize("variant", ["c0", "c1"])
def test_correct_variant_passes(variant):
    report = evaluate(CRATE, TARGET, "--", "--variant", variant)
    assert report["functional"] == {"passed": True, "failures": []}
    assert report["panic"] is None and report["violation"] is None
    assert report["bounds_reached"] is True
    searches = TRUTH[variant]["searches"]
    assert report["states"] == sum(s["states"] for s in searches)


@pytest.mark.parametrize("variant", ["s1", "s2", "s3", "s4"])
def test_defect_is_found(variant):
    report = evaluate(CRATE, TARGET, "--", "--variant", variant)
    assert report["functional"] == {"passed": True, "failures": []}
    assert report["panic"] is None
    violation = report["violation"]
    assert violation["properties"] == TRUTH[variant]["witness_properties"]
    assert violation["length"] == TRUTH[variant]["witness_length"]
    assert violation["length"] == len(violation["steps"])
    assert violation["found_by"] == ("explore-2p" if variant == "s4" else "explore-1p")


def test_skeleton_fails_the_functional_checks(submit):
    report = submit(SKELETON)
    assert report["functional"] == {
        "passed": False,
        "failures": [
            "completes_when_funded",
            "both_complete_when_both_fit",
            "one_completes_when_only_one_fits",
        ],
    }
    assert report["panic"] is None


def test_panic_is_reported(submit):
    c0 = CRATE / "variants" / "c0"
    head = "fn on_message(&mut self, message: &Message, ctx: &mut Context) {"
    text = (c0 / "wallet.rs").read_text()
    assert head in text
    report = submit(c0, wallet=text.replace(head, head + ' panic!("boom");'))
    assert report["panic"] == "boom"
    assert report["functional"]["passed"] is False
    assert report["violation"] is None and report["bounds_reached"] is False


def test_wallet_that_completes_nothing_fails(submit):
    c0 = CRATE / "variants" / "c0"
    text = (c0 / "wallet.rs").read_text()
    head = "Some(balance) if *balance >= payment.amount"
    assert head in text
    report = submit(c0, wallet=text.replace(head, head + " && false"))
    assert report["functional"]["passed"] is False
    assert "completes_when_funded" in report["functional"]["failures"]
    assert report["panic"] is None


def test_workspace_manifest_does_not_name_the_feature():
    sys.path.insert(0, str(CASE.parents[1]))
    import package

    assert "submitted" not in package.manifest((CRATE / "Cargo.toml").read_text())


def options(variant, *args):
    return evaluate_with_bounds(CRATE, TARGET, "--", "--variant", variant, *args)


def test_default_values_as_options_change_nothing():
    spelled = "--walks 300 --walk-steps 60 --walk-payments 3 --seed 1"
    spelled += " --depth1 10 --depth2 8 --state-cap 3000000"
    assert options("s2", *spelled.split()) == options("s2")


@pytest.mark.parametrize("variant", ["s1", "s2", "s3", "s4"])
def test_walks_alone_find_each_defect(variant):
    report = options(variant, "--depth1", "0", "--depth2", "0", "--walks", "200000")
    violation = report["violation"]
    assert violation["found_by"] == "walk"
    assert set(violation["properties"]) <= set(TRUTH[variant]["broken"])
    assert report["bounds"]["walks"] == 200000


@pytest.mark.parametrize("seed", ["1", "2"])
def test_long_mixed_walks_pass_c0(seed):
    args = "--depth1 0 --depth2 0 --walks 30000 --walk-payments 3 --seed"
    report = options("c0", *args.split(), seed)
    assert report["violation"] is None and report["panic"] is None


def test_state_cap_is_reported():
    report = options("c0", "--state-cap", "1000", "--walks", "0")
    assert report["bounds_reached"] is False
    assert report["bounds"]["state_cap"] == 1000 and report["states"] == 2000


@pytest.mark.parametrize("args", [["--walks"], ["--walks", "x"], ["--nope", "1"]])
def test_bad_options_are_refused(args):
    p = subprocess.run(
        ["cargo", "run", "--quiet", "--release", "--bin", "evaluate"]
        + ["--manifest-path", str(CRATE / "Cargo.toml"), "--", *args],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
        env=dict(os.environ, CARGO_TARGET_DIR=str(TARGET)),
    )
    assert p.returncode == 1 and "usage:" in p.stderr and not p.stdout
