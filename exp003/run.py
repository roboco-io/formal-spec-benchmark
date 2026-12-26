"""Headless runner for the EXP-003 pilot. Without --go it only prints the plan."""

import argparse
import collections
import json
import os
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONDITIONS = ["tla", "p", "alloy", "quint", "z3", "read", "test"]
ALLOWED_TOOLS = "Read,Write,Edit,Glob,Grep,Bash"
READ_TOOLS = "Read,Glob,Grep,Write"
TIMEOUT = 30 * 60
BUILD_TIMEOUT = 45 * 60
BUILD_CONDITIONS = ["plain", "test", "tla", "p", "alloy", "quint", "z3"]
# Labels of a stored cell that has no work to grade. Only --retry-failed runs it again.
NOT_GRADED = ("timeout", "failed")
subprocess_run = subprocess.run
subprocess_popen = subprocess.Popen
killpg = os.killpg


def model_id():
    return os.environ.get("EXP003_MODEL", "claude-sonnet-5-6")


def effort_level():
    return os.environ.get("EXP003_EFFORT", "medium")


def claude_version():
    p = subprocess_run(
        ["claude", "--version"],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
        stdin=subprocess.DEVNULL,
    )
    return p.stdout.strip()


def load_case(case):
    """The manifest of a case, cases/<case>/case.json."""
    path = Path(__file__).resolve().parent / "cases" / case / "case.json"
    return json.loads(path.read_text())


def case_names():
    cases = Path(__file__).resolve().parent / "cases"
    return sorted(p.parent.name for p in cases.glob("*/case.json"))


def out_dir(case, smoke=False, build=False):
    spec = load_case(case)
    name = (spec["build"] if build else spec)["out"]
    return HERE / (name + ("-smoke" if smoke else ""))


def build_matrix(case: str, reps: int) -> list:
    """Cells of the build track; "r<n>" stands where a find cell has its variant."""
    if "build" not in load_case(case):
        raise ValueError(f"no build track in case {case}")
    return [("build", f"r{n}", c) for n in range(reps) for c in BUILD_CONDITIONS]


def matrix(case: str = "transfer") -> list:
    return [
        (track, variant, condition)
        for track in ["code", "design"]
        for variant in load_case(case)["variants"]
        for condition in CONDITIONS
        if not (track == "design" and condition == "test")
    ]


class AgentError(RuntimeError):
    """A failed agent call; keeps whatever the paid call printed."""

    def __init__(self, message, transcript=""):
        super().__init__(message)
        self.transcript = transcript


class UnexpectedModel(ValueError):
    """Another model answered. Every later cell would be paid for and lost too."""


def result_event(stdout):
    """The final result of --output-format stream-json (or a plain json reply)."""
    try:
        data = json.loads(stdout)
        return data[-1] if isinstance(data, list) else data
    except json.JSONDecodeError:
        pass
    for line in reversed(stdout.splitlines()):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return event
    raise AgentError("no result event in the agent output", stdout)


def stamp(seconds, line):
    """One transcript line: a stream-json event and when it arrived."""
    try:
        item = {"t": seconds, "event": json.loads(line)}
    except (ValueError, RecursionError):
        item = {"t": seconds, "raw": line.rstrip("\n")}
    return json.dumps(item) + "\n"


def kill_group(process):
    try:
        killpg(process.pid, signal.SIGKILL)
    except OSError:  # nothing is left in the group
        pass


def stream_agent(cmd, workdir, timeout=None):
    """Run cmd in its own process group: (exit code, stdout, stderr, transcript).

    A timeout or an interrupt raises, with the transcript so far on the exception.
    """
    timeout = timeout or TIMEOUT
    start = time.monotonic()
    lines, transcript = [], []
    with tempfile.TemporaryFile() as errors:
        process = subprocess_popen(
            cmd,
            cwd=workdir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=errors,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )

        def read():
            for line in process.stdout:
                lines.append(line)
                transcript.append(stamp(round(time.monotonic() - start, 3), line))

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        stopped = None
        try:
            process.wait(timeout=timeout)
        except BaseException as e:  # noqa: BLE001 - Ctrl-C too; raised again below
            stopped = e
        # Also after a normal exit: a leftover checker must not run into the next cell.
        kill_group(process)
        process.wait()
        reader.join(5)
        if isinstance(stopped, subprocess.TimeoutExpired):
            raise subprocess.TimeoutExpired(cmd, timeout, output="".join(transcript))
        if stopped:
            stopped.transcript = "".join(transcript)
            raise stopped
        errors.seek(0)
        stderr = errors.read().decode(errors="replace")
    return process.returncode, "".join(lines), stderr, "".join(transcript)


def claude(prompt, workdir, condition, timeout=None):
    tools_allowed = READ_TOOLS if condition == "read" else ALLOWED_TOOLS
    cmd = [
        "claude",
        "--model",
        model_id(),
        "--effort",
        effort_level(),
        "--no-session-persistence",
        # Keep CLAUDE.md, plugins, hooks, skills and MCP servers away from the
        # agent. Not --bare: that would disable subscription OAuth.
        "--safe-mode",
        "--strict-mcp-config",
        "--disable-slash-commands",
        # Skips the user's settings.json; the temporary workspace has no others.
        "--setting-sources",
        "project,local",
        # The full transcript: attempts, tool time and miss causes come from it.
        "--output-format",
        "stream-json",
        "--verbose",
        "--permission-mode",
        "acceptEdits",
        "--allowedTools",
        tools_allowed,
        # --allowedTools only grants permission; --tools removes the rest, so
        # there are no subagents, web access or scheduling.
        "--tools",
        tools_allowed,
        "-p",
        prompt,
    ]
    code, stdout, stderr, transcript = stream_agent(cmd, workdir, timeout)
    if code:
        raise AgentError(stderr[-240:] + stdout[-600:], transcript)
    try:
        data = result_event(stdout)
    except AgentError as e:
        raise AgentError(str(e), transcript) from None
    if data.get("is_error"):
        raise AgentError(f"agent error: {data.get('subtype')}", transcript)
    return {**data, "transcript": transcript}


def separate_reasoning(usage):
    """Top-level thinking or reasoning counts of a usage dict.

    Claude has none: its output_tokens_details.thinking_tokens and
    modelUsage.thinkingTokens are parts of the billed output tokens
    (platform.claude.com/docs/en/build-with-claude/thinking/pricing).
    """
    return {
        k: v
        for k, v in usage.items()
        if ("thinking" in k or "reasoning" in k)
        and k.endswith("_tokens")
        and isinstance(v, int)
    }


def output_tokens_total(usage):
    """Reported output, plus reasoning that is reported apart from it."""
    return usage.get("output_tokens", 0) + sum(separate_reasoning(usage).values())


def output_total_rule(usage):
    """How output_tokens_total was built from this usage."""
    added = sorted(k for k, v in separate_reasoning(usage).items() if v)
    if added:
        return f"other: output_tokens + {', '.join(added)}"
    return "claude: thinking included in output_tokens"


def output_tokens_by_model(model_usage, usage, model):
    """Billed output tokens of every model that answered."""
    totals = {name: entry.get("outputTokens", 0) for name, entry in model_usage.items()}
    # The top-level usage describes the requested model and may report more.
    totals[model] = max(totals.get(model, 0), output_tokens_total(usage))
    return totals


def thinking_reported(usage):
    """The thinking tokens that a usage dict reports, or None."""
    separate = separate_reasoning(usage)
    if separate:
        return sum(separate.values())
    details = usage.get("output_tokens_details")
    value = details.get("thinking_tokens") if isinstance(details, dict) else None
    return value if isinstance(value, int) else None


def model_reported(model_usage):
    """The raw output, thinking and cost numbers of every model."""
    reported = {}
    for name, entry in model_usage.items():
        thinking = [
            v
            for k, v in entry.items()
            if ("thinking" in k.lower() or "reasoning" in k.lower())
            and k.endswith("Tokens")
            and isinstance(v, int)
        ]
        reported[name] = {
            "output_tokens_reported": entry.get("outputTokens"),
            "thinking_tokens_reported": sum(thinking) if thinking else None,
            "cost_usd_reported": entry.get("costUSD"),
        }
    return reported


def input_tokens_total(model_usage, usage, model):
    """Input, cache read and cache creation tokens of every model that answered."""
    keys = ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
    totals = {
        name: sum(entry.get(k, 0) for k in keys) for name, entry in model_usage.items()
    }
    top = sum(
        usage.get(k, 0)
        for k in (
            "input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
        )
    )
    totals[model] = max(totals.get(model, 0), top)
    return sum(totals.values())


def parse_transcript(text):
    """Transcript lines as {"t", "event"} items; a plain stream line has no time."""
    items = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except (ValueError, RecursionError):
            items.append({"t": None, "raw": line})
            continue
        stamped = isinstance(value, dict) and "t" in value
        items.append(value if stamped else {"t": None, "event": value})
    return items


def message_blocks(transcript_events):
    """(time, content block) of every message; unknown shapes are skipped."""
    for item in transcript_events:
        event = item.get("event") if isinstance(item, dict) else None
        message = event.get("message") if isinstance(event, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict):
                    yield item.get("t"), block


def bash_calls(transcript_events):
    """{tool use id: (time, command)} of the Bash calls."""
    calls = {}
    for t, block in message_blocks(transcript_events):
        arguments = block.get("input")
        if (
            block.get("type") == "tool_use"
            and block.get("name") == "Bash"
            and isinstance(block.get("id"), str)
            and isinstance(arguments, dict)
            and isinstance(arguments.get("command"), str)
        ):
            calls.setdefault(block["id"], (t, arguments["command"]))
    return calls


SHELLS = {"sh", "bash", "zsh", "source", "."}
# Words in front of the command that a simple command really starts.
PREFIXES = {"$", "{", "!", "if", "elif", "while", "until", "do", "then", "else"}
PREFIXES |= {"env", "exec", "time", "nohup", "nice", "timeout", "xargs"}
PREFIXES |= {"uv", "run", "npx"}
# Inline code without any of these cannot walk through schedules.
LOOPS = re.compile(
    r"\b(for|while|until|def|lambda|function|itertools|permutations|product)\b"
    r"|=>|\.(each|map|forEach|times)\b"
)


def shell_words(text):
    """Words and operators of a shell text; a newline outside quotes is an operator."""
    lex = shlex.shlex(text, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    return list(lex)


def without_heredocs(command):
    """Command lines without comments and heredoc bodies, which are data."""
    lines, body, end = [], [], None
    for line in command.replace("\\\n", " ").splitlines():
        if end:
            if line.strip() == end:
                body, end = [], None
            else:
                body.append(line)
        elif not line.lstrip().startswith("#"):
            lines.append(line)
            opened = re.search(r"(?<!<)<<(?!<)-?\s*\\?['\"]?([A-Za-z_]\w*)", line)
            end = opened.group(1) if opened else None
    return lines + body  # a body that never ends was no heredoc


def simple_commands(command):
    """The words of every simple command, from its command name on."""
    lines = without_heredocs(command)
    try:
        tokens = shell_words("\n".join(lines))
    except ValueError:  # unbalanced quotes
        tokens = [word for line in lines for word in [*line.split(), ";"]]
    words, target = [], False
    for token in [*tokens, ";"]:
        operator = bool(token) and set(token) <= set("();<>|&\n")
        if target and not operator:  # the file of a redirection is not a command
            target = False
            continue
        target = operator and bool(set(token) & set("<>")) and set(token) <= set("<>&")
        if target:
            continue
        if operator:
            while words and (
                words[0] in PREFIXES
                or words[0].startswith("-")
                or re.match(r"\w+=|\d+(\.\d+)?[smh]?$", words[0])
            ):
                words.pop(0)
            if words:
                yield words
            words = []
        else:
            words.append(token)


def inline_script(words):
    """The command text of `bash -c "..."`, or None."""
    for i, word in enumerate(words[1:-1], 1):
        if re.fullmatch(r"-[a-z]*c[a-z]*", word):
            return words[i + 1]
    return None


def runs_checker(command, condition, check_cmd):
    """True when a command starts the checker, directly or through check.cmd."""
    import tools

    for words in simple_commands(command):
        name = os.path.basename(words[0]) or words[0]
        if name in SHELLS or name == "check.cmd":
            script = inline_script(words) if name in SHELLS else None
            target = next((w for w in words[1:] if not w.startswith("-")), "")
            if script is not None:
                if runs_checker(script, condition, check_cmd):
                    return True
            elif (
                "check.cmd" in (name, os.path.basename(target))
                and check_cmd
                and runs_checker(check_cmd, condition, None)
            ):
                return True
        else:
            # These name what they run in a later word (java -jar, cargo test).
            whole = name in ("java", "cargo", "dotnet")
            if tools.invokes(condition, shlex.join(words) if whole else words[0]):
                return True
    return False


def checker_runs(transcript_events, condition, check_cmd=None):
    """Bash calls that run the condition's checker, and the time they took.

    `check_cmd` is the text of check.cmd, for calls like `sh check.cmd`.
    `seconds` is None when no such call has both timestamps.
    """
    if condition in ("read", "plain"):  # no checker
        return {"count": 0, "seconds": None}
    ends = {}
    for t, block in message_blocks(transcript_events):
        ident = block.get("tool_use_id")
        if block.get("type") == "tool_result" and isinstance(ident, str):
            ends.setdefault(ident, t)
    count, durations = 0, []
    for ident, (start, command) in bash_calls(transcript_events).items():
        if runs_checker(command, condition, check_cmd):
            count += 1
            end = ends.get(ident)
            if isinstance(start, (int, float)) and isinstance(end, (int, float)):
                durations.append(end - start)
    return {
        "count": count,
        "seconds": round(sum(durations), 3) if durations else None,
    }


def searches(words):
    """True when a simple command runs a script or a program of its own."""
    name, args = os.path.basename(words[0]), words[1:]
    if name == "cargo":
        verbs = [w for w in args if not w.startswith(("-", "+"))]
        return verbs[:1] in (["test"], ["t"], ["run"], ["r"], ["nextest"])
    if not re.fullmatch(r"python(\d+(\.\d+)?)?|node|ruby", name):
        return False
    if args in (["--version"], ["-V"], ["-v"], ["--help"], ["-h"]):
        return False
    for i, word in enumerate(args):
        if word == "-m":
            return args[i + 1 : i + 2] not in (["json.tool"], ["pip"], ["venv"])
        if word in ("-c", "-e", "-p", "--eval", "--print"):
            return bool(LOOPS.search(" ".join(args[i + 1 : i + 2])))
        if word == "-" or not word.startswith("-"):  # stdin or a script file
            return True
    return True  # the program comes from stdin


def explores(command):
    for words in simple_commands(command):
        if os.path.basename(words[0]) in SHELLS:
            script = inline_script(words)
            if script is not None and explores(script):
                return True
        elif searches(words):
            return True
    return False


def other_exploration(transcript_events, condition):
    """Flag only: a tool condition also searched with its own scripts or tests."""
    return condition != "test" and any(
        explores(command) for _, command in bash_calls(transcript_events).values()
    )


def runs_cargo_test(command):
    for words in simple_commands(command):
        name = os.path.basename(words[0])
        if name in SHELLS:
            script = inline_script(words)
            if script is not None and runs_cargo_test(script):
                return True
        elif name == "cargo":
            verbs = [w for w in words[1:] if not w.startswith(("-", "+"))]
            if verbs[:1] in (["test"], ["t"], ["nextest"]):
                return True
    return False


def read_check_cmd(work):
    path = Path(work) / "check.cmd"
    if path.is_symlink() or not path.is_file():
        return None
    return path.read_text(errors="replace")


def transcript_stats(text, condition, work, track=None):
    events = parse_transcript(text)
    stats = {}
    if track == "build" and condition != "test":
        stats["ran_cargo_test"] = any(
            runs_cargo_test(command) for _, command in bash_calls(events).values()
        )
    return stats | {
        "checker_runs": checker_runs(events, condition, read_check_cmd(work)),
        "other_exploration": other_exploration(events, condition),
    }


def partial_usage(events):
    """Usage of a call without a usable result event, or what its result reports.

    Without one, the assistant messages are summed; that is a lower bound.
    """
    messages = {}
    result = None
    for item in events:
        event = item.get("event")
        if not isinstance(event, dict):
            continue
        if event.get("type") == "result" and isinstance(event.get("usage"), dict):
            result = event
        message = event.get("message")
        if isinstance(message, dict) and isinstance(message.get("usage"), dict):
            messages[str(message.get("id"))] = message["usage"]  # repeats: last one
    if result:
        return result["usage"], result.get("modelUsage") or {}, False
    total = collections.Counter()
    nested = []
    for usage in messages.values():
        total.update({k: v for k, v in usage.items() if isinstance(v, int)})
        details = usage.get("output_tokens_details")
        if isinstance(details, dict) and isinstance(
            details.get("thinking_tokens"), int
        ):
            nested.append(details["thinking_tokens"])
    summed = dict(total)
    if nested:
        summed["output_tokens_details"] = {"thinking_tokens": sum(nested)}
    return (summed if messages else None), {}, True


def usage_fields(usage, model_usage, model=None):
    """Token fields of a stored cell; the totals are None when they cannot be told."""
    fields = {
        "usage": usage,
        "model_usage": model_usage,
        "input_tokens_total": None,
        "output_tokens_total": None,
        "output_tokens_by_model": None,
        "output_total_rule": None,
        "output_tokens_reported": None,
        "thinking_tokens_reported": None,
        "model_reported": None,
    }
    if usage is not None:
        model = model or model_id()
        try:
            by_model = output_tokens_by_model(model_usage, usage, model)
            fields.update(
                input_tokens_total=input_tokens_total(model_usage, usage, model),
                output_tokens_total=sum(by_model.values()),
                output_total_rule=output_total_rule(usage),
                output_tokens_by_model=by_model,
                output_tokens_reported=usage.get("output_tokens"),
                thinking_tokens_reported=thinking_reported(usage),
                model_reported=model_reported(model_usage),
            )
        except (AttributeError, TypeError):  # an unknown shape; the raw fields stay
            pass
    return fields


def find(out, cell):
    for path in Path(out).glob("*/result.json"):
        record = json.loads(path.read_text())
        if (record["track"], record["variant"], record["condition"]) == cell:
            return path, record
    return None, None


def finished(out, cell):
    return find(out, cell)[1]


def label_of(record):
    return (record.get("grade") or {}).get("label", "unknown")


def grade_saved(work, meta, grader=None, original=None):
    """Grade a copy, so the saved workspace stays as the agent left it.

    `original` is where the agent worked. That folder is gone, so a check.cmd
    that names it by absolute path is pointed at the copy.
    """
    try:
        if grader is None:
            from grade import grade as grader
        with tempfile.TemporaryDirectory(prefix="g-") as tmp:
            copy = Path(tmp) / "work"
            shutil.copytree(work, copy, symlinks=True)
            check = copy / "check.cmd"
            if original and check.is_file() and not check.is_symlink():
                text = check.read_bytes()
                # Longest first: on macOS the real path contains the given one.
                names = {original, os.path.realpath(original)}
                for name in sorted(names, key=len, reverse=True):
                    text = text.replace(name.encode(), str(copy).encode())
                check.write_bytes(text)
            return grader(str(copy), meta)
    except Exception as e:  # noqa: BLE001 - paid output must survive grading
        return {"label": "grading_error", "error": str(e)}


def save(cell_dir, record):
    # result.json marks the cell as finished, so it must appear complete.
    partial = cell_dir / "result.json.tmp"
    partial.write_text(json.dumps(record, indent=2))
    partial.replace(cell_dir / "result.json")


def recompute(cell_dir, record):
    """Derive the metrics of a stored cell again from its saved usage and transcript."""
    if "usage" in record:
        record.pop("output_tokens_total_note", None)  # of an earlier token rule
        record.update(
            usage_fields(
                record["usage"], record.get("model_usage") or {}, record.get("model")
            )
        )
    transcript = cell_dir / "transcript.jsonl"
    if transcript.is_file():
        record.update(
            transcript_stats(
                transcript.read_text(),
                record["condition"],
                cell_dir / "work",
                record["track"],
            )
        )


def regrade(out, grader=None):
    failed = 0
    for path in sorted(Path(out).glob("*/result.json")):
        record = json.loads(path.read_text())
        recompute(path.parent, record)
        if label_of(record) not in NOT_GRADED:  # ungraded cells included
            record["grade"] = grade_saved(
                path.parent / "work", record["meta"], grader, record.get("workdir")
            )
        save(path.parent, record)
        print(record["id"], record["grade"]["label"], flush=True)
        failed += record["grade"]["label"] == "grading_error"
    return 1 if failed else 0


def keep_work(work, cell_dir):
    dest = cell_dir / "work"
    if dest.is_symlink():
        dest.unlink()
    elif dest.exists():  # left by an earlier attempt
        shutil.rmtree(dest)
    shutil.copytree(
        work,
        dest,
        symlinks=True,
        ignore=shutil.ignore_patterns("target"),
    )


def keep_cell(cell_dir, work, transcript, record, old=None):
    """Store a cell. `old` is the result.json that this attempt replaces."""
    for path in (old, cell_dir / "result.json"):
        if path:
            path.unlink(missing_ok=True)
    keep_work(work, cell_dir)
    (cell_dir / "transcript.jsonl").write_text(transcript)
    save(cell_dir, record)


def transcript_of(error, data):
    text = (
        getattr(error, "transcript", None)
        or (data or {}).get("transcript")
        or getattr(error, "stdout", None)  # TimeoutExpired: partial output
        or ""
    )
    return text.decode(errors="replace") if isinstance(text, bytes) else text


def keep_failure(out, meta, work, error, data):
    """Keep every failed, possibly paid, attempt, also one that is run again."""
    parent = Path(out) / "failed"
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f"{meta['id']}-", dir=parent))
    (folder / "transcript.jsonl").write_text(transcript_of(error, data))
    (folder / "error.txt").write_text(f"{type(error).__name__}: {error}\n")
    keep_work(work, folder)


def run_one(
    track,
    variant,
    condition,
    out,
    agent=None,
    grader=None,
    seed=0,
    retry_failed=False,
    case="transfer",
):
    old, record = find(out, (track, variant, condition))
    if record:
        saved = (record["model"], record["effort"])
        if saved != (model_id(), effort_level()):
            raise ValueError(f"{out} holds results of {saved}; use another --out")
        if not (retry_failed and label_of(record) in NOT_GRADED):
            if label_of(record) == "ungraded":  # paid for; only the grade is missing
                record["grade"] = grade_saved(
                    old.parent / "work",
                    record["meta"],
                    grader,
                    record.get("workdir"),
                )
                save(old.parent, record)
            return record
    import package

    # Outside the repository, so the agent cannot find the other variants
    # or the project instructions by looking at parent directories.
    with tempfile.TemporaryDirectory(prefix="w-") as tmp:
        work = str(Path(tmp) / "work")
        meta = package.build(track, variant, condition, work, seed, case=case)
        version = claude_version()
        cell_dir = Path(out) / meta["id"]
        start = time.monotonic()
        data = None

        def cell_record(seconds):
            return {
                "id": meta["id"],
                "case": case,
                "track": track,
                "variant": variant,
                "condition": condition,
                "meta": meta,
                "workdir": work,
                "model": model_id(),
                "effort": effort_level(),
                "claude_version": version,
                "seconds": seconds,
            }

        limit = BUILD_TIMEOUT if track == "build" else TIMEOUT
        longer = {"timeout": limit} if track == "build" else {}

        try:
            if agent:
                data = agent(meta["prompt"], work, condition)
            else:
                data = claude(meta["prompt"], work, condition, **longer)
            seconds = round(time.monotonic() - start, 2)
            models = list(data.get("modelUsage", {}))
            if model_id() not in models:  # auxiliary models are allowed
                raise UnexpectedModel(f"Unexpected model: {models}")
            text = data.get("transcript", "")
            record = {
                **cell_record(seconds),
                **usage_fields(data["usage"], data["modelUsage"]),
                **transcript_stats(text, condition, work, track),
                "num_turns": data["num_turns"],
                "result": data.get("result"),
                "grade": {"label": "ungraded"},
            }
            # Stored before grading: an interrupt there must not lose a paid cell.
            keep_cell(cell_dir, work, text, record, old)
        except BaseException as e:  # including Ctrl-C: the workspace is about to go
            seconds = round(time.monotonic() - start, 2)
            keep_failure(out, meta, work, e, data)
            # An interrupt or a wrong model setting is not a result of this cell.
            if isinstance(e, UnexpectedModel) or not isinstance(e, Exception):
                raise
            timed_out = isinstance(e, subprocess.TimeoutExpired)
            text = transcript_of(e, data)
            usage, model_usage, partial = partial_usage(parse_transcript(text))
            if data and isinstance(data.get("usage"), dict):
                usage, partial = data["usage"], False
                model_usage = data.get("modelUsage") or {}
            error = (
                f"agent timeout after {limit} s"
                if timed_out
                else f"{type(e).__name__}: {str(e)[:240]}"
            )
            record = {
                **cell_record(seconds),
                **usage_fields(usage, model_usage),
                **transcript_stats(text, condition, work, track),
                "usage_partial": partial,
                "num_turns": (data or {}).get("num_turns"),
                "result": (data or {}).get("result"),
                "grade": {
                    "label": "timeout" if timed_out else "failed",
                    "error": error,
                },
            }
            keep_cell(cell_dir, work, text, record, old)
            if timed_out:
                return record
            raise
    record["grade"] = grade_saved(cell_dir / "work", meta, grader, work)
    save(cell_dir, record)
    return record


def export(out, dest):
    """Copy the result.json files (home written as `~`) and count their labels."""
    if Path(dest).resolve() == Path(out).resolve():
        raise ValueError("export needs another directory than --out")
    home = os.path.expanduser("~")
    paths = sorted(Path(out).glob("*/result.json"))
    labels = collections.Counter()
    for path in paths:
        target = Path(dest) / path.parent.name / "result.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        text = path.read_text()
        labels[label_of(json.loads(text))] += 1
        for name in sorted({home, os.path.realpath(home)}, key=len, reverse=True):
            text = text.replace(name, "~")
        target.write_text(text)
    if paths:
        summary = {"total": len(paths), "labels": dict(sorted(labels.items()))}
        (Path(dest) / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"exported {len(paths)} results to {dest}")
    for label, count in sorted(labels.items()):
        print(f"{label}: {count}")
    return 0 if paths else 1


def smoke(go, seed, retry_failed=False, case="transfer", build=False):
    """One cell, kept apart from the pilot, to check the real agent call by hand."""
    spec = load_case(case)
    cell = tuple((spec["build"] if build else spec)["smoke"])
    out = out_dir(case, smoke=True, build=build)
    print(f"model: {model_id()}")
    print(f"effort: {effort_level()}")
    print("smoke cell:", *cell)
    print(f"out: {out}")
    if not go:
        return 0
    if finished(out, cell):
        print("showing the saved result; delete the out directory to call again")
    try:
        record = run_one(
            *cell, str(out), seed=seed, retry_failed=retry_failed, case=case
        )
    except Exception as e:  # noqa: BLE001 - report any failure of the one cell
        print(f"failed: {type(e).__name__}: {str(e)[:600]}", file=sys.stderr)
        print(f"saved output, if any: {out / 'failed'}", file=sys.stderr)
        return 1
    cell_dir = out / record["id"]
    print("label:", record["grade"]["label"])
    print("modelUsage:", json.dumps(record["model_usage"]))
    print("effort:", record["effort"])
    print("result:", cell_dir / "result.json")
    print("transcript:", cell_dir / "transcript.jsonl")
    return 1 if record["grade"]["label"] in NOT_GRADED else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go", action="store_true", help="call the model")
    parser.add_argument(
        "--case",
        choices=case_names(),
        help="default: transfer (saga with --track build)",
    )
    parser.add_argument(
        "--out", help="default: the case's folder (with -smoke for --smoke)"
    )
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--regrade",
        action="store_true",
        help="grade saved workspaces and recompute metrics, without the model",
    )
    parser.add_argument("--smoke", action="store_true", help="one cell only")
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="call the model again for stored timeout and failed cells",
    )
    parser.add_argument("--export", metavar="DIR", help="copy results for publishing")
    parser.add_argument(
        "--condition",
        action="append",
        choices=sorted({*CONDITIONS, *BUILD_CONDITIONS}),
        help="repeatable",
    )
    parser.add_argument(
        "--track",
        action="append",
        choices=["code", "design", "build"],
        help="repeatable; build cells are selected only by --track build",
    )
    parser.add_argument("--reps", type=int, help="build track: cells per condition")
    parser.add_argument(
        "--variant", action="append", help="repeatable; code and design tracks only"
    )
    args = parser.parse_args(argv)
    build = "build" in (args.track or [])
    if build and set(args.track) != {"build"}:
        parser.error("--track build cannot be mixed with the other tracks")
    args.case = args.case or ("saga" if build else "transfer")
    spec = load_case(args.case)
    if build and "build" not in spec:
        parser.error(f"case {args.case} has no build track")
    allowed = BUILD_CONDITIONS if build else CONDITIONS
    wrong = [c for c in args.condition or [] if c not in allowed]
    if wrong:
        parser.error(f"--condition {wrong[0]} is not a condition of this track")
    if args.reps is not None and (not build or args.reps < 1):
        parser.error("--reps needs --track build and a number from 1")
    if args.variant and build:
        parser.error("--variant does not apply to the build track")
    unknown = [v for v in args.variant or [] if v not in spec["variants"]]
    if unknown:
        parser.error(f"--variant {unknown[0]} is not a variant of case {args.case}")
    selects = args.condition or (args.track and not build) or args.reps or args.variant
    if selects and (args.smoke or args.regrade or args.export):
        parser.error("--condition, --track and --reps only select cells to run")
    if args.smoke and args.out:
        name = out_dir(args.case, True, build).name
        parser.error(f"--smoke always writes to {name}/")
    args.out = args.out or str(out_dir(args.case, args.smoke, build))
    if args.export:
        return export(args.out, args.export)
    if args.regrade:
        return regrade(args.out)
    if args.smoke:
        return smoke(args.go, args.seed, args.retry_failed, args.case, build)
    if build:
        cells = build_matrix(args.case, args.reps or spec["build"]["reps"])
    else:
        cells = matrix(args.case)
    random.Random(args.seed).shuffle(cells)
    # Filtered after the shuffle: the chosen cells keep their order of the full run.
    cells = [
        (track, variant, condition)
        for track, variant, condition in cells
        if track in (args.track or [track])
        and condition in (args.condition or [condition])
        and variant in (args.variant or [variant])
    ]
    print(f"model: {model_id()}")
    print(f"effort: {effort_level()}")
    print(f"{len(cells)} cells")
    if not args.go:
        for cell in cells:
            print(*cell)
        return 0
    failed = 0
    for cell in cells:
        try:
            record = run_one(
                *cell,
                args.out,
                seed=args.seed,
                retry_failed=args.retry_failed,
                case=args.case,
            )
            print(*cell, record["grade"]["label"], flush=True)
        except UnexpectedModel as e:
            print(*cell, "stopped:", e, file=sys.stderr)
            return 1
        except Exception as e:  # noqa: BLE001 - one bad cell must not end the run
            failed += 1
            print(*cell, "failed:", type(e).__name__, str(e)[:240], file=sys.stderr)
    return 1 if failed else 0


def interrupt_on_kill():
    """Make SIGTERM and SIGHUP act like Ctrl-C.

    The agent has its own process group, so it would outlive a killed runner.
    """
    for number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) == signal.SIG_DFL:  # leaves nohup alone
            signal.signal(number, signal.default_int_handler)


if __name__ == "__main__":
    interrupt_on_kill()
    sys.exit(main())
