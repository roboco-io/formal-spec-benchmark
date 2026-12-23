"""Checker invocations for each condition and the test for "the tool found a violation"."""

import os
import re
import shlex
import subprocess
from itertools import pairwise

# Paths are literal absolute strings in COMMANDS: the grader allows only those it finds there.
_HOME = os.path.expanduser("~")
_ALLOY = f"java -jar {_HOME}/.local/share/alloy/alloy.jar"
_P = f"{_HOME}/.dotnet/tools/p"
# P targets .NET 8; let it run on the newer runtime of the Homebrew install.
_DOTNET = "export DOTNET_ROOT=/opt/homebrew/opt/dotnet/libexec DOTNET_ROLL_FORWARD=LatestMajor"

# Substitute {file} with a shell-quoted absolute path. No other braces: these are str.format templates.
COMMANDS = {
    # {file}: the .tla file; its .cfg has the same name and sits beside it.
    "tla": 'tlc -cleanup -metadir "$(mktemp -d)" {file}',
    # {file}: the project directory holding the .pproj and .p files.
    "p": f"cd {{file}} && {_DOTNET} && {_P} compile && {_P} check -i 1000",
    # {file}: the .als file; only `check` commands count as violations.
    "alloy": f'{_ALLOY} exec -c "*" -f -o "$(mktemp -d)" {{file}}',
    # {file}: the .qnt file; the property must be a val named inv.
    "quint": "quint run {file} --invariant=inv",
    # {file}: the .smt2 file; sat means a violation exists.
    "z3": "z3 {file}",
}

_FOUND = {
    "tla": r"^Error: (Invariant .+ is violated|Action property .+ is violated"
    r"|Temporal properties were violated|.+ evaluated to FALSE)",
    "p": r"\bFound [1-9]\d* bugs?\.",
    "alloy": r"^\d+\. check .*\bSAT\b",
    "quint": r"^\[violation\]",
}


# The executable or jar of COMMANDS[condition]; a check.cmd must name it.
_CHECKERS = {"tla": "tlc", "p": "p", "alloy": "alloy.jar", "quint": "quint", "z3": "z3"}


def invokes(condition: str, command: str) -> bool:
    """True when the command names the checker of this condition (any path, any options)."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError:
        tokens = command.split()
    words = [w for token in tokens for w in re.split(r"[\s=:]+", token) if w]
    if condition == "test":
        return ("cargo", "test") in pairwise(words)
    return any(os.path.basename(w) == _CHECKERS[condition] for w in words)


def _z3_results(output: str) -> list:
    return re.findall(r"^(sat|unsat|unknown|timeout)$", output, re.MULTILINE)


def z3_multiple(output: str) -> bool:
    return len(_z3_results(output)) > 1


def found(condition: str, output: str) -> bool:
    """True when the checker output of this condition reports a violation."""
    if condition == "z3":
        # get-model after an unsat check is harmless; any other error makes a later sat unreliable.
        errors = [line for line in output.splitlines() if line.startswith("(error")]
        if any("model is not available" not in line for line in errors):
            return False
        # Earlier answers are sanity checks; the last one is about the property.
        return _z3_results(output)[-1:] == ["sat"]
    return re.search(_FOUND[condition], output, re.MULTILINE) is not None


_VERSIONS = {
    "tla": "tlc -help",
    "p": f"{_DOTNET} && {_P} --version",
    "alloy": f"{_ALLOY} version",
    "quint": "quint --version",
    "z3": "z3 --version",
}


def versions() -> dict:
    """Installed version per condition; an empty string means the tool did not run."""
    result = {}
    for condition, cmd in _VERSIONS.items():
        p = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=60,
            cwd=os.path.expanduser("~"),
            check=False,
        )
        m = re.search(r"\d+\.\d+(\.\d+)*", p.stdout)
        result[condition] = m.group(0) if m else ""
    return result


if __name__ == "__main__":
    for name, version in versions().items():
        print(f"{name}: {version or 'NOT WORKING'}")
