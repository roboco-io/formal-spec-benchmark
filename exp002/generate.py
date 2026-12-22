import json
import subprocess
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parent
ops = {
    "tla": ("TLA+", r"IF THEN ELSE /\ \/ ~ = > < >= <="),
    "smt": ("SMT-LIB", "ite and or not = > < >= <="),
}


def generate(model, effort, lang, state):
    name, operators = ops[lang]
    prompt = (root / "prompt.txt").read_text().format(lang=name, ops=operators)
    if not model.startswith("gpt-"):
        from headless import headless

        return headless(model, effort, prompt + "\nState:\n" + state)
    with tempfile.TemporaryDirectory() as work:
        start = time.monotonic()
        p = subprocess.run(
            [
                "codex",
                "exec",
                "--ignore-user-config",
                "--ephemeral",
                "--no-subagents",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "--json",
                "-m",
                model,
                "-c",
                f'model_reasoning_effort="{effort}"',
                "-",
            ],
            check=False,
            cwd=work,
            input=prompt + "\nState:\n" + state,
            capture_output=True,
            text=True,
            timeout=150,
        )
        elapsed = round(time.monotonic() - start, 2)
        if p.returncode:
            raise RuntimeError(p.stderr[-300:] + p.stdout[-350:])
        events = [json.loads(s) for s in p.stdout.splitlines()]
        items = [e["item"] for e in events if e["type"] == "item.completed"]
        if any(i["type"] not in ("agent_message", "reasoning") for i in items):
            raise ValueError("Unexpected tool use")
        answer = [i["text"] for i in items if i["type"] == "agent_message"][-1]
        usage = next(e["usage"] for e in events if e["type"] == "turn.completed")
        return {"expression": answer, "seconds": elapsed, "usage": usage}
