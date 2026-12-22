import itertools
import json
import sys

from generate import generate, root


def run(model, effort, lang):
    folder = (
        root / ("fresh" if "new" in sys.argv else "runs") / f"{model}-{effort}-{lang}"
    )
    folder.mkdir(parents=True, exist_ok=True)
    state = "No prior attempt."
    for turn in range(1, 4):
        path = folder / f"{turn}.json"
        if not path.exists():
            if "new" not in sys.argv:
                raise FileNotFoundError(path)
            data = generate(model, effort, lang, state)
            path.write_text(json.dumps(data, indent=2) + "\n")
        data = json.loads(path.read_text())
        from verify import check

        result = check(lang, data["expression"])
        print(folder.name, turn, result, flush=True)
        if "result" in data and data["result"] != result:
            raise ValueError("Replay mismatch")
        if "new" not in sys.argv and "result" not in data:
            raise ValueError("Missing recorded result")
        data["result"] = result
        if "new" in sys.argv:
            path.write_text(json.dumps(data, indent=2) + "\n")
        if result == "PASS":
            break
        state = data["expression"] + "\nVerifier: " + result


if __name__ == "__main__":
    for args in itertools.product(
        ["gpt-6-luna", "gpt-6-sol"], ["low", "high"], ["smt", "tla"]
    ):
        run(*args)
