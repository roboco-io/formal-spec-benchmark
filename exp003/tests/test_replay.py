"""The replay CLI: deterministic scheduling, property checks and schedule validation."""

import json
import os
import subprocess
from pathlib import Path

import pytest

CRATE = Path(__file__).resolve().parents[1] / "cases" / "transfer" / "rust"
TARGET = Path(os.environ.get("CARGO_TARGET_DIR", CRATE / "target")).resolve()


@pytest.fixture(scope="module")
def binary():
    subprocess.run(
        [
            "cargo",
            "build",
            "--quiet",
            "--manifest-path",
            str(CRATE / "Cargo.toml"),
            "--bin",
            "replay",
        ],
        check=True,
        timeout=600,
        env=dict(os.environ, CARGO_TARGET_DIR=str(TARGET)),
    )
    return TARGET / "debug" / "replay"


@pytest.fixture
def replay(binary, tmp_path):
    def call(schedule, variant="v0"):
        path = tmp_path / "s.json"
        path.write_text(schedule if isinstance(schedule, str) else json.dumps(schedule))
        return subprocess.run(
            [str(binary), "--variant", variant, "--schedule", str(path)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    return call


def request(id, key="k1", source="A", dest="B", amount=70):
    return {"id": id, "key": key, "from": source, "to": dest, "amount": amount}


def schedule(requests, steps=(), initial=None):
    return {
        "initial": initial or {"A": 100, "B": 0},
        "requests": list(requests),
        "steps": list(steps),
    }


def report(p):
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


UNCHANGED = {"A": 100, "B": 0}
MOVED = {"A": 30, "B": 70}


def test_step_grants_exactly_one_op(replay):
    # A lone transfer is three reads and one commit.
    for steps in range(4):
        r = report(
            replay(schedule([request("r1")], ["r1"] * steps + [{"crash": "r1"}]))
        )
        assert (r["balances"], r["outcomes"]) == (UNCHANGED, {"r1": "crashed"}), steps
    r = report(replay(schedule([request("r1")], ["r1"] * 4 + [{"crash": "r1"}])))
    assert (r["balances"], r["outcomes"]) == (MOVED, {"r1": "applied"})


def test_conflicting_commit_is_one_op(replay):
    requests = [request("r1"), request("r2", key="k2", amount=10)]
    start = ["r1"] * 3 + ["r2"] * 3 + ["r1", "r2"]  # the last step is a conflict
    r = report(replay(schedule(requests, start + ["r2"] * 3 + [{"crash": "r2"}])))
    assert r["outcomes"] == {"r1": "applied", "r2": "crashed"}
    r = report(replay(schedule(requests, start + ["r2"] * 4 + [{"crash": "r2"}])))
    assert r["outcomes"] == {"r1": "applied", "r2": "applied"}
    assert r["balances"] == {"A": 20, "B": 80}
    assert r["violations"] == []


def test_crash_stops_request(replay):
    steps = ["r1", "r1", {"crash": "r1"}, "r1", "r1", "r1", {"crash": "r1"}]
    p = replay(schedule([request("r1")], steps))
    assert report(p) == {
        "violations": [],
        "balances": UNCHANGED,
        "outcomes": {"r1": "crashed"},
    }
    assert p.stderr == ""


def test_unfinished_run_in_request_order(replay):
    a, b = request("r1", key="k1"), request("r2", key="k2")
    assert report(replay(schedule([a, b])))["outcomes"] == {
        "r1": "applied",
        "r2": "rejected",
    }
    assert report(replay(schedule([b, a])))["outcomes"] == {
        "r2": "applied",
        "r1": "rejected",
    }


def test_correct_transfer_output(replay):
    p = replay(schedule([request("r1")]))
    assert (
        p.stdout.strip()
        == '{"violations":[],"balances":{"A":30,"B":70},"outcomes":{"r1":"applied"}}'
    )


def test_same_key_applies_once(replay):
    r = report(replay(schedule([request("r1"), request("r2")])))
    assert r == {
        "violations": [],
        "balances": MOVED,
        "outcomes": {"r1": "applied", "r2": "applied"},
    }


def test_same_input_same_output_100_times(replay):
    s = schedule(
        [
            request("r1"),
            request("r2"),
            request("r3", key="k3", source="B", dest="A", amount=5),
        ],
        ["r2", "r1", "r3", "r2", "r1", "r3", "r2", "r1", {"crash": "r3"}, "r1", "r2"],
    )
    first = replay(s)
    assert first.returncode == 0, first.stderr
    assert all(replay(s).stdout == first.stdout for _ in range(100))


def invalid(p, reason):
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert p.stderr.startswith("invalid schedule: ") and reason in p.stderr, p.stderr
    assert p.stdout == ""


@pytest.mark.parametrize("other", [{"amount": 10}, {"source": "C"}, {"dest": "C"}])
def test_same_key_different_amount_is_invalid(replay, other):
    s = schedule(
        [request("r1"), request("r2", **other)], initial={"A": 100, "B": 0, "C": 0}
    )
    invalid(replay(s), "key k1")


def test_more_than_4_requests_is_invalid(replay):
    s = schedule([request(f"r{i}") for i in range(5)])
    invalid(replay(s), "at most 4 requests")


@pytest.mark.parametrize(
    "bad,reason",
    [
        (schedule([], initial={n: 1 for n in "ABCDE"}), "at most 4 accounts"),
        (schedule([], initial={"A": -1, "B": 0}), "balance"),
        (schedule([], initial={"A": 2**62, "B": 0}), "balance"),
        (schedule([request("r1", amount=0)]), "amount"),
        (schedule([request("r1", amount=-5)]), "amount"),
        (schedule([request("r1", dest="A")]), "differ"),
        (schedule([request("r1", dest="Z")]), "unknown account"),
        (schedule([request("r1"), request("r1", key="k2")]), "duplicate request id"),
        (schedule([request("r1")], ["r9"]), "unknown request"),
        (schedule([request("r1")], [{"crash": "r9"}]), "unknown request"),
        ("{not json", ""),
        ({"initial": {}}, "missing field"),
    ],
)
def test_bad_schedule_is_invalid(replay, bad, reason):
    invalid(replay(bad), reason)


def test_unknown_variant_exit_2(replay):
    p = replay(schedule([request("r1")]), variant="v9")
    assert p.returncode == 2
    assert p.stderr.strip() == "unknown variant: v9"


def test_usage_error_is_not_a_schedule_error(binary):
    p = subprocess.run(
        [str(binary), "--variant", "v0"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert p.returncode == 1 and "usage:" in p.stderr


def test_lost_credit_reports_both_conservation_properties(replay):
    p = replay(schedule([request("r1")], ["r1"] * 4 + [{"crash": "r1"}]), variant="v3")
    assert report(p) == {
        "violations": ["P2", "P3"],
        "balances": {"A": 30, "B": 0},
        "outcomes": {"r1": "crashed"},
    }


def test_rejection_stops_after_the_source_read(replay):
    s = schedule([request("r1", amount=200)], ["r1", "r1", {"crash": "r1"}])
    assert report(replay(s))["outcomes"] == {"r1": "rejected"}
