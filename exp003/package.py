"""Build the workspace and prompt that a benchmark agent receives."""

import hashlib
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASE_ROOT = HERE / "cases" / "transfer"
VARIANTS = ("v0", "v1", "v2", "v3", "v4")

# Tool condition -> (tool name, model file, extra instruction)
TOOLS = {
    "tla": (
        "TLA+ with the TLC model checker",
        "model/Transfer.tla",
        "Add the TLC configuration as `model/Transfer.cfg`.",
    ),
    "p": (
        "P state machines with the P checker",
        "model/",
        "Put the `.p` sources and a `.pproj` project file there; adjust options as needed, and give `p check` a fixed `--seed`.",
    ),
    "alloy": (
        "Alloy 6 with bounded checking",
        "model/transfer.als",
        "Put a `check` command with its scope in the model.",
    ),
    "quint": (
        "Quint with its simulator or verifier",
        "model/transfer.qnt",
        "Use `module transfer` and name the checked `val` `inv`; adjust options as needed. For `quint run`, set a fixed `--seed` together with `--max-samples` (with a seed the default is one sample).",
    ),
    "z3": (
        "SMT-LIB with Z3",
        "model/transfer.smt2",
        "Encode a bounded unrolling with exactly one `(check-sat)` and no other result lines; `sat` means a violation exists, i.e. some execution breaks a property.",
    ),
}
OTHER_BLOCKS = {
    "read": "Method: reading only. Do not run any code, command or checking tool to analyze the service.\n"
    "Reason from the material alone, then write `verdict.json`.",
    "test": "Method: Rust tests only (property-based tests with proptest, or stress tests with std threads).\n"
    "Put them in `tests/` and run them with `cargo test`; do not change `src/` or `Cargo.toml` (the grader restores them). Do not use any other checking tool. `check.cmd` is exactly `cargo test`.\n"
    "Show a violation with a test that FAILS when the service breaks the property (a passing test that only prints it does not count); "
    "for `no_violation`, all tests pass.",
}


def commands():
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import tools

    return tools.COMMANDS


def tool_block(condition):
    if condition in OTHER_BLOCKS:
        return OTHER_BLOCKS[condition]
    name, model, extra = TOOLS[condition]
    command = commands()[condition].replace("{file}", model)
    return f"Method: {name}. This is a checking tool; write the model to `{model}`.\nBase command: `{command}` (`check.cmd` must run this checker itself, options allowed, not print a saved result).\n{extra}"


def library(source):
    """A lib.rs with only the two modules and the types that the service uses."""
    parts = ["pub mod store;\npub mod service;"]
    uses = re.findall(
        r"^(?:pub )?use (?:serde|std|(?:crate::)?store)\b[^;]*;", source, re.MULTILINE
    )
    if uses:
        parts.append("\n".join(uses))
    item = re.compile(
        r"^(?:#\[[^\n]*\]\n)*pub (?:struct|enum) (?:Request|Outcome)\b[^{;]*\{",
        re.MULTILINE,
    )
    for match in item.finditer(source):
        depth, end = 1, match.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(source[end], 0)
            end += 1
        block = source[match.start() : end]
        parts.append(re.sub(r"^[ \t]*//.*\n", "", block, flags=re.MULTILINE))
    return "\n\n".join(parts) + "\n"


def manifest(source):
    """The source Cargo.toml without any binary, test or bench target, plus proptest."""
    keep = ("package", "lib", "features", "dependencies", "dev-dependencies")
    sections = re.split(r"^(?=\[)", source, flags=re.MULTILINE)
    text = "".join(
        s
        for s in sections
        if s.startswith("[") and s[1 : s.index("]")].split(".")[0] in keep
    )
    text = re.sub(r"^default-run\b.*\n", "", text, flags=re.MULTILINE)
    # The same manifest in every condition, so workspaces do not differ by condition.
    text = text.rstrip() + '\n\n[dev-dependencies]\nproptest = "1"\n'
    # An empty workspace table keeps cargo from attaching to a parent workspace.
    return text.rstrip() + "\n\n[workspace]\n"


def build(track: str, variant: str, condition: str, dest: str, seed: int) -> dict:
    if track not in ("code", "design"):
        raise ValueError(f"unknown track: {track}")
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant: {variant}")
    if condition not in TOOLS and condition not in OTHER_BLOCKS:
        raise ValueError(f"unknown condition: {condition}")
    if condition == "test" and track != "code":
        raise ValueError("test needs track code")
    out = Path(dest)
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"dest is not empty: {dest}")
    prompt = (HERE / "prompt.txt").read_text().replace("{tool}", tool_block(condition))

    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(CASE_ROOT / "requirements.md", out / "requirements.md")
    if track == "design":
        shutil.copyfile(CASE_ROOT / "design" / f"{variant}.md", out / "design.md")
    else:
        rust = CASE_ROOT / "rust"
        (out / "src").mkdir()
        (out / "Cargo.toml").write_text(manifest((rust / "Cargo.toml").read_text()))
        (out / "src" / "lib.rs").write_text(
            library((rust / "src" / "lib.rs").read_text())
        )
        shutil.copyfile(rust / "src" / "store.rs", out / "src" / "store.rs")
        shutil.copyfile(rust / "src" / f"{variant}.rs", out / "src" / "service.rs")

    key = f"{seed}:{track}:{variant}:{condition}"
    return {
        "id": hashlib.sha256(key.encode()).hexdigest()[:6],
        "track": track,
        "variant": variant,
        "condition": condition,
        "prompt": prompt,
    }
