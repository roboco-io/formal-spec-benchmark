import importlib.util
import io
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# Load by path: the repository root has its own run.py.
SPEC = importlib.util.spec_from_file_location("exp003_run", ROOT / "run.py")
run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run)
claude_version = run.claude_version
REAL_POPEN, REAL_KILLPG = subprocess.Popen, os.killpg

MODEL = "claude-sonnet-5-6"


def fake_build(track, variant, condition, dest, seed, case="transfer"):
    Path(dest).mkdir(parents=True, exist_ok=True)
    (Path(dest) / "requirements.md").write_text("req")
    return {
        "id": f"{track[0]}-{variant}-{condition}",
        "track": track,
        "variant": variant,
        "condition": condition,
        "prompt": "do it",
    }


def fake_grade(workdir, meta):
    return {"label": "missed"}


def submit_clean(workdir):
    """A verdict that the real grader accepts too: `missed` on a faulty variant."""
    (Path(workdir) / "verdict.json").write_text('{"verdict": "no_violation"}')


def reply(usage=None, models=(MODEL,)):
    return {
        "result": "done",
        "is_error": False,
        "num_turns": 3,
        "usage": usage or {"input_tokens": 10, "output_tokens": 20},
        "modelUsage": {m: {} for m in models},
    }


@pytest.fixture(autouse=True)
def no_real_claude(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("tests must not start a process")

    monkeypatch.setattr(run, "subprocess_run", refuse)
    monkeypatch.setattr(run, "subprocess_popen", refuse, raising=False)
    monkeypatch.setattr(run, "killpg", lambda *a: None, raising=False)
    monkeypatch.setattr(run, "claude_version", lambda: "0.0 (fake)")
    monkeypatch.delenv("EXP003_MODEL", raising=False)
    monkeypatch.delenv("EXP003_EFFORT", raising=False)


@pytest.fixture
def grader(monkeypatch):
    """Fake producers by default, the real package and grade when SUPERLITE_REAL=1."""
    if os.environ.get("SUPERLITE_REAL") == "1":
        return None
    monkeypatch.setitem(sys.modules, "package", types.SimpleNamespace(build=fake_build))
    return fake_grade


def fake_popen(monkeypatch, out="", code=0, err="", stops=None, start=None, seen=None):
    """A claude process that printed `out`; `stops` is raised by its first wait."""

    def popen(cmd, **kwargs):
        if start:
            start(kwargs["cwd"])
        if err:
            kwargs["stderr"].write(err.encode())
        pending = [stops] if stops else []

        def wait(timeout=None):
            if seen is not None and timeout:
                seen["timeout"] = timeout
            if pending:
                raise pending.pop()
            return code

        if seen is not None:
            seen.update(kwargs, cmd=cmd)
        return types.SimpleNamespace(
            pid=4242, stdout=io.StringIO(out), returncode=code, wait=wait
        )

    monkeypatch.setattr(run, "subprocess_popen", popen)


def test_matrix_has_65_cells():
    cells = run.matrix()
    assert len(cells) == len(set(cells)) == 65
    assert sum(t == "code" for t, _, _ in cells) == 35
    assert sum(t == "design" for t, _, _ in cells) == 30
    assert ("design", "v0", "test") not in cells


def test_resume_skips_finished_cells(tmp_path, grader):
    calls = []

    def agent(prompt, workdir, condition):
        calls.append(workdir)
        return reply()

    first = run.run_one("code", "v2", "tla", str(tmp_path), agent, grader)
    again = run.run_one("code", "v2", "tla", str(tmp_path), agent, grader)
    assert len(calls) == 1
    assert again == first
    saved = tmp_path / first["id"] / "result.json"
    assert json.loads(saved.read_text()) == first


def test_dry_run_calls_no_agent(tmp_path):
    marker = tmp_path / "called"
    fake = tmp_path / "claude"
    fake.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    env.pop("EXP003_MODEL", None)
    env["EXP003_EFFORT"] = "high"
    p = subprocess.run(
        [sys.executable, str(ROOT / "run.py"), "--out", str(tmp_path / "fresh")],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=True,
    )
    assert f"model: {MODEL}\neffort: high\n" in p.stdout
    assert "65 cells" in p.stdout
    assert p.stdout.count("design v") == 30
    assert not marker.exists()
    assert not (tmp_path / "fresh").exists()


def test_reasoning_tokens_added_to_output(tmp_path, grader):
    # Claude bills output_tokens, which already holds the thinking tokens.
    usage = {
        "input_tokens": 10,
        "output_tokens": 4772,
        "output_tokens_details": {"thinking_tokens": 914},
    }
    data = {
        **reply(usage),
        "modelUsage": {MODEL: {"outputTokens": 4772, "thinkingTokens": 914}},
    }
    got = run.run_one("code", "v1", "z3", str(tmp_path), lambda *a: data, grader)
    assert got["output_tokens_total"] == 4772
    assert got["output_tokens_by_model"] == {MODEL: 4772}
    assert got["thinking_tokens_reported"] == 914
    assert got["output_total_rule"] == "claude: thinking included in output_tokens"
    assert "output_tokens_total_note" not in got
    assert got["usage"] == usage
    assert got["num_turns"] == 3


def test_separate_top_level_reasoning_fields_are_added(tmp_path, grader):
    usage = {
        "output_tokens": 20,
        "thinking_tokens": 5,
        "reasoning_output_tokens": 7,
        "output_tokens_details": {"thinking_tokens": 100},  # a breakdown
    }
    got = run.run_one(
        "code", "v1", "z3", str(tmp_path), lambda *a: reply(usage), grader
    )
    assert got["output_tokens_total"] == 32
    assert got["output_total_rule"] == (
        "other: output_tokens + reasoning_output_tokens, thinking_tokens"
    )


@pytest.mark.parametrize("models", [("claude-opus-5-6",), ("other",), ()])
def test_unexpected_model_is_error(tmp_path, grader, models):
    with pytest.raises(ValueError, match="Unexpected model"):
        run.run_one(
            "code",
            "v0",
            "p",
            str(tmp_path),
            lambda *a: reply(models=models),
            grader,
        )
    assert not list(tmp_path.rglob("result.json"))


def test_model_comes_from_env(tmp_path, grader, monkeypatch):
    monkeypatch.setenv("EXP003_MODEL", "claude-x")
    got = run.run_one(
        "design",
        "v0",
        "tla",
        str(tmp_path),
        lambda *a: reply(models=("claude-x",)),
        grader,
    )
    assert got["model"] == "claude-x"


def command_for(monkeypatch, workdir, condition):
    seen = {}

    fake_popen(monkeypatch, json.dumps([reply()]), seen=seen)
    data = run.claude("PROMPT", workdir, condition)
    cmd = seen["cmd"]
    assert data["num_turns"] == 3
    assert cmd[:3] == ["claude", "--model", MODEL]
    assert cmd[-2:] == ["-p", "PROMPT"]
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert "--verbose" in cmd
    assert cmd[cmd.index("--permission-mode") + 1] == "acceptEdits"
    assert seen["cwd"] == workdir
    assert seen["timeout"] == 1800
    assert seen["start_new_session"] is True
    assert seen["stdin"] == subprocess.DEVNULL
    return cmd


@pytest.mark.parametrize("condition", [c for c in run.CONDITIONS if c != "read"])
def test_real_agent_command(tmp_path, monkeypatch, condition):
    cmd = command_for(monkeypatch, str(tmp_path), condition)
    for flag in ["--tools", "--allowedTools"]:
        assert cmd[cmd.index(flag) + 1] == "Read,Write,Edit,Glob,Grep,Bash"


@pytest.mark.parametrize("condition", ["tla", "read"])
def test_command_isolates_user_customizations(tmp_path, monkeypatch, condition):
    cmd = command_for(monkeypatch, str(tmp_path), condition)
    for flag in ["--safe-mode", "--strict-mcp-config", "--disable-slash-commands"]:
        assert flag in cmd
    assert "--bare" not in cmd
    assert cmd[cmd.index("--setting-sources") + 1] == "project,local"
    assert cmd[cmd.index("--effort") + 1] == "medium"


def test_read_condition_has_no_bash(tmp_path, monkeypatch):
    cmd = command_for(monkeypatch, str(tmp_path), "read")
    for flag in ["--tools", "--allowedTools"]:
        assert cmd[cmd.index(flag) + 1] == "Read,Glob,Grep,Write"


@pytest.mark.parametrize("code, is_error", [(1, False), (0, True)])
def test_failed_agent_raises(tmp_path, monkeypatch, code, is_error):
    out = json.dumps({**reply(), "is_error": is_error})
    fake_popen(monkeypatch, out, code=code, err="boom")
    with pytest.raises(RuntimeError):
        run.claude("PROMPT", str(tmp_path), "tla")


def test_grading_error_keeps_agent_output(tmp_path, grader):
    def broken(workdir, meta):
        raise RuntimeError("replay exit 101")

    calls = []

    def agent(prompt, workdir, condition):
        calls.append(1)
        (Path(workdir) / "verdict.json").write_text("{}")
        return reply()

    got = run.run_one("code", "v3", "tla", str(tmp_path), agent, broken)
    assert got["grade"] == {"label": "grading_error", "error": "replay exit 101"}
    assert got["result"] == "done"
    assert got["usage"] == {"input_tokens": 10, "output_tokens": 20}
    saved = tmp_path / got["id"]
    assert json.loads((saved / "result.json").read_text()) == got
    assert (saved / "work" / "verdict.json").exists()

    def fixed(workdir, meta):
        assert (Path(workdir) / "verdict.json").exists()
        assert meta == got["meta"]
        (Path(workdir) / "scratch").write_text("from grading")
        return {"label": "detected"}

    assert run.regrade(str(tmp_path), fixed) == 0
    again = json.loads((saved / "result.json").read_text())
    assert again == {**got, "grade": {"label": "detected"}}
    assert not (saved / "work" / "scratch").exists()
    assert len(calls) == 1


def test_regrade_mode_calls_no_agent(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(run, "regrade", lambda out: seen.append(out) or 0)
    assert run.main(["--regrade", "--go", "--out", str(tmp_path)]) == 0
    assert seen == [str(tmp_path)]


def test_effort_comes_from_env_and_is_recorded(tmp_path, grader, monkeypatch):
    monkeypatch.setenv("EXP003_EFFORT", "low")
    cmd = command_for(monkeypatch, str(tmp_path), "tla")
    assert cmd[cmd.index("--effort") + 1] == "low"
    got = run.run_one("code", "v4", "p", str(tmp_path), lambda *a: reply(), grader)
    assert got["effort"] == "low"
    assert got["claude_version"] == "0.0 (fake)"
    saved = json.loads((tmp_path / got["id"] / "result.json").read_text())
    assert (saved["effort"], saved["claude_version"]) == ("low", "0.0 (fake)")


def test_claude_version_string(monkeypatch):
    def fake_run(cmd, **kwargs):
        assert cmd == ["claude", "--version"]
        return subprocess.CompletedProcess(cmd, 0, "9.9.9 (Claude Code)\n", "")

    monkeypatch.setattr(run, "subprocess_run", fake_run)
    assert claude_version() == "9.9.9 (Claude Code)"


def stream(**result):
    events = [{"type": "system"}, {"type": "assistant"}, {"type": "result", **result}]
    return "".join(json.dumps(e) + "\n" for e in events)


def test_stream_json_result_and_transcript_are_kept(tmp_path, grader, monkeypatch):
    out = stream(**reply())
    fake_popen(monkeypatch, out)
    got = run.run_one("code", "v1", "tla", str(tmp_path), None, grader)
    assert got["num_turns"] == 3 and got["workdir"].endswith("work")
    text = (tmp_path / got["id"] / "transcript.jsonl").read_text()
    items = [json.loads(line) for line in text.splitlines()]
    assert [i["event"] for i in items] == [
        json.loads(line) for line in out.splitlines()
    ]
    assert all(isinstance(i["t"], float) and i["t"] >= 0 for i in items)


@pytest.mark.parametrize("failure", ["exit", "timeout", "model", "no_result"])
def test_failed_call_keeps_paid_output(tmp_path, grader, monkeypatch, failure):
    out, code, stops = "partial\n", 0, None
    if failure == "timeout":
        stops = subprocess.TimeoutExpired("claude", 1800)
    if failure == "model":
        out = stream(**reply(models=("x",)))
    if failure == "exit":
        code = 1

    def work(cwd):
        (Path(cwd) / "model.tla").write_text("paid work")

    fake_popen(monkeypatch, out, code=code, stops=stops, start=work)
    if failure == "timeout":
        got = run.run_one("code", "v1", "tla", str(tmp_path), None, grader)
        assert got["grade"]["label"] == "timeout"
    else:
        with pytest.raises((RuntimeError, ValueError)):
            run.run_one("code", "v1", "tla", str(tmp_path), None, grader)
    (folder,) = (tmp_path / "failed").iterdir()
    assert (folder / "work" / "model.tla").read_text() == "paid work"
    assert (folder / "transcript.jsonl").read_text()
    assert (folder / "error.txt").read_text()
    stored = run.finished(str(tmp_path), ("code", "v1", "tla"))
    if failure == "model":  # a wrong setting, not a result of this cell
        assert stored is None
    else:
        label = "timeout" if failure == "timeout" else "failed"
        assert stored["grade"]["label"] == label
        cell = tmp_path / stored["id"]
        assert (cell / "work" / "model.tla").read_text() == "paid work"
        assert "partial" in (cell / "transcript.jsonl").read_text()
        assert stored["seconds"] >= 0


@pytest.mark.parametrize(
    "error, calls", [(KeyError("usage"), 65), (run.UnexpectedModel("x"), 1)]
)
def test_run_goes_on_except_for_wrong_model(tmp_path, monkeypatch, error, calls):
    seen = []

    def one(*cell, **kwargs):
        seen.append(cell)
        raise error

    monkeypatch.setattr(run, "run_one", one)
    assert run.main(["--go", "--out", str(tmp_path)]) == 1
    assert len(seen) == calls


def test_model_usage_output_tokens_are_not_lost(tmp_path, grader):
    data = {**reply(), "modelUsage": {MODEL: {"outputTokens": 500}}}
    got = run.run_one("code", "v1", "z3", str(tmp_path), lambda *a: data, grader)
    assert got["output_tokens_total"] == 500


def test_resume_refuses_results_of_another_setting(tmp_path, grader, monkeypatch):
    run.run_one("code", "v2", "tla", str(tmp_path), lambda *a: reply(), grader)
    monkeypatch.setenv("EXP003_EFFORT", "high")
    with pytest.raises(ValueError, match="another --out"):
        run.run_one("code", "v2", "tla", str(tmp_path), lambda *a: reply(), grader)


def test_absolute_workspace_path_in_check_cmd_survives_grading(tmp_path, grader):
    def agent(prompt, workdir, condition):
        (Path(workdir) / "T.tla").write_text("m")
        real = os.path.realpath(workdir)
        (Path(workdir) / "check.cmd").write_text(f"cat {workdir}/T.tla {real}/T.tla")
        return reply()

    def reads(workdir, meta):
        cmd = (Path(workdir) / "check.cmd").read_text()
        out = subprocess.check_output(cmd, shell=True, text=True)
        return {"label": out}

    got = run.run_one("code", "v2", "tla", str(tmp_path), agent, reads)
    assert got["grade"] == {"label": "mm"}
    assert run.regrade(str(tmp_path), reads) == 0
    saved = json.loads((tmp_path / got["id"] / "result.json").read_text())
    assert saved["grade"] == {"label": "mm"}


def test_auxiliary_models_are_counted(tmp_path, grader):
    data = {
        **reply({"output_tokens": 20, "thinking_tokens": 5}),
        "modelUsage": {
            MODEL: {"outputTokens": 20},
            "aux": {"outputTokens": 7, "reasoningTokens": 2},
        },
    }
    got = run.run_one("code", "v1", "z3", str(tmp_path), lambda *a: data, grader)
    # modelUsage reasoning fields are breakdowns of outputTokens
    assert got["output_tokens_by_model"] == {MODEL: 25, "aux": 7}
    assert got["output_tokens_total"] == 32
    assert got["model_usage"] == data["modelUsage"]


def test_smoke_runs_one_cell_apart_from_the_pilot(
    tmp_path, grader, monkeypatch, capsys
):
    monkeypatch.setattr(run, "HERE", tmp_path)
    calls = []

    def agent(prompt, workdir, condition):
        calls.append(condition)
        return reply()

    monkeypatch.setattr(run, "claude", agent)
    real = run.run_one
    monkeypatch.setattr(run, "run_one", lambda *c, **k: real(*c, grader=grader, **k))
    assert run.main(["--smoke"]) == 0
    assert "code v3 tla" in capsys.readouterr().out and not calls
    assert not (tmp_path / "fresh-smoke").exists()
    assert run.main(["--smoke", "--go"]) == 0
    out = capsys.readouterr().out
    assert calls == ["tla"]
    for text in ("label:", "modelUsage:", "effort: medium", "transcript.jsonl"):
        assert text in out
    assert len(list((tmp_path / "fresh-smoke").glob("*/result.json"))) == 1
    with pytest.raises(SystemExit):
        run.main(["--smoke", "--go", "--out", str(tmp_path)])


def test_export_copies_only_results_without_home_paths(tmp_path):
    cell = tmp_path / "fresh" / "abc123"
    (cell / "work").mkdir(parents=True)
    (cell / "transcript.jsonl").write_text("x")
    home = os.path.expanduser("~")
    (cell / "result.json").write_text(json.dumps({"prompt": f"{home}/.dotnet/tools/p"}))
    dest = tmp_path / "public"
    assert run.main(["--export", str(dest), "--out", str(tmp_path / "fresh")]) == 0
    files = [p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()]
    assert sorted(files) == ["abc123/result.json", "summary.json"]
    saved = json.loads((dest / "abc123" / "result.json").read_text())
    assert saved == {"prompt": "~/.dotnet/tools/p"}
    with pytest.raises(ValueError):
        run.export(str(dest), str(dest))


def test_interrupted_grading_keeps_the_cell(tmp_path, grader):
    calls = []

    def agent(prompt, workdir, condition):
        calls.append(1)
        submit_clean(workdir)
        return {**reply(), "transcript": "seen\n"}

    def interrupted(workdir, meta):
        raise KeyboardInterrupt

    cell = ("code", "v3", "tla")
    with pytest.raises(KeyboardInterrupt):
        run.run_one(*cell, str(tmp_path), agent, interrupted)
    stored = run.finished(str(tmp_path), cell)
    assert stored["grade"] == {"label": "ungraded"}
    assert stored["result"] == "done" and stored["usage"]["output_tokens"] == 20
    folder = tmp_path / stored["id"]
    assert (folder / "work" / "verdict.json").exists()
    assert (folder / "transcript.jsonl").read_text() == "seen\n"
    # --regrade picks it up
    assert run.regrade(str(tmp_path), lambda *a: {"label": "detected"}) == 0
    assert run.finished(str(tmp_path), cell)["grade"] == {"label": "detected"}
    # and so does a resume, without another agent call
    run.save(folder, stored)
    again = run.run_one(*cell, str(tmp_path), agent, grader, retry_failed=True)
    assert again["grade"]["label"] == "missed" and len(calls) == 1
    assert run.finished(str(tmp_path), cell) == again


def test_old_workspace_files_are_cleared(tmp_path, grader):
    old = tmp_path / "c-v3-tla" / "work"
    old.mkdir(parents=True)
    (old / "stale.tla").write_text("from an interrupted run")
    fake_build_meta = run.run_one(
        "code", "v3", "tla", str(tmp_path), lambda *a: reply(), grader
    )
    work = tmp_path / fake_build_meta["id"] / "work"
    assert (work / "requirements.md").exists()
    assert not (work / "stale.tla").exists()


def partial_events():
    message = {
        "id": "m1",
        "model": MODEL,
        "usage": {
            "input_tokens": 3,
            "cache_read_input_tokens": 100,
            "cache_creation_input_tokens": 7,
            "output_tokens": 9,
        },
        "content": [],
    }
    event = {"type": "assistant", "message": message}
    return (json.dumps(event) + "\n") * 2  # one message, repeated


def test_timeout_is_a_final_result_until_retry_failed(tmp_path, grader, monkeypatch):
    stops = subprocess.TimeoutExpired("claude", 1800)
    fake_popen(monkeypatch, partial_events(), stops=stops)
    cell = ("code", "v1", "tla")
    got = run.run_one(*cell, str(tmp_path), None, grader)
    assert got["grade"]["label"] == "timeout"
    assert got["usage"]["output_tokens"] == 9 and got["usage_partial"] is True
    assert got["input_tokens_total"] == 110 and got["output_tokens_total"] == 9

    calls = []

    def agent(prompt, workdir, condition):
        calls.append(1)
        submit_clean(workdir)
        return reply()

    assert run.run_one(*cell, str(tmp_path), agent, grader) == got and not calls
    # regrade must not replace the timeout with a score of the half-done work
    assert run.regrade(str(tmp_path), grader) == 0
    assert run.finished(str(tmp_path), cell) == got
    again = run.run_one(*cell, str(tmp_path), agent, grader, retry_failed=True)
    assert again["grade"]["label"] == "missed" and len(calls) == 1
    assert run.finished(str(tmp_path), cell) == again


def test_failed_cell_is_not_rerun_without_retry_failed(tmp_path, grader):
    calls = []

    def broken(*a):
        calls.append(1)
        raise run.AgentError("boom")

    cell = ("code", "v1", "tla")
    with pytest.raises(run.AgentError):
        run.run_one(*cell, str(tmp_path), broken, grader)
    got = run.run_one(*cell, str(tmp_path), broken, grader)
    assert got["grade"]["label"] == "failed" and "boom" in got["grade"]["error"]
    assert got["usage"] is None and len(calls) == 1
    with pytest.raises(run.AgentError):
        run.run_one(*cell, str(tmp_path), broken, grader, retry_failed=True)
    assert len(calls) == 2


def test_retry_failed_flag_reaches_the_cells(tmp_path, monkeypatch):
    seen = []

    def one(*cell, **kwargs):
        seen.append(kwargs["retry_failed"])
        return {"grade": {"label": "missed"}}

    monkeypatch.setattr(run, "run_one", one)
    assert run.main(["--go", "--out", str(tmp_path)]) == 0
    assert run.main(["--go", "--retry-failed", "--out", str(tmp_path)]) == 0
    assert seen == [False] * 65 + [True] * 65


def test_export_counts_failed_and_timeout_cells(tmp_path, capsys):
    for name, label in [("a", "timeout"), ("b", "failed"), ("c", "failed")]:
        cell = tmp_path / "fresh" / name
        cell.mkdir(parents=True)
        (cell / "result.json").write_text(json.dumps({"grade": {"label": label}}))
    dest = tmp_path / "public"
    assert run.export(str(tmp_path / "fresh"), str(dest)) == 0
    summary = json.loads((dest / "summary.json").read_text())
    assert summary == {"total": 3, "labels": {"failed": 2, "timeout": 1}}
    assert (dest / "a" / "result.json").exists()
    assert "failed: 2" in capsys.readouterr().out


def dead(pid):
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    REAL_KILLPG(os.getpgid(pid), 9)  # our own leftover
    return False


@pytest.mark.parametrize("tail, stops", [("; wait", True), ("", False)])
def test_process_group_is_killed(tmp_path, monkeypatch, tail, stops):
    """A real shell stands in for claude; its background child is the checker."""
    monkeypatch.setattr(run, "subprocess_popen", REAL_POPEN)
    monkeypatch.setattr(run, "killpg", REAL_KILLPG)
    monkeypatch.setattr(run, "TIMEOUT", 1 if stops else 20)
    cmd = ["/bin/sh", "-c", "sleep 30 & echo $!" + tail]
    if stops:
        with pytest.raises(subprocess.TimeoutExpired) as caught:
            run.stream_agent(cmd, str(tmp_path))
        transcript = caught.value.output
    else:
        code, _, _, transcript = run.stream_agent(cmd, str(tmp_path))
        assert code == 0
    assert dead(json.loads(transcript.splitlines()[0])["event"])


def test_interrupt_kills_the_group_and_keeps_output(tmp_path, grader, monkeypatch):
    killed = []
    monkeypatch.setattr(run, "killpg", lambda pid, sig: killed.append(pid))
    fake_popen(monkeypatch, "partial\n", stops=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        run.run_one("code", "v1", "tla", str(tmp_path), None, grader)
    assert killed == [4242]
    (folder,) = (tmp_path / "failed").iterdir()
    assert "partial" in (folder / "transcript.jsonl").read_text()
    assert not list(tmp_path.glob("*/result.json"))  # the next run calls again


def test_termination_signals_interrupt_the_runner(monkeypatch):
    installed = {}
    monkeypatch.setattr(run.signal, "getsignal", lambda n: run.signal.SIG_DFL)
    monkeypatch.setattr(run.signal, "signal", installed.__setitem__)
    run.interrupt_on_kill()
    assert set(installed) == {run.signal.SIGTERM, run.signal.SIGHUP}
    assert set(installed.values()) == {run.signal.default_int_handler}


def call(t, ident, command, name="Bash"):
    block = {
        "type": "tool_use",
        "id": ident,
        "name": name,
        "input": {"command": command},
    }
    return {"t": t, "event": {"type": "assistant", "message": {"content": [block]}}}


def done(t, ident):
    block = {"type": "tool_result", "tool_use_id": ident, "content": "ok"}
    return {"t": t, "event": {"type": "user", "message": {"content": [block]}}}


@pytest.fixture
def checker(monkeypatch):
    if os.environ.get("SUPERLITE_REAL") == "1":
        return  # the real tools.invokes; the real package needs the whole module
    fake = types.SimpleNamespace(invokes=lambda condition, cmd: cmd.startswith("tlc"))
    monkeypatch.setitem(sys.modules, "tools", fake)


def test_checker_runs_counts_and_times_the_checker(checker):
    events = [
        call(1.0, "a", "tlc A.tla"),
        call(1.0, "a", "tlc A.tla"),  # the same call, sent again
        done(3.5, "a"),
        call(4.0, "b", "ls"),
        done(5.0, "b"),
        call(6.0, "c", "tlc B.tla"),  # no result
        call(7.0, "d", "tlc C.tla", name="Read"),
    ]
    assert run.checker_runs(events, "tla") == {"count": 2, "seconds": 2.5}
    assert run.checker_runs(events, "read") == {"count": 0, "seconds": None}
    untimed = [{**e, "t": None} for e in events]
    assert run.checker_runs(untimed, "tla") == {"count": 2, "seconds": None}


def test_unknown_event_shapes_never_raise(checker):
    odd = [
        None,
        3,
        {},
        {"t": 1, "raw": "x"},
        {"t": 1, "event": [1]},
        {"t": 1, "event": {"message": "x"}},
        {"t": 1, "event": {"message": {"content": "x"}}},
        {"t": 1, "event": {"message": {"content": [1, {"type": "tool_use"}]}}},
        {
            "t": "1",
            "event": {
                "message": {
                    "content": [
                        {"type": "tool_use", "id": [], "name": "Bash", "input": "tlc"},
                        {"type": "tool_result", "tool_use_id": {}},
                    ]
                }
            },
        },
    ]
    assert run.checker_runs(odd, "tla") == {"count": 0, "seconds": None}
    assert run.other_exploration(odd, "tla") is False


@pytest.mark.parametrize(
    "command, flagged",
    [
        ("python3 sim.py", True),
        ("cd x && node sim.js", True),
        ("timeout 60 cargo test --release", True),
        ("RUST_LOG=1 cargo +nightly test", True),
        ("python3 -c 'for i in range(9):\n  print(i)'", True),
        ("python3 - <<'EOF'\nprint(1)\nEOF", True),
        ("bash -c 'ruby search.rb'", True),
        ("cargo run --release", True),
        ("python3 -I -c 'import json;json.load(open(\"v\"))' && cat c", False),
        ("python3 -m json.tool verdict.json; node --version", False),
        ("cat > notes.md <<'EOF'\npython3 sim.py\nEOF\nsh check.cmd", False),
        ("sed -i '' 's/a/b/' check.cmd; mkdir d; tlc d/T.tla", False),
        ("tlc A.tla", False),
        ("which python3", False),
        ("grep -r 'cargo test' .", False),
    ],
)
def test_other_exploration_flag(command, flagged):
    events = [call(1.0, "a", command)]
    assert run.other_exploration(events, "tla") is flagged
    assert run.other_exploration(events, "test") is False


def test_checker_runs_are_stored(tmp_path, grader, checker, monkeypatch):
    events = [
        call(None, "a", "tlc A.tla")["event"],
        done(None, "a")["event"],
        call(None, "b", "python3 s.py")["event"],
        {"type": "result", **reply()},
    ]
    fake_popen(monkeypatch, "".join(json.dumps(e) + "\n" for e in events))
    got = run.run_one("code", "v1", "tla", str(tmp_path), None, grader)
    assert got["checker_runs"]["count"] == 1
    assert got["checker_runs"]["seconds"] >= 0
    assert got["other_exploration"] is True


def test_input_tokens_include_cache_of_all_models(tmp_path, grader):
    usage = {
        "input_tokens": 10,
        "cache_read_input_tokens": 200,
        "cache_creation_input_tokens": 30,
        "cache_creation": {"ephemeral_5m_input_tokens": 30},  # a breakdown
        "output_tokens": 20,
    }
    main_model = {
        "inputTokens": 10,
        "cacheReadInputTokens": 150,
        "cacheCreationInputTokens": 30,
    }
    aux = {"inputTokens": 4, "cacheReadInputTokens": 5, "cacheCreationInputTokens": 6}
    data = {**reply(usage), "modelUsage": {MODEL: main_model, "aux": aux}}
    got = run.run_one("code", "v1", "z3", str(tmp_path), lambda *a: data, grader)
    assert got["input_tokens_total"] == 240 + 15
    assert got["usage"] == usage and got["model_usage"] == data["modelUsage"]


# Trimmed from the first real smoke cell (tla): its four Bash calls and their times.
TLC = 'tlc -cleanup -metadir "$(mktemp -d)"'
SIDE_CHECKS = f"""for v in "TRUE:P1" "FALSE:P1 P2 P3"; do
  d=model/tmp; mkdir $d; cp model/Transfer.tla $d/
  printf 'SPECIFICATION Spec\\nINVARIANTS %s\\n' "${{v#*:}}" > $d/Transfer.cfg
  echo "=== $v"; {TLC} $d/Transfer.tla | tail -8; rm -r $d
done; ls -R model"""
SMOKE_CALLS = [
    (2.908, 4.374, "ls -R . ; cat requirements.md; cat src/*.rs; which tlc"),
    (
        22.976,
        23.84,
        "mkdir -p model\ncat > model/Transfer.tla <<'EOF'\n"
        "\\* one storage operation (one get or one commit).\n"
        "Init == bal = <<50, 50>>\nEOF\n"
        f"echo '{TLC} model/Transfer.tla' > check.cmd\nsh check.cmd\n"
        "# side checks: P1 alone with crashes\n" + SIDE_CHECKS,
    ),
    (
        26.253,
        29.427,
        "sed -i '' 's/ -noGenerateSpecTE//' check.cmd; sh check.cmd\n" + SIDE_CHECKS,
    ),
    (
        33.088,
        33.174,
        (
            "cat > verdict.json <<'EOF'\n"
            '{"verdict": "violation", "property": "P2"}\nEOF\n'
            "python3 -I -c 'import json;json.load(open(\"verdict.json\"))' "
            "&& cat check.cmd; ls . model"
        ),
    ),
]


def test_real_smoke_transcript():
    events = []
    for number, (start, end, command) in enumerate(SMOKE_CALLS):
        events += [call(start, str(number), command), done(end, str(number))]
    check = f"{TLC} model/Transfer.tla"
    assert run.other_exploration(events, "tla") is False
    # The two calls that ran TLC; `which tlc` and `cat check.cmd` ran nothing.
    assert run.checker_runs(events, "tla", check) == {"count": 2, "seconds": 4.038}


@pytest.mark.parametrize(
    "command, check, count",
    [
        ("sh check.cmd", "tlc T.tla", 1),
        ("cd m && bash ./check.cmd | tail -3", "tlc T.tla", 1),
        ("./check.cmd", "tlc T.tla", 1),
        ("timeout 60 tlc T.tla", None, 1),
        ("out=$(tlc T.tla); echo $out", None, 1),
        ("bash -lc 'tlc T.tla'", None, 1),
        ("sh check.cmd", "echo tlc", 0),
        ("sh check.cmd", None, 0),
        ("which tlc; command -v tlc", None, 0),
        ("echo 'tlc T.tla' > check.cmd; cat check.cmd", "tlc T.tla", 0),
        ("cat > check.cmd <<'EOF'\ntlc T.tla\nEOF", "tlc T.tla", 0),
    ],
)
def test_what_counts_as_a_checker_run(command, check, count):
    events = [call(1.0, "a", command)]
    assert run.checker_runs(events, "tla", check)["count"] == count


def test_stored_checker_runs_follow_the_final_check_cmd(tmp_path, grader):
    def agent(prompt, workdir, condition):
        (Path(workdir) / "check.cmd").write_text("tlc T.tla")
        line = json.dumps(call(1.0, "a", "sh check.cmd"))
        return {**reply(), "transcript": line + "\n"}

    got = run.run_one("code", "v1", "tla", str(tmp_path), agent, grader)
    assert got["checker_runs"]["count"] == 1


def test_reported_token_numbers_are_kept_apart(tmp_path, grader):
    usage = {"output_tokens": 4772, "output_tokens_details": {"thinking_tokens": 914}}
    entry = {"outputTokens": 4772, "thinkingTokens": 914, "costUSD": 0.145}
    data = {**reply(usage), "modelUsage": {MODEL: entry, "aux": {"outputTokens": 3}}}
    got = run.run_one("code", "v1", "z3", str(tmp_path), lambda *a: data, grader)
    assert got["output_tokens_reported"] == 4772
    assert got["thinking_tokens_reported"] == 914
    assert got["output_tokens_total"] == 4772 + 3
    assert got["model_reported"] == {
        MODEL: {
            "output_tokens_reported": 4772,
            "thinking_tokens_reported": 914,
            "cost_usd_reported": 0.145,
        },
        "aux": {
            "output_tokens_reported": 3,
            "thinking_tokens_reported": None,
            "cost_usd_reported": None,
        },
    }


def test_timeout_keeps_thinking_of_the_message_details(tmp_path, grader, monkeypatch):
    usage = {"output_tokens": 9, "output_tokens_details": {"thinking_tokens": 4}}
    event = {"type": "assistant", "message": {"id": "m1", "usage": usage}}
    stops = subprocess.TimeoutExpired("claude", 1800)
    fake_popen(monkeypatch, json.dumps(event) + "\n", stops=stops)
    got = run.run_one("code", "v1", "tla", str(tmp_path), None, grader)
    assert got["thinking_tokens_reported"] == 4
    assert got["output_tokens_total"] == 9


@pytest.mark.parametrize("label", ["detected", "timeout"])
def test_regrade_recomputes_the_derived_values(tmp_path, grader, monkeypatch, label):
    """A cell stored with older rules is refreshed from its own saved files."""
    cell = tmp_path / "abc123"
    (cell / "work").mkdir(parents=True)
    submit_clean(cell / "work")
    (cell / "work" / "check.cmd").write_text("tlc T.tla")
    events = [
        call(1.0, "a", "sh check.cmd"),
        done(3.0, "a"),
        call(4.0, "b", "which tlc"),
    ]
    (cell / "transcript.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in events)
    )
    usage = {"output_tokens": 4772, "output_tokens_details": {"thinking_tokens": 914}}
    record = {
        "id": "abc123",
        "track": "code",
        "variant": "v3",
        "condition": "tla",
        "meta": {"variant": "v3", "condition": "read", "track": "code"},
        "model": MODEL,
        "usage": usage,
        "model_usage": {MODEL: {"outputTokens": 4772, "thinkingTokens": 914}},
        "output_tokens_total": 5686,
        "output_tokens_total_note": "upper bound",
        "checker_runs": {"count": 3, "seconds": 9.0},
        "other_exploration": True,
        "grade": {"label": label},
    }
    (cell / "result.json").write_text(json.dumps(record))
    monkeypatch.setenv("EXP003_MODEL", "another-model")  # the record's model counts
    assert run.regrade(str(tmp_path), grader) == 0
    got = json.loads((cell / "result.json").read_text())
    assert got["output_tokens_total"] == 4772
    assert got["output_tokens_by_model"] == {MODEL: 4772}
    assert got["thinking_tokens_reported"] == 914
    assert got["output_total_rule"] == "claude: thinking included in output_tokens"
    assert "output_tokens_total_note" not in got
    assert got["checker_runs"] == {"count": 1, "seconds": 2.0}
    assert got["other_exploration"] is False
    assert got["usage"] == usage
    assert got["grade"]["label"] == ("timeout" if label == "timeout" else "missed")


def test_condition_filter_selects_10_read_cells(tmp_path, capsys):
    def listed(*args):
        assert run.main([*args, "--out", str(tmp_path)]) == 0
        lines = capsys.readouterr().out.splitlines()
        cells = [tuple(x.split()) for x in lines if x.startswith(("code ", "design "))]
        assert f"{len(cells)} cells" in lines
        return cells

    full = listed()
    read = listed("--condition", "read")
    assert sorted(t for t, _, _ in read) == ["code"] * 5 + ["design"] * 5
    assert read == [c for c in full if c[2] == "read"]  # the order of the full run
    both = listed("--condition", "read", "--condition", "tla", "--track", "design")
    assert both == [c for c in full if c[0] == "design" and c[2] in ("read", "tla")]
    for flag in ["--condition", "--track"]:
        with pytest.raises(SystemExit) as stopped:
            run.main([flag, "nope"])
        assert stopped.value.code == 2


def test_filtered_cells_are_skipped_by_full_run(tmp_path, grader, monkeypatch):
    calls = []

    def agent(prompt, workdir, condition):
        calls.append(condition)
        submit_clean(workdir)
        return reply()

    monkeypatch.setattr(run, "claude", agent)
    real = run.run_one
    monkeypatch.setattr(run, "run_one", lambda *c, **k: real(*c, grader=grader, **k))
    args = ["--go", "--seed", "3", "--out", str(tmp_path)]
    assert run.main([*args, "--condition", "read"]) == 0
    assert calls == ["read"] * 10
    stored = {p: p.read_text() for p in tmp_path.glob("*/result.json")}
    assert run.main(args) == 0
    assert len(calls) == 65 and calls.count("read") == 10
    assert len(list(tmp_path.glob("*/result.json"))) == 65
    assert all(p.read_text() == text for p, text in stored.items())


def test_variant_option_selects_one_cell_and_rejects_unknown_names(capsys):
    import pytest

    import run

    args = ["--case", "saga", "--track", "code", "--condition", "read"]
    assert run.main([*args, "--variant", "s4"]) == 0
    assert capsys.readouterr().out.splitlines()[2:] == ["1 cells", "code s4 read"]
    with pytest.raises(SystemExit):
        run.main([*args, "--variant", "v9"])
    with pytest.raises(SystemExit):
        run.main(["--track", "build", "--variant", "s4"])
