import itertools
import re
import subprocess
import tempfile
from pathlib import Path

from generate import ops

names = [
    "n",
    "idOk",
    "change",
    "trade",
    "dividend",
    "withholding",
    "proportional",
    "transfer",
    "matched",
    "paid",
    "refund",
]
domains = [range(1, 4)] + [[False, True]] * 8 + [range(3)] * 2
rows = list(itertools.product(*domains))


def oracle(
    n, identity, change, trade, dividend, tax, prop, transfer, matched, paid, refund
):
    conditions = [
        n != 1,
        not identity,
        change and (trade or dividend),
        dividend and not tax,
        dividend and tax and not prop,
        transfer and not matched,
        (not tax and paid != 0) or refund > paid,
        True,
    ]
    return (conditions.index(True) + 1) % 8


def evaluate(lang, expr, work):
    if lang == "smt":
        params = " ".join(
            f"({k} {'Bool' if i in range(1, 9) else 'Int'})"
            for i, k in enumerate(names)
        )
        src = f"(define-fun score ({params}) Int {expr})\n"
        src += "".join(
            "(simplify (score " + " ".join(map(str, r)).lower() + "))\n" for r in rows
        )
        cmd = ["uv", "run", "--no-project", "--with", "z3-solver==5.5.0", "z3", "-in"]
    else:
        args = ", ".join(names)
        init = " /\\ ".join(
            k + " \\in " + d
            for k, d in zip(names, ["1..3"] + ["BOOLEAN"] * 8 + ["0..2"] * 2)
        )
        src = None
        (work / "Grade.tla").write_text(f"""---- MODULE Grade ----
EXTENDS Naturals, TLC
VARIABLES {args}
Init == {init}
Next == UNCHANGED <<{args}>>
Score == {expr}
Log == PrintT(<<{args}, Score>>)
====
""")
        (work / "Grade.cfg").write_text("INIT Init\nNEXT Next\nINVARIANT Log\n")
        cmd = ["tlc", "Grade"]
    p = subprocess.run(
        cmd,
        check=False,
        cwd=work,
        text=True,
        input=src,
        capture_output=True,
        timeout=60,
    )
    if p.returncode:
        if "Error:" in p.stdout or "(error " in p.stdout:
            return None
        raise RuntimeError(p.stderr[-500:] + p.stdout[-300:])
    if lang == "smt":
        return list(map(int, p.stdout.splitlines()))
    table = {}
    for record in re.findall(r"<<([^<>]+)>>", p.stdout):
        if record.count(",") != len(names):
            continue
        *key, value = record.split(", ")
        table[tuple(key)] = int(value)
    return [table[tuple(str(x).upper() for x in row)] for row in rows]


def check(lang, expr):
    tokens = re.findall(r"[a-zA-Z]+|[0-9]+|>=|<=|/\\|\\/|\S", expr)
    allowed = set(names + ops[lang][1].split() + ["(", ")"])
    if len(tokens) > 1000 or any(
        x not in allowed and not x.isdecimal() for x in tokens
    ):
        return "Invalid output vocabulary. Follow the expression format."
    with tempfile.TemporaryDirectory() as tmp:
        actual = evaluate(lang, expr, Path(tmp))
    if actual is None:
        return "Expression failed to parse, type check or evaluate."
    if len(actual) != len(rows):
        raise RuntimeError("Incomplete evaluation")
    bad = [(r, v) for r, v in zip(rows, actual) if v != oracle(*r)]
    if not bad:
        return "PASS"
    r, v = bad[0]
    return f"{len(bad)} mismatches. Example {r} expected {oracle(*r)}, got {v}"
