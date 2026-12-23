//! `replay --variant <id> --schedule <file>`: prints the result of one replay as JSON.
//! Exit 2: invalid schedule or unknown variant. Exit 1: usage or service failure.

use std::process::ExitCode;

const USAGE: &str = "usage: replay --variant <id> --schedule <file>";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let (variant, path) = match args[..] {
        ["--variant", v, "--schedule", p] | ["--schedule", p, "--variant", v] => (v, p),
        _ => return fail(1, USAGE),
    };
    let text = match std::fs::read_to_string(path) {
        Ok(text) => text,
        Err(e) => return fail(1, &format!("cannot read {path}: {e}")),
    };
    let schedule: transfer::Schedule = match serde_json::from_str(&text) {
        Ok(schedule) => schedule,
        Err(e) => return fail(2, &format!("invalid schedule: {e}")),
    };
    match transfer::run(variant, &schedule) {
        Ok(report) => {
            println!("{}", serde_json::to_string(&report).expect("report is serializable"));
            ExitCode::SUCCESS
        }
        Err(e) if e.starts_with("invalid schedule: ") || e.starts_with("unknown variant: ") => fail(2, &e),
        Err(e) => fail(1, &e),
    }
}

fn fail(code: u8, message: &str) -> ExitCode {
    eprintln!("{message}");
    ExitCode::from(code)
}
