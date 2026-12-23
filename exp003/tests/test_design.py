import re
from pathlib import Path

DESIGN = Path(__file__).resolve().parents[1] / "cases" / "transfer" / "design"
NAMES = ["v0", "v1", "v2", "v3", "v4"]

# storage operation of each numbered step, per the protocol
KINDS = {
    "v0": ["read", "read", "read", "commit"],
    "v1": ["read", "read", "read", "commit"],
    "v2": ["read", "read", "read", "commit", "commit"],
    "v3": ["read", "read", "read", "commit", "commit"],
    "v4": ["read", "read", "read", "commit"],
}


def text(name):
    return (DESIGN / f"{name}.md").read_text(encoding="utf-8")


def split_protocol(doc):
    m = re.search(r"^## Protocol\n.*?(?=^## )", doc, re.MULTILINE | re.DOTALL)
    assert m, "no ## Protocol section followed by another section"
    return doc[: m.start()] + doc[m.end() :], m.group(0)


def steps(name):
    proto = split_protocol(text(name))[1]
    found = re.findall(r"^(\d+)\. (.*)$", proto, re.MULTILINE)
    assert [int(n) for n, _ in found] == list(range(1, len(found) + 1))
    return [body for _, body in found]


def test_no_leak_words():
    for name in NAMES:
        low = text(name).lower()
        for word in ["bug", "defect", "variant", "incorrect", "wrong", *NAMES]:
            assert word not in low, f"{name}: {word}"


def test_each_storage_step_is_numbered():
    for name in NAMES:
        kinds = []
        for body in steps(name):
            ops = re.findall(r"\*\*(Read|Commit)\*\*", body)
            assert len(ops) == 1 and body.startswith(f"**{ops[0]}**"), f"{name}: {body}"
            kinds.append(ops[0].lower())
        assert kinds == KINDS[name], name


def test_docs_differ_only_in_protocol_section():
    rest = {split_protocol(text(n))[0] for n in NAMES}
    assert len(rest) == 1
    assert len({split_protocol(text(n))[1] for n in NAMES}) == len(NAMES)


def test_title_and_sections():
    for name in NAMES:
        doc = text(name)
        assert doc.startswith("# Transfer protocol design\n")
        assert re.findall(r"^## (.*)$", doc, re.MULTILINE) == [
            "Overview",
            "Storage layout",
            "Protocol",
            "Conflict handling",
        ]


def test_no_step_justifies_its_choice():
    for name in NAMES:
        for body in steps(name):
            assert not re.search(
                r"\b(since|because|safe|safely)\b", body, re.IGNORECASE
            ), f"{name}: {body}"
