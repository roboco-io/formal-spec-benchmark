"""The saga replay CLI: step semantics, the drain rule and schedule validation."""

import json
import os
import subprocess
from pathlib import Path

import pytest

CRATE = Path(__file__).resolve().parents[1] / "cases" / "saga" / "rust"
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
    def call(schedule, variant="c0"):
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


def payment(id="p1", payer="alice", merchant="shop", amount=40):
    return {"id": id, "payer": payer, "merchant": merchant, "amount": amount}


def schedule(steps=(), payments=None, wallets=None, merchants=None):
    return {
        "initial": {
            "wallets": wallets or {"alice": 100},
            "merchants": merchants or {"shop": 0},
        },
        "payments": payments or [payment()],
        "steps": list(steps),
    }


START = {"start": "p1"}


def msg(action, to, type, payment="p1"):
    return {action: {"to": to, "type": type, "payment": payment}}


def report(p):
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_completed_payment_output(replay):
    p = replay(schedule([START]))
    assert p.stdout.strip() == (
        '{"violations":[],"skipped_steps":0,'
        '"wallets":{"alice":{"available":60,"holds":0}},'
        '"merchants":{"shop":40},"payments":{"p1":"Done"}}'
    )


def test_payment_above_balance_is_not_completed(replay):
    r = report(replay(schedule([START], payments=[payment(amount=101)])))
    assert r["payments"] == {"p1": "Failed"}
    assert r["wallets"] == {"alice": {"available": 100, "holds": 0}}
    assert r["violations"] == []


def test_handling_is_atomic_and_one_per_step(replay):
    early = msg("deliver", "merchant", "Credit")
    steps = [
        START,
        msg("deliver", "orchestrator", "Reserved"),  # skipped
        msg("deliver", "wallet", "Reserve"),
        early,  # skipped: the reply to Reserve is not handled yet
        msg("deliver", "orchestrator", "Reserved"),
        early,
        msg("deliver", "orchestrator", "Credited"),
    ]
    r = report(replay(schedule(steps)))
    assert r["skipped_steps"] == 2
    assert r["payments"] == {"p1": "Done"}


def test_duplicate_keeps_message_in_flight(replay):
    deliver = msg("deliver", "wallet", "Reserve")
    steps = [START, msg("duplicate", "wallet", "Reserve"), deliver, deliver]
    r = report(replay(schedule(steps)))
    assert r["skipped_steps"] == 1
    assert r["violations"] == []
    assert r["wallets"]["alice"] == {"available": 60, "holds": 0}


def test_drop_removes_message_without_handling(replay):
    steps = [
        START,
        msg("drop", "wallet", "Reserve"),
        msg("deliver", "wallet", "Reserve"),
    ]
    r = report(replay(schedule(steps)))
    assert r["skipped_steps"] == 1
    assert r["payments"] == {"p1": "Cancelled"}


def test_inapplicable_step_is_skipped_and_counted(replay):
    steps = [
        {"timeout": "p1"},  # not armed
        START,
        START,  # already started
        msg("deliver", "merchant", "Void"),  # no such message
        msg("deliver", "merchant", "Reserve"),  # wrong receiver
    ]
    r = report(replay(schedule(steps)))
    assert r["skipped_steps"] == 4
    assert r["payments"] == {"p1": "Done"}


@pytest.mark.parametrize(
    "step",
    [{"start": "p9"}, {"timeout": "p9"}]
    + [msg(a, "wallet", "Reserve", "p9") for a in ("deliver", "duplicate", "drop")],
)
def test_step_naming_unknown_payment_is_skipped(replay, step):
    r = report(replay(schedule([START, step])))
    assert r["skipped_steps"] == 1
    assert r["payments"] == {"p1": "Done"}


def test_unstarted_payment_is_not_listed(replay):
    r = report(replay(schedule([])))
    assert r["payments"] == {}
    assert r["violations"] == []


def test_drain_delivers_oldest_then_fires_first_timer(replay):
    payments = [payment("p1"), payment("p2")]
    steps = [{"start": "p2"}, {"start": "p1"}]
    r = report(replay(schedule(steps, payments, wallets={"alice": 60})))
    assert r["payments"] == {"p1": "Failed", "p2": "Done"}
    steps = [START, msg("drop", "wallet", "Reserve")]
    assert report(replay(schedule(steps)))["payments"] == {"p1": "Cancelled"}


def test_crash_drops_timers_and_runs_restart(replay):
    steps = [START, msg("deliver", "wallet", "Reserve"), {"crash": "orchestrator"}]
    r = report(replay(schedule(steps)))
    assert r["payments"] == {"p1": "Cancelled"}
    assert r["wallets"]["alice"] == {"available": 100, "holds": 0}
    for service in ("wallet", "merchant"):
        r = report(replay(schedule([START, {"crash": service}, {"timeout": "p1"}])))
        assert r["skipped_steps"] == 0, service


def invalid(p, reason):
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert p.stderr.startswith("invalid schedule: ") and reason in p.stderr, p.stderr
    assert p.stdout == ""


@pytest.mark.parametrize(
    "bad,reason",
    [
        (schedule(wallets={"a": 1, "alice": 1, "c": 1}), "at most 2 payers"),
        (schedule(merchants={"a": 1, "shop": 1, "c": 1}), "at most 2 merchants"),
        (schedule(payments=[payment(f"p{i}") for i in range(4)]), "at most 3 payments"),
        (schedule([START] * 61), "at most 60 steps"),
        (schedule(payments=[payment(amount=0)]), "amount"),
        (schedule(payments=[payment(amount=-1)]), "amount"),
        (schedule(payments=[payment(amount=2**62)]), "amount"),
        (schedule(wallets={"alice": -1}), "balance"),
        (schedule(merchants={"shop": 2**62}), "balance"),
        (schedule(payments=[payment(payer="bob")]), "unknown payer"),
        (schedule(payments=[payment(merchant="x")]), "unknown merchant"),
        (schedule(payments=[payment(), payment()]), "duplicate payment id"),
        (schedule([msg("deliver", "wallet", "Refund")]), "unknown variant"),
        (schedule([{"crash": "client"}]), "unknown variant"),
        (schedule([msg("drop", "client", "Reserve")]), "unknown variant"),
        (schedule([{"pause": "p1"}]), "unknown variant"),
        ("{not json", ""),
        ({"initial": {"wallets": {}, "merchants": {}}}, "missing field"),
    ],
)
def test_invalid_schedule_exit_2(replay, bad, reason):
    invalid(replay(bad), reason)


def test_60_steps_are_allowed(replay):
    assert report(replay(schedule([START] * 60)))["skipped_steps"] == 59


def test_unknown_variant_exit_2(replay):
    p = replay(schedule(), variant="zz")
    assert p.returncode == 2
    assert p.stderr.strip() == "unknown variant: zz"


def test_usage_error_is_not_a_schedule_error(binary):
    p = subprocess.run(
        [str(binary), "--variant", "c0"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert p.returncode == 1 and "usage:" in p.stderr


def test_run_is_deterministic(replay):
    s = schedule(
        [
            START,
            {"start": "p2"},
            msg("duplicate", "wallet", "Reserve"),
            {"timeout": "p1"},
            {"crash": "orchestrator"},
            msg("deliver", "wallet", "Cancel", "p2"),
        ],
        [payment("p1"), payment("p2")],
        wallets={"alice": 60},
    )
    first = replay(s)
    assert first.returncode == 0, first.stderr
    assert all(replay(s).stdout == first.stdout for _ in range(100))
