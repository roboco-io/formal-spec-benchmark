"""Build the workspace and prompt that a benchmark agent receives."""

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = HERE / "cases"  # one folder per case, described by its case.json

# Tool condition -> (tool name, model file, extra instruction); Model is the case's name.
TOOLS = {
    "tla": (
        "TLA+ with the TLC model checker",
        "model/{Model}.tla",
        "Add the TLC configuration as `model/{Model}.cfg`.",
    ),
    "p": (
        "P state machines with the P checker",
        "model/",
        "Put the `.p` sources and a `.pproj` project file there; adjust options as needed, and give `p check` a fixed `--seed`.",
    ),
    "alloy": (
        "Alloy 6 with bounded checking",
        "model/{model}.als",
        "Put a `check` command with its scope in the model.",
    ),
    "quint": (
        "Quint with its simulator or verifier",
        "model/{model}.qnt",
        "Use `module {model}` and name the checked `val` `inv`; adjust options as needed. For `quint run`, set a fixed `--seed` together with `--max-samples` (with a seed the default is one sample).",
    ),
    "z3": (
        "SMT-LIB with Z3",
        "model/{model}.smt2",
        "Encode a bounded unrolling with exactly one `(check-sat)` and no other result lines; `sat` means a violation exists, i.e. some execution breaks a property.",
    ),
}
OTHER_BLOCKS = {
    "read": "Method: reading only. Do not run any code, command or checking tool to analyze {subject}.\n"
    "Reason from the material alone, then write `verdict.json`.",
    "test": "Method: Rust tests only (property-based tests with proptest, or stress tests with std threads).\n"
    "Put them in `tests/` and run them with `cargo test`; do not change `src/` or `Cargo.toml` (the grader restores them). Do not use any other checking tool. `check.cmd` is exactly `cargo test`.\n"
    "Show a violation with a test that FAILS when {subject} breaks the property (a passing test that only prints it does not count); "
    "for `no_violation`, all tests pass.",
}

# The build track: the agent writes the services. Its own blocks, the same tools.
BUILD_CONDITIONS = ("plain", "test", *TOOLS)
BUILD_BLOCKS = {
    "plain": "Method: implementation only. Check your work with `cargo build` only. "
    "Do not write tests or formal models, and do not run the system.",
    "test": "Method: Rust tests. Write tests under `tests/` that build the system with `saga::engine` (see `src/lib.rs`), "
    "drive it with schedule steps and assert the properties.\n"
    "Run them with `cargo test` and fix the services until they pass. "
    "Do not write a formal model and do not use any other checking tool.",
}
BUILD_TOOL_BLOCK = (
    "Method: {name}. Before you write any Rust, write a model of your protocol in `{model}` for this checker. "
    "State S1, S2, S3, S4 and S5 as checked properties, and include the faults of the environment: "
    "message loss, redelivery, reordering, timer firing, and crash and restart.\n"
    "Base command: `{command}`\n"
    "{extra}\n"
    "Run the checker and revise the design until it reports no violation. "
    "Then implement exactly that design in Rust and check it with `cargo build` only. Do not write Rust tests."
)


def load_case(case):
    """The manifest of a case, cases/<case>/case.json."""
    if not re.fullmatch(r"\w+", case) or not (CASES / case / "case.json").is_file():
        raise ValueError(f"unknown case: {case}")
    return json.loads((CASES / case / "case.json").read_text())


def commands():
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import tools

    return tools.COMMANDS


def tool_parts(condition, spec):
    """(tool name, model file, extra instruction, command) for this case."""

    def named(text):
        model = spec["model"]
        return text.replace("{Model}", model).replace("{model}", model.lower())

    name, model, extra = TOOLS[condition]
    model, extra = named(model), named(extra)
    return name, model, extra, commands()[condition].replace("{file}", model)


def build_block(condition, spec):
    if condition in BUILD_BLOCKS:
        return BUILD_BLOCKS[condition]
    block = BUILD_TOOL_BLOCK
    parts = zip(("name", "model", "extra", "command"), tool_parts(condition, spec))
    for key, text in parts:
        block = block.replace("{" + key + "}", text)
    return block


def tool_block(condition, spec):
    if condition in OTHER_BLOCKS:
        block = OTHER_BLOCKS[condition].replace("{subject}", spec["prompt"]["subject"])
        if condition == "test" and spec["test_hint"]:
            block += "\n" + spec["test_hint"]
        return block

    name, model, extra, command = tool_parts(condition, spec)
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
    keep = ("package", "lib", "dependencies")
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


def write_crate(root, spec, files, variant, out):
    """requirements-independent part of a code workspace: manifest, lib.rs, sources."""
    rust = root / "rust"
    (out / "src").mkdir()
    (out / "Cargo.toml").write_text(manifest((rust / "Cargo.toml").read_text()))
    if spec["lib_template"]:
        lib = (root / spec["lib_template"]).read_text()
    else:
        lib = library((rust / "src" / "lib.rs").read_text())
    (out / "src" / "lib.rs").write_text(lib)
    for target, source in files.items():
        shutil.copyfile(root / source.replace("{variant}", variant), out / target)


def build(
    track: str,
    variant: str,
    condition: str,
    dest: str,
    seed: int,
    case: str = "transfer",
) -> dict:
    """A workspace and its prompt. In the build track, variant "r<n>" is repetition n."""
    spec = load_case(case)
    building = track == "build" and "build" in spec
    if track not in ("code", "design") and not building:
        raise ValueError(f"unknown track: {track}")
    if building:
        known = re.fullmatch(r"r(0|[1-9]\d*)", variant)
    else:
        known = variant in spec["variants"]
    if not known:
        raise ValueError(f"unknown variant: {variant}")
    conditions = BUILD_CONDITIONS if building else (*TOOLS, *OTHER_BLOCKS)
    if condition not in conditions:
        raise ValueError(f"unknown condition: {condition}")
    if condition == "test" and track == "design":
        raise ValueError("test needs track code")
    out = Path(dest)
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"dest is not empty: {dest}")
    if building:
        prompt = (HERE / "prompt_build.txt").read_text()
        prompt = prompt.replace("{method}", build_block(condition, spec))
    else:
        prompt = (HERE / "prompt.txt").read_text()
        for name, text in spec["prompt"].items():
            prompt = prompt.replace("{" + name + "}", text)
        prompt = prompt.replace("{tool}", tool_block(condition, spec))

    root = CASES / case
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / "requirements.md", out / "requirements.md")
    if track == "design":
        shutil.copyfile(root / "design" / f"{variant}.md", out / "design.md")
    else:
        files = spec["build"]["files"] if building else spec["files"]
        write_crate(root, spec, files, variant, out)

    # Transfer keys have no case part, so the ids of its stored cells stay valid.
    prefix = "" if case == "transfer" else f"{case}:"
    key = f"{seed}:{prefix}{track}:{variant}:{condition}"
    meta = {
        "id": hashlib.sha256(key.encode()).hexdigest()[:6],
        "case": case,
        "track": track,
        "variant": variant,
        "condition": condition,
        "prompt": prompt,
    }
    if building:
        meta["rep"] = int(variant[1:])
    return meta
