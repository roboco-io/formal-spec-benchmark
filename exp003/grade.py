"""Grader: labels a verdict against the variant's ground truth.

Labels: detected, detected_other_property, wrong_cause, unsupported, missed, false_alarm, correct_clean, invalid.
"""

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

CASES = Path(__file__).resolve().parent / "cases"
TIMEOUT = 300
NO_TOOL = "read"
# These explore randomly, so one more run can miss what the agent's run found.
RANDOMIZED = ("p", "quint", "test")
ATTEMPTS = 5
KEEP = 4000  # characters kept from each end of a stored checker output


def load_case(case: str) -> dict:
    return json.loads((CASES / case / "case.json").read_text())


def default_replay(variant: str, schedule: dict, case: str = "transfer") -> dict:
    manifest = CASES / case / load_case(case)["replay_manifest"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "schedule.json"
        path.write_text(json.dumps(schedule))
        p = subprocess.run(
            [
                "cargo",
                "run",
                "--quiet",
                "--manifest-path",
                str(manifest),
                "--bin",
                "replay",
                "--",
                "--variant",
                variant,
                "--schedule",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
        )
    if p.returncode == 2:
        return {"violations": [], "replay_error": p.stderr.strip()}
    if p.returncode != 0:
        # A broken harness must not be scored as the agent's wrong cause.
        raise RuntimeError(f"replay failed ({p.returncode}): {p.stderr[-2000:]}")
    return json.loads(p.stdout)


def default_runner(command: str, workdir: str) -> str:
    p = subprocess.Popen(
        command,
        shell=True,
        cwd=workdir,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        out, _ = p.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)  # the shell's children hold the pipe too
        p.communicate()
        raise
    return out.decode(errors="replace")


def read_verdict(workdir: str) -> dict:
    v = json.loads((Path(workdir) / "verdict.json").read_text())
    if not isinstance(v, dict) or v.get("verdict") not in ("violation", "no_violation"):
        raise ValueError("verdict must be violation or no_violation")
    return v


def claim_error(verdict: dict, properties: list):
    """What is wrong with a violation claim, or None."""
    if verdict.get("property") not in properties:
        return f"property must be {', '.join(properties[:-1])} or {properties[-1]}"
    if not isinstance(verdict.get("schedule"), dict):
        return "schedule must be an object"
    return None


def words(command: str) -> list:
    """Shell words, also split at '=' and inside quoted strings."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    return [w for token in lex for w in re.split(r"[\s=]+", token) if w]


def path_warning(command: str, workdir: str, condition: str):
    """Why check.cmd looks like it leaves the workdir, or None. Advisory: it never blocks.

    The agent already had a shell here, so refusing to run would protect nothing.
    """
    lines = [ln.strip() for ln in command.splitlines()]
    if len([ln for ln in lines if ln and not ln.startswith("#")]) != 1:
        return "check.cmd must hold one command line"

    import tools

    # The prompt hands agents these invocations, which may name an installed jar.
    allowed = set(words(tools.COMMANDS.get(condition, ""))) | {"/dev/null"}
    root = os.path.realpath(workdir)
    try:
        found = words(command)
    except ValueError as e:
        return f"check.cmd cannot be parsed: {e}"
    for word in found:
        if word in allowed:
            continue
        outside = word.startswith("~") or "$" in word or "`" in word
        if word.startswith("/") or ".." in word.split("/"):
            real = os.path.realpath(os.path.join(root, word))
            outside = outside or os.path.commonpath([root, real]) != root
        if outside:
            return f"check.cmd references a path outside the workdir: {word}"
    return None


def clip(text: str) -> str:
    if len(text) <= 2 * KEEP:
        return text
    return f"{text[:KEEP]}\n[... {len(text) - 2 * KEEP} characters cut ...]\n{text[-KEEP:]}"


def restore_src(workdir: str, meta: dict) -> bool:
    """Put the packaged src/ and Cargo.toml back; True when the agent's src/ differed."""
    import package

    def snapshot(root):
        return {
            p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None
            for p in root.rglob("*")
        }

    src = Path(workdir) / "src"
    cargo = Path(workdir) / "Cargo.toml"
    with tempfile.TemporaryDirectory() as tmp:
        original = Path(tmp) / "w"
        package.build(
            meta["track"],
            meta["variant"],
            meta["condition"],
            str(original),
            0,
            case=meta.get("case", "transfer"),
        )
        real_dir = src.is_dir() and not src.is_symlink()
        modified = not real_dir or snapshot(src) != snapshot(original / "src")
        if real_dir:
            shutil.rmtree(src)
        else:
            src.unlink(missing_ok=True)
        shutil.copytree(original / "src", src)
        cargo.unlink(missing_ok=True)  # never write through an agent's link
        shutil.copyfile(original / "Cargo.toml", cargo)
    return modified


def remove_build_scripts(workdir: str) -> bool:
    """Delete what cargo runs or obeys unasked (build.rs, .cargo/); True when any existed."""
    removed = False
    for path in (Path(workdir) / "build.rs", Path(workdir) / ".cargo"):
        if not os.path.lexists(path):
            continue
        removed = True
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    return removed


def confirm(workdir: str, condition: str, runner) -> dict:
    """Re-run the submitted model or test; tool_confirmed if it shows a counterexample.

    The command and its output are kept, so that a label can be audited later.
    """
    import tools

    if condition == "test":
        # The command is fixed, never the agent's own options, so check.cmd is not read.
        command, invoked, warning = "cargo test", True, None
    else:
        command = (Path(workdir) / "check.cmd").read_text().strip()
        invoked = tools.invokes(condition, command)
        warning = path_warning(command, workdir, condition)
    result = {"path_warning": warning} if warning else {}
    if not invoked:
        result["tool_not_invoked"] = True
    result["check_command"] = command

    attempts = ATTEMPTS if condition in RANDOMIZED and invoked else 1
    for run in range(1, attempts + 1):
        start = time.monotonic()
        try:
            output = runner(command, workdir)
        except subprocess.TimeoutExpired:
            last = {
                "tool_confirmed": False,
                "error": f"check timeout after {TIMEOUT} s",
            }
            continue
        if condition == "test":
            shown = "test result: FAILED" in output
        else:
            shown = tools.found(condition, output)
        last = {
            "check_seconds": round(time.monotonic() - start, 2),
            "check_output": clip(output),
            "tool_confirmed": bool(invoked and shown),
        }
        if condition == "z3" and tools.z3_multiple(output):
            last["z3_multiple_results"] = True
        if last["tool_confirmed"]:
            break
    return {**result, **last, "check_runs": run}


def grade(workdir: str, meta: dict, replay=None, runner=None) -> dict:
    result = {
        "label": "invalid",
        "property_match": None,
        "tool_confirmed": None,
        "replay_violations": [],
        "claimed_property": None,
    }
    try:
        verdict = read_verdict(workdir)
    except (OSError, ValueError) as e:
        return {**result, "error": f"verdict.json: {e}"}

    case = meta.get("case", "transfer")
    spec = load_case(case)
    properties = spec["properties"]
    correct = meta["variant"] in spec["correct"]
    if verdict["verdict"] == "no_violation":
        return {**result, "label": "correct_clean" if correct else "missed"}

    problem = claim_error(verdict, properties)
    if problem:
        # On the correct variant every claimed violation is a false alarm, well formed or not.
        if not correct:
            return {**result, "error": f"verdict.json: {problem}"}
        result["verdict_error"] = problem
    claimed = verdict.get("property")
    claimed = result["claimed_property"] = claimed if claimed in properties else None
    if meta["condition"] != NO_TOOL:
        if meta["condition"] == "test":
            result["src_modified"] = restore_src(workdir, meta)
            result["build_script_removed"] = remove_build_scripts(workdir)
        try:
            result.update(confirm(workdir, meta["condition"], runner or default_runner))
        except (OSError, ValueError) as e:
            result.update(tool_confirmed=False, error=f"check.cmd: {e}")

    schedule = verdict.get("schedule")
    violations = []
    if isinstance(schedule, dict):
        if replay:
            replayed = replay(meta["variant"], schedule)
        else:
            replayed = default_replay(meta["variant"], schedule, case)
        violations = result["replay_violations"] = list(replayed["violations"])
        if "skipped_steps" in replayed:
            result["skipped_steps"] = replayed["skipped_steps"]
        if "replay_error" in replayed:
            result["replay_error"] = replayed["replay_error"]
        result["property_match"] = claimed in violations

    if correct:
        result["label"] = "false_alarm"
    elif result["tool_confirmed"] is False:
        result["label"] = "unsupported"
    elif not violations:
        result["label"] = "wrong_cause"
    else:
        result["label"] = (
            "detected" if result["property_match"] else "detected_other_property"
        )
    return result
