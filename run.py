import itertools
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parent
names = ["count", "identified", "change", "activity"]
domain = list(itertools.product([1, 2], [False, True], [False, True], [False, True]))


def fails(row, bug, full):
    n, i, c, a = row
    rules = [(n == 2, 1), (not i, 2), (c and a, 3), (True, 0)]
    expected = next(v for match, v in rules if match)
    if bug == 1:
        rules[0] = (True, 1)
    if bug == 2:
        rules[0], rules[1] = rules[1], rules[0]
    if bug == 3:
        del rules[2]
    actual = next(v for match, v in rules if match)
    return actual != expected and (full or actual == 0)


def check(folder, bug, full, tool):
    if tool == "tlc":
        (folder / "Account.tla").write_bytes((root / "Account.tla").read_bytes())
        (folder / "Account.cfg").write_text(
            f"CONSTANTS Bug = {bug} Full = {str(full).upper()}\nINIT Init\nNEXT Next\nINVARIANT Check\n"
        )
        cmd = ["tlc", "Account"]
    else:
        spec = (
            f"(define-fun bug () Int {bug})\n(define-fun full () Bool {str(full).lower()})\n"
            + (root / "account.smt2").read_text().replace("(set-logic QF_LIA)", "")
        )
        path = folder / "test.smt2"
        path.write_text("(set-logic QF_LIA)\n" + spec)
        cmd = [
            "uv",
            "run",
            "--no-project",
            "--with",
            "z3-solver==5.5.0",
            "z3",
            str(path),
        ]

    def execute():
        return subprocess.run(
            cmd, check=False, cwd=folder, text=True, capture_output=True, timeout=60
        )

    p = execute()
    out = p.stdout.strip()
    if tool == "tlc":
        if (
            p.returncode == 0
            and "No error has been found" in out
            and "16 distinct states" in out
        ):
            return None
        if "Invariant Check is violated" not in out:
            raise RuntimeError(out + p.stderr)
    elif p.returncode == 0 and out == "unsat":
        return None
    elif p.returncode == 0 and out == "sat":
        path.write_text(
            path.read_text() + "(get-value (count identified change activity))\n"
        )
        out = execute().stdout
    else:
        raise RuntimeError(out + p.stderr)
    values = dict(re.findall(r"(\w+)\s+(?:= )?(true|false|[12])\b", out.lower()))
    return tuple(int(values[k]) if k == "count" else values[k] == "true" for k in names)


print("scope,bug,violations,tool,witness")
for full, bug, tool in itertools.product([False, True], range(4), ["tlc", "z3"]):
    bad = [r for r in domain if fails(r, bug, full)]
    with TemporaryDirectory() as tmp:
        row = check(Path(tmp), bug, full, tool)
    if (row is None and bad) or (row is not None and row not in bad):
        raise ValueError((tool, full, bug, row, bad))
    print(
        "full" if full else "safe",
        bug,
        len(bad),
        tool,
        " ".join(map(str, row)) if row else "-",
        sep=",",
    )
