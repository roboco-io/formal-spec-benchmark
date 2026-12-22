import json
import subprocess
import tempfile
import time


def headless(model, effort, prompt):
    if model.startswith("gemini"):
        cmd = [
            "agy",
            "--disable-slash-commands",
            "--model",
            model + "-" + effort,
            "--output-format",
            "json",
            "-p",
            prompt,
        ]
    else:
        cmd = [
            "claude",
            "--model",
            model,
            "--effort",
            effort,
            "--tools",
            "",
            "--no-session-persistence",
            "--output-format",
            "json",
            "-p",
            prompt,
        ]
    with tempfile.TemporaryDirectory() as work:
        start = time.monotonic()
        p = subprocess.run(
            cmd,
            cwd=work,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
            stdin=subprocess.DEVNULL,
        )
        seconds = round(time.monotonic() - start, 2)
        if p.returncode:
            raise RuntimeError(p.stderr[-240:] + p.stdout[:180])
        data = json.loads(p.stdout)
        if isinstance(data, list):
            data = data[-1]
        if model.startswith("claude-") and list(data.get("modelUsage", {})) != [model]:
            raise ValueError(
                (
                    "Unexpected model",
                    list(data.get("modelUsage", {})),
                    str(data.get("result"))[:100],
                )
            )
        return clean(data, seconds)


def clean(data, seconds):
    if (
        data.get("is_error")
        or data.get("status", "SUCCESS") != "SUCCESS"
        or data["num_turns"] != 1
    ):
        raise ValueError((data.get("subtype"), data.get("num_turns")))
    usage = {
        k: v
        for k, v in data["usage"].items()
        if k.endswith("_tokens") and isinstance(v, int)
    }
    result = {
        "expression": data.get("response") or data.get("result"),
        "seconds": seconds,
        "usage": usage,
    }
    if "modelUsage" in data:
        result["reported_models"] = list(data["modelUsage"])
    return result
