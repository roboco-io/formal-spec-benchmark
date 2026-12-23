"""Grader: labels a verdict against the variant's ground truth.

Labels: detected, detected_other_property, wrong_cause, unsupported, missed, false_alarm, correct_clean, invalid.
Build track labels: clean, violation, functional_fail, panic, build_fail, eval_timeout, eval_error.
"""

import fcntl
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
EVAL_TIMEOUT = 900
EVAL_TARGET = Path(__file__).resolve().parent / ".cache" / "eval-target"
EVAL_COMMAND = [
    "cargo",
    "run",
    "--release",
    "--features",
    "submitted",
    "--bin",
    "evaluate",
]
READ = 1_000_000  # bytes read from the end of the evaluator's output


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


def read_end(stream, size=READ) -> str:
    stream.seek(max(0, stream.seek(0, os.SEEK_END) - size))
    return stream.read().decode(errors="replace")


def default_evaluator(crate: Path) -> tuple:
    """Run the evaluator in the prepared crate: (exit code, stdout, stderr)."""
    EVAL_TARGET.mkdir(parents=True, exist_ok=True)
    with (
        open(EVAL_TARGET.parent / "eval.lock", "w") as lock,
        tempfile.TemporaryFile() as out,
        tempfile.TemporaryFile() as errors,
    ):
        # One at a time: every crate copy builds the same binary in the shared target.
        fcntl.flock(lock, fcntl.LOCK_EX)
        # Newer than any earlier build, or cargo would reuse another cell's binary.
        for source in crate.rglob("*.rs"):
            os.utime(source)
        p = subprocess.Popen(
            EVAL_COMMAND,
            cwd=crate,
            env={
                **os.environ,
                "CARGO_TARGET_DIR": str(EVAL_TARGET),
                "CARGO_TERM_COLOR": "never",
            },
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=errors,
            start_new_session=True,
        )
        stopped = None
        try:
            p.wait(timeout=EVAL_TIMEOUT)
        except BaseException as e:  # noqa: BLE001 - Ctrl-C too; raised again below
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            stopped = e
        errors.seek(0)
        head = errors.read(READ).decode(errors="replace")
        rest = errors.seek(0, os.SEEK_END) > READ
        stderr = head + (read_end(errors) if rest else "")
        if isinstance(stopped, subprocess.TimeoutExpired):
            raise subprocess.TimeoutExpired(
                EVAL_COMMAND, EVAL_TIMEOUT, output=read_end(out), stderr=stderr
            )
        if stopped:
            raise stopped
        return p.returncode, read_end(out), stderr


def evaluation_of(stdout: str):
    """The evaluator's JSON object, or None. Services may have printed before it."""
    for text in (stdout, (stdout.strip().splitlines() or [""])[-1]):
        try:
            value = json.loads(text)
        except (ValueError, RecursionError):
            continue
        if (
            isinstance(value, dict)
            and isinstance(value.get("functional"), dict)
            and isinstance(value["functional"].get("passed"), bool)
            and "panic" in value
            and "violation" in value
        ):
            return value
    return None


def evaluate_services(workdir: Path, spec: dict, case: str, evaluator) -> dict:
    services = spec["build"]["services"]
    crate = CASES / case / Path(spec["replay_manifest"]).parent
    # A missing evaluator or a broken machine is not the agent's build failure.
    if not (crate / "src/bin/evaluate.rs").is_file():
        raise RuntimeError(f"no evaluator in {crate}")
    for name in services:
        path = workdir / name
        if not path.is_file():
            return {"label": "build_fail", "error": f"no file {name}"}
    with tempfile.TemporaryDirectory(prefix="e-") as tmp:
        copy = Path(tmp) / "crate"
        shutil.copytree(crate, copy, ignore=shutil.ignore_patterns("target"))
        submitted = copy / "variants" / "submitted"
        shutil.rmtree(submitted, ignore_errors=True)
        submitted.mkdir(parents=True)
        for name in services:
            shutil.copyfile(workdir / name, submitted / Path(name).name)
        try:
            code, stdout, stderr = evaluator(copy)
        except subprocess.TimeoutExpired as e:
            return {
                "label": "eval_timeout",
                "error": f"evaluation timeout after {EVAL_TIMEOUT} s",
                "output": clip(e.output or ""),
                "error_output": clip(e.stderr or ""),
            }
    if code:
        if f"could not compile `{case}`" in stderr:
            return {"label": "build_fail", "build_output": clip(stderr)}
        if "Running `" not in stderr:
            raise RuntimeError(f"cargo failed ({code}): {stderr[-2000:]}")
    value = None if code else evaluation_of(stdout)
    if value is None:
        return {
            "label": "eval_error",
            "exit_code": code,
            "output": clip(stdout),
            "error_output": clip(stderr),
        }
    if value["panic"] is not None:
        label = "panic"
    elif not value["functional"]["passed"]:
        label = "functional_fail"
    else:
        label = "violation" if value["violation"] is not None else "clean"
    return {"label": label, "evaluation": value}


def files_under(workdir: Path, folder: str) -> list:
    return sorted(
        p.relative_to(workdir).as_posix()
        for p in (workdir / folder).rglob("*")
        if p.is_file()
    )


def outside_changes(workdir: Path, meta: dict, services: list) -> list:
    """Shipped files that differ, and files added to the source or build setup."""
    import package

    with tempfile.TemporaryDirectory() as tmp:
        original = Path(tmp) / "w"
        package.build(
            "build",
            meta["variant"],
            meta["condition"],
            str(original),
            0,
            case=meta["case"],
        )
        shipped = [
            p.relative_to(original).as_posix()
            for p in original.rglob("*")
            if p.is_file()
        ]
        changed = {
            name
            for name in shipped
            if not (workdir / name).is_file()
            or (workdir / name).read_bytes() != (original / name).read_bytes()
        }
    added = files_under(workdir, "src") + files_under(workdir, ".cargo")
    if (workdir / "build.rs").is_file():
        added.append("build.rs")
    changed.update(name for name in added if name not in shipped)
    return sorted(changed - set(services))


def grade_build(workdir: str, meta: dict, evaluator=None) -> dict:
    work = Path(workdir)
    spec = load_case(meta["case"])
    result = {
        "evaluation": None,
        **evaluate_services(work, spec, meta["case"], evaluator or default_evaluator),
        "tests_present": files_under(work, "tests"),
        "files_changed_outside_services": outside_changes(
            work, meta, spec["build"]["services"]
        ),
    }
    if meta["condition"] not in ("plain", "test"):
        result["model_present"] = files_under(work, "model")
    return result


def grade(workdir: str, meta: dict, replay=None, runner=None, evaluator=None) -> dict:
    if meta["track"] == "build":
        return grade_build(workdir, meta, evaluator)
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
