import difflib
import re
from pathlib import Path

DESIGN = Path(__file__).resolve().parents[1] / "cases" / "saga" / "design"
NAMES = ["c0", "c1", "s1", "s2", "s3", "s4"]

NONTERMINAL = ["Reserving", "Crediting", "Capturing", "Voiding", "Cancelling"]
TERMINAL = ["Done", "Failed", "Cancelled", "Inconsistent"]
EVENTS = [
    "start",
    "Reserved",
    "ReserveRejected",
    "Credited",
    "CreditRejected",
    "Captured",
    "Voided",
    "Cancelled",
    "CancelRejected",
]
LOW = "no record, available balance below the amount"
ENOUGH = "no record, available balance at least the amount"
WALLET = {
    *(("Reserve", r) for r in [ENOUGH, LOW]),
    *(("Reserve", r) for r in ["Held", "Rejected", "Cancelled", "Captured"]),
    *(
        (m, r)
        for m in ["Capture", "Cancel"]
        for r in ["no record", "Held", "Rejected", "Cancelled", "Captured"]
    ),
}
MERCHANT = {
    (m, r) for m in ["Credit", "Void"] for r in ["no record", "Credited", "Voided"]
}

# heading of the changed section and the changed line, per document
CHANGES = {
    "c1": (
        "Order of writing and sending",
        (
            "Every handler of the orchestrator sends its message first and writes the "
            "new state afterwards."
        ),
    ),
    "s1": ("Wallet service", "| `Cancel` | no record | nothing | `Cancelled` |"),
    "s2": (
        "Event handling",
        "| `Credited` | `Crediting`, `Voiding` | `Capturing` | `Capture` to wallet |",
    ),
    "s3": ("Restart rules", "| `Capturing` | `Voiding` | `Void` to merchant |"),
    "s4": (
        "Wallet service",
        f"| `Reserve` | {LOW} | nothing | `ReserveRejected` |",
    ),
}


def text(name):
    return (DESIGN / f"{name}.md").read_text(encoding="utf-8")


def section(doc, title):
    m = re.search(
        rf"^##+ {re.escape(title)}\n(.*?)(?=^##|\Z)", doc, re.MULTILINE | re.DOTALL
    )
    assert m, title
    return m.group(1)


def rows(doc, title):
    lines = [x for x in section(doc, title).splitlines() if x.startswith("|")]
    return [
        [c.strip().replace("`", "") for c in x.strip("|").split("|")] for x in lines
    ][2:]


def test_no_leak_words():
    for name in NAMES:
        low = text(name).lower()
        for word in ["bug", "defect", "variant", "incorrect", "wrong", "mutant"]:
            assert word not in low, f"{name}: {word}"
        for ident in NAMES:
            assert not re.search(rf"\b{ident}\b", low), f"{name}: {ident}"


def test_every_event_state_pair_is_specified():
    for name in NAMES:
        doc = text(name)
        pairs = []
        for event, states, new, _ in rows(doc, "Event handling"):
            assert new in NONTERMINAL + TERMINAL, f"{name}: {new}"
            pairs += [(event, s) for s in states.split(", ")]
        assert len(pairs) == len(set(pairs)), name
        assert {e for e, _ in pairs} == set(EVENTS), name
        assert {s for _, s in pairs} <= {"none", *NONTERMINAL}, name
        assert (
            "Every pair of event and state that the table does not list is ignored"
            in doc
        )
        for title in ["Timeout rules", "Restart rules"]:
            assert [r[0] for r in rows(doc, title)] == NONTERMINAL, f"{name}: {title}"
        for title, expected in [
            ("Wallet service", WALLET),
            ("Merchant service", MERCHANT),
        ]:
            keys = [(r[0], r[1]) for r in rows(doc, title)]
            if name == "s4":  # this wallet has no Rejected record
                expected = {k for k in expected if k[1] != "Rejected"}
            assert len(keys) == len(expected) and set(keys) == expected, (
                f"{name}: {title}"
            )


def test_docs_differ_only_where_the_variant_table_says():
    base = text("c0").splitlines()
    for name, (title, line) in CHANGES.items():
        other = text(name).splitlines()
        expected = base
        if name == "s4":  # test_s4_names_no_record_that_it_never_writes covers these
            expected = [
                x.replace("`Rejected`, `Cancelled`", "`Cancelled`")
                for x in base
                if not re.match(r"\| `\w+` \| `Rejected` \|", x)
            ]
        ops = [
            op
            for op in difflib.SequenceMatcher(
                None, expected, other, False
            ).get_opcodes()
            if op[0] != "equal"
        ]
        assert len(ops) == 1, f"{name}: {ops}"
        tag, i1, i2, j1, j2 = ops[0]
        assert (tag, i2 - i1, j2 - j1) == ("replace", 1, 1), f"{name}: {ops}"
        assert other[j1] == line, name
        heading = next(x for x in reversed(expected[:i1]) if x.startswith("##"))
        assert heading.lstrip("# ") == title, name


def test_title_and_sections():
    for name in NAMES:
        doc = text(name)
        assert doc.startswith("# Payment saga design\n")
        assert re.findall(r"^## (.*)$", doc, re.MULTILINE) == [
            "Overview",
            "Orchestrator",
            "Wallet service",
            "Merchant service",
            "Failure handling",
        ]


def test_s4_names_no_record_that_it_never_writes():
    code = (DESIGN.parent / "rust/variants/s4/wallet.rs").read_text(encoding="utf-8")
    assert "Record::Rejected" not in code
    assert "`Rejected`" not in text("s4")
    assert "`Rejected`" in text("c0")
