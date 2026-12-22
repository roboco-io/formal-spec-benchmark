import json
from itertools import product

from generate import root
from loop import models

labels = {
    "gpt-6.2-astra": "GPT-6.2 Astra",
    "claude-sonnet-5-6": "Claude Sonnet 5.6",
    "claude-fable-5-2": "Claude Fable 5.2",
    "gpt-6-luna": "GPT-6 Luna",
    "gpt-6-sol": "GPT-6 Sol",
    "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "claude-opus-5-5": "Claude Opus 5.5",
    "gemini-4-carbon": "Gemini Carbon",
    "gemini-4-neon": "Gemini Neon",
}


def build():
    records = []
    for cli, group in models.items():
        for model, effort, lang in product(group, ["low", "high"], ["smt", "tla"]):
            folder = root / "runs" / f"{model}-{effort}-{lang}"
            files = sorted(folder.glob("*.json"))
            runs = [json.loads(f.read_text()) for f in files]
            if not 1 <= len(runs) <= 3 or any(r["result"] == "PASS" for r in runs[:-1]):
                raise ValueError(folder)
            if runs[-1]["result"] != "PASS" and len(runs) < 3:
                raise ValueError(folder)
            records.append(
                {
                    "cli": cli,
                    "model": labels[model],
                    "effort": effort,
                    "language": "TLA+" if lang == "tla" else "SMT-LIB",
                    "path": folder.name,
                    "passes": [r["result"] == "PASS" for r in runs],
                    "attempts": [
                        {"seconds": r["seconds"], "tokens": r["usage"]["output_tokens"]}
                        for r in runs
                    ],
                    "firstSeconds": runs[0]["seconds"],
                    "firstTokens": runs[0]["usage"]["output_tokens"],
                    "seconds": round(sum(r["seconds"] for r in runs), 2),
                    "tokens": sum(r["usage"]["output_tokens"] for r in runs),
                }
            )
    (root.parent / "docs" / "data.js").write_text(
        "const trials = " + json.dumps(records, indent=2) + ";\n"
    )


if __name__ == "__main__":
    build()
