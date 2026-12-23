"""The service witness tests, run through cargo."""

import subprocess
from pathlib import Path

MANIFEST = (
    Path(__file__).resolve().parents[1] / "cases" / "transfer" / "rust" / "Cargo.toml"
)

NAMED = [
    "witness_v1_breaks_p1",
    "witness_v2_breaks_p3",
    "witness_v3_breaks_p2",
    "witness_v4_breaks_p2",
    "v0_survives_random_schedules",
    "each_defect_needs_its_trigger",
    "each_variant_is_clean_when_sequential",
    "each_variant_breaks_only_its_properties",
]


def test_witness_suite():
    p = subprocess.run(
        [
            "cargo",
            "test",
            "--release",
            "--manifest-path",
            str(MANIFEST),
            "--test",
            "witness",
        ],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert p.returncode == 0, p.stdout[-3000:] + p.stderr[-2000:]
    for name in NAMED:
        assert f"test {name} ... ok" in p.stdout, name


def test_services_have_no_leftover_bindings():
    """A read bound to `_` looks like an edit and would single one service out."""
    for path in sorted((MANIFEST.parent / "src").glob("v?.rs")):
        assert "Some(_)" not in path.read_text(), path.name
